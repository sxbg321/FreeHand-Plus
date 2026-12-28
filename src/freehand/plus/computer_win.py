"""Windows native bridges for UI Automation, WinRT OCR, app launching, processes, and system info.

Uses a persistent warm PowerShell worker so .NET CLR, UIAutomationClient, and WinRT
Windows.Media.Ocr assemblies stay loaded in memory (~15-60ms per call vs ~800ms cold start).
"""
from __future__ import annotations

import atexit
import base64
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import tempfile
import threading
from typing import Any

from PIL import Image

APP_ALIASES: dict[str, str] = {
    "notepad": "notepad.exe",
    "calc": "calc.exe",
    "calculator": "calc.exe",
    "explorer": "explorer.exe",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "pwsh": "pwsh.exe",
    "wt": "wt.exe",
    "terminal": "wt.exe",
    "mspaint": "mspaint.exe",
    "paint": "mspaint.exe",
    "taskmgr": "taskmgr.exe",
    "settings": "ms-settings:",
    "edge": "msedge.exe",
    "msedge": "msedge.exe",
    "chrome": "chrome.exe",
    "code": "code",
    "vscode": "code",
    "word": "winword.exe",
    "excel": "excel.exe",
    "powerpoint": "powerpnt.exe",
    "ppt": "powerpnt.exe",
    "wechat": "WeChat.exe",
}

_PROTECTED_PIDS = frozenset({0, 4})


def run_ps_json(script: str, env_extra: dict[str, str] | None = None, timeout: float = 20.0) -> Any:
    """Run a one-shot PowerShell snippet via -EncodedCommand and parse its UTF-8 JSON stdout."""
    body = (
        "$ErrorActionPreference = 'Stop'\n"
        "$ProgressPreference = 'SilentlyContinue'\n"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        + script
    )
    enc = base64.b64encode(body.encode("utf-16-le")).decode("ascii")
    env = {**os.environ, **(env_extra or {})}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=flags,
        )
    except FileNotFoundError:
        raise RuntimeError("powershell.exe is not available on this system.") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Windows automation command timed out after {timeout:g}s.") from None
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if detail.startswith("#< CLIXML"):
            detail = (proc.stdout or "").strip() or detail[-500:]
        raise RuntimeError(detail[:800] or f"PowerShell exited with status {proc.returncode}.")
    raw = (proc.stdout or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise RuntimeError(f"Invalid JSON from Windows automation helper: {exc}") from None


# ---- Persistent warm PowerShell worker (keeps CLR + UIA + WinRT OCR loaded in memory) --------------------------- #
_PS_WORKER = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function AwaitOp($op, $resultType) {
    $t = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($op))
    $t.Wait() | Out-Null
    return $t.Result
}
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]

$script:ocrEngines = @{}
function Get-OcrEngine([string]$langTag) {
    $key = if ($langTag) { $langTag.Trim() } else { '__default__' }
    if ($script:ocrEngines.ContainsKey($key)) { return $script:ocrEngines[$key] }
    $eng = $null
    if ($key -ne '__default__') {
        $lang = [Windows.Globalization.Language]::new($key)
        $eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
    }
    if ($null -eq $eng) { $eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
    if ($null -eq $eng) {
        $avail = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
        if ($avail.Count -gt 0) { $eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($avail[0]) }
    }
    if ($null -eq $eng) { throw 'No Windows OCR language pack is installed.' }
    $script:ocrEngines[$key] = $eng
    return $eng
}

$interactiveTypes = @(
    'Button','Edit','Document','MenuItem','TabItem','ListItem','TreeItem',
    'Hyperlink','CheckBox','RadioButton','ComboBox','Slider','Spinner',
    'SplitButton','DataItem','HeaderItem','ToolBar','MenuBar'
)

function SafeInt($v) {
    if ([double]::IsInfinity($v) -or [double]::IsNaN($v)) { return 0 }
    return [int][Math]::Round($v)
}

function Resolve-Root([int64]$hwnd) {
    if ($hwnd -gt 0) {
        return [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$hwnd)
    }
    $root = $null
    try { $root = [System.Windows.Automation.AutomationElement]::FocusedElement } catch {}
    if ($null -eq $root) { return [System.Windows.Automation.AutomationElement]::RootElement }
    $wu = [System.Windows.Automation.TreeWalker]::ControlViewWalker
    $cur = $root
    while ($null -ne $cur) {
        $p = $wu.GetParent($cur)
        if ($null -eq $p -or $p -eq [System.Windows.Automation.AutomationElement]::RootElement) { return $cur }
        $cur = $p
    }
    return $root
}

function Handle-UiaTree($req) {
    $hwnd = [int64]$req.hwnd
    $maxDepth = [int]$req.max_depth
    $maxEls = [int]$req.max_elements
    $interactiveOnly = [bool]$req.interactive_only
    $root = Resolve-Root $hwnd
    $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
    $items = New-Object System.Collections.Generic.List[object]

    function Walk($el, $depth) {
        if ($items.Count -ge $maxEls -or $depth -gt $maxDepth -or $null -eq $el) { return }
        try {
            $c = $el.Current
            if ($c.IsOffscreen) { return }
            $ctype = ($c.ControlType.ProgrammaticName -replace '^ControlType\.', '')
            $rect = $c.BoundingRectangle
            $okW = (-not [double]::IsInfinity($rect.Width)) -and (-not [double]::IsNaN($rect.Width))
            $hasRect = $okW -and ($rect.Width -gt 1) -and ($rect.Height -gt 1)
            $name = if ($null -ne $c.Name) { $c.Name.Trim() } else { '' }
            $aid = if ($null -ne $c.AutomationId) { $c.AutomationId.Trim() } else { '' }
            $isInteractive = ($interactiveTypes -contains $ctype)
            $isTextHint = ($ctype -eq 'Text' -and $name.Length -gt 0 -and $depth -le 3)
            $include = $hasRect -and ((-not $interactiveOnly) -or $isInteractive -or $isTextHint)
            if ($include -and ($name.Length -gt 0 -or $aid.Length -gt 0 -or $isInteractive)) {
                $val = ''
                try {
                    $vp = $null
                    if ($el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {
                        $v = $vp.Current.Value
                        if ($null -ne $v) {
                            $s = [string]$v
                            $val = $s.Substring(0, [Math]::Min(200, $s.Length))
                        }
                    }
                } catch {}
                $pats = @()
                try {
                    foreach ($p in $el.GetSupportedPatterns()) {
                        $pats += ($p.ProgrammaticName -replace 'PatternIdentifiers\.Pattern$', '')
                    }
                } catch {}
                $left = [int][Math]::Round($rect.Left)
                $top = [int][Math]::Round($rect.Top)
                $w = [int][Math]::Round($rect.Width)
                $h = [int][Math]::Round($rect.Height)
                $items.Add(@{
                    id = $items.Count + 1
                    name = $name
                    control_type = $ctype
                    automation_id = $aid
                    left = $left
                    top = $top
                    width = $w
                    height = $h
                    center_x = $left + [int]($w / 2)
                    center_y = $top + [int]($h / 2)
                    enabled = [bool]$c.IsEnabled
                    value = $val
                    patterns = $pats
                    depth = $depth
                }) | Out-Null
            }
        } catch { return }
        if ($depth -ge $maxDepth) { return }
        try {
            $child = $walker.GetFirstChild($el)
            while ($null -ne $child -and $items.Count -lt $maxEls) {
                Walk $child ($depth + 1)
                $child = $walker.GetNextSibling($child)
            }
        } catch {}
    }

    Walk $root 0
    $winTitle = ''
    try { $winTitle = $root.Current.Name } catch {}
    return @{ window_title = $winTitle; hwnd = $hwnd; elements = $items.ToArray() }
}

function Handle-UiaAction($req) {
    $root = Resolve-Root ([int64]$req.hwnd)
    $targetName = [string]$req.name
    $targetAid = [string]$req.automation_id
    $targetType = [string]$req.control_type
    $targetIdx = [int]$req.occurrence
    $mode = [string]$req.mode
    $newVal = [string]$req.value
    $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
    $matches = New-Object System.Collections.Generic.List[object]

    function FindEls($el, $depth) {
        if ($depth -gt 8 -or $matches.Count -ge 30 -or $null -eq $el) { return }
        try {
            $c = $el.Current
            if (-not $c.IsOffscreen) {
                $ctype = ($c.ControlType.ProgrammaticName -replace '^ControlType\.', '')
                $name = if ($null -ne $c.Name) { $c.Name.Trim() } else { '' }
                $aid = if ($null -ne $c.AutomationId) { $c.AutomationId.Trim() } else { '' }
                $ok = $true
                if ($targetAid -ne '' -and $aid.ToLowerInvariant() -ne $targetAid.ToLowerInvariant()) { $ok = $false }
                if ($targetType -ne '') {
                    if ($ctype.ToLowerInvariant() -ne $targetType.ToLowerInvariant()) { $ok = $false }
                }
                if ($targetName -ne '') {
                    if (-not $name.ToLowerInvariant().Contains($targetName.ToLowerInvariant())) { $ok = $false }
                }
                if ($ok) { $matches.Add($el) | Out-Null }
            }
        } catch { return }
        try {
            $ch = $walker.GetFirstChild($el)
            while ($null -ne $ch -and $matches.Count -lt 30) {
                FindEls $ch ($depth + 1)
                $ch = $walker.GetNextSibling($ch)
            }
        } catch {}
    }

    FindEls $root 0
    if ($matches.Count -eq 0) { return @{ ok = $false; error = 'No matching UI element found.' } }
    $idx = [Math]::Max(0, [Math]::Min($targetIdx, $matches.Count - 1))
    $el = $matches[$idx]
    $c = $el.Current
    $rect = $c.BoundingRectangle
    $left = SafeInt $rect.Left
    $top = SafeInt $rect.Top
    $w = SafeInt $rect.Width
    $h = SafeInt $rect.Height
    $method = 'none'

    if ($mode -eq 'invoke') {
        $pat = $null
        if ($el.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pat)) {
            $pat.Invoke(); $method = 'InvokePattern'
        } elseif ($el.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$pat)) {
            $pat.Toggle(); $method = 'TogglePattern'
        } elseif ($el.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pat)) {
            $pat.Select(); $method = 'SelectionItemPattern'
        } elseif ($el.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$pat)) {
            $pat.Expand(); $method = 'ExpandCollapsePattern'
        } else {
            try { $el.SetFocus() } catch {}
            $method = 'coords_fallback'
        }
    } elseif ($mode -eq 'set_value') {
        $pat = $null
        $vPatId = [System.Windows.Automation.ValuePattern]::Pattern
        if ($el.TryGetCurrentPattern($vPatId, [ref]$pat) -and (-not $pat.Current.IsReadOnly)) {
            $pat.SetValue($newVal); $method = 'ValuePattern'
        } else {
            try { $el.SetFocus() } catch {}
            $method = 'focus_fallback'
        }
    }

    return @{
        ok = $true; method = $method
        name = if ($null -ne $c.Name) { $c.Name.Trim() } else { '' }
        control_type = ($c.ControlType.ProgrammaticName -replace '^ControlType\.', '')
        automation_id = if ($null -ne $c.AutomationId) { $c.AutomationId.Trim() } else { '' }
        left = $left; top = $top; width = $w; height = $h
        center_x = $left + [int]($w / 2); center_y = $top + [int]($h / 2)
    }
}

function Handle-Ocr($req) {
    $eng = Get-OcrEngine ([string]$req.language)
    $sfType = [Windows.Storage.StorageFile]
    $file = AwaitOp ($sfType::GetFileFromPathAsync([string]$req.path)) $sfType
    $readMode = [Windows.Storage.FileAccessMode]::Read
    $stream = AwaitOp ($file.OpenAsync($readMode)) ([Windows.Storage.Streams.IRandomAccessStream])
    try {
        $bdType = [Windows.Graphics.Imaging.BitmapDecoder]
        $dec = AwaitOp ($bdType::CreateAsync($stream)) $bdType
        $bmp = AwaitOp ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = AwaitOp ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    } finally {
        $stream.Dispose()
    }
    $lines = @()
    foreach ($ln in $res.Lines) {
        $words = @()
        foreach ($w in $ln.Words) {
            $r = $w.BoundingRect
            $words += @{
                text = $w.Text
                left = [int][Math]::Round($r.X); top = [int][Math]::Round($r.Y)
                width = [int][Math]::Round($r.Width); height = [int][Math]::Round($r.Height)
            }
        }
        $lines += @{ text = $ln.Text; words = $words }
    }
    return @{ language = $eng.RecognizerLanguage.LanguageTag; text = $res.Text; lines = $lines }
}

function Handle-ListProcs($req) {
    $filter = ([string]$req.filter).ToLowerInvariant()
    $limit = [int]$req.limit
    $all = New-Object System.Collections.Generic.List[object]
    foreach ($p in [System.Diagnostics.Process]::GetProcesses()) {
        $name = ''
        $title = ''
        $mem = 0.0
        $pidVal = 0
        try { $pidVal = [int]$p.Id } catch {}
        try { if ($null -ne $p.ProcessName) { $name = [string]$p.ProcessName } } catch {}
        try { if ($null -ne $p.MainWindowTitle) { $title = [string]$p.MainWindowTitle } } catch {}
        try { $mem = [Math]::Round(([double]$p.WorkingSet64) / 1048576.0, 1) } catch {}
        if ($filter -ne '') {
            $inName = $name.ToLowerInvariant().Contains($filter)
            $inTitle = $title.ToLowerInvariant().Contains($filter)
            if ((-not $inName) -and (-not $inTitle)) { continue }
        }
        $all.Add(@{ pid = $pidVal; name = $name; memory_mb = $mem; window_title = $title }) | Out-Null
    }
    $sorted = @($all | Sort-Object -Property { $_['memory_mb'] } -Descending | Select-Object -First $limit)
    return @{ processes = $sorted }
}

function Handle-SysInfo() {
    $os = Get-CimInstance Win32_OperatingSystem
    $cs = Get-CimInstance Win32_ComputerSystem
    $disks = @(Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" | ForEach-Object {
        @{
            drive = $_.DeviceID
            total_gb = [Math]::Round($_.Size / 1GB, 1)
            free_gb = [Math]::Round($_.FreeSpace / 1GB, 1)
        }
    })
    $bat = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
    $battery = if ($null -ne $bat) {
        @{ percent = [int]$bat.EstimatedChargeRemaining; charging = ($bat.BatteryStatus -eq 2) }
    } else { $null }
    return @{
        os = $os.Caption; version = $os.Version; hostname = $env:COMPUTERNAME; user = $env:USERNAME
        cpu_cores = [int]$cs.NumberOfLogicalProcessors
        ram_total_gb = [Math]::Round($os.TotalVisibleMemorySize / 1MB, 1)
        ram_free_gb = [Math]::Round($os.FreePhysicalMemory / 1MB, 1)
        disks = $disks; battery = $battery
    }
}

function Handle-Notify($req) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $ni = New-Object System.Windows.Forms.NotifyIcon
    $ni.Icon = [System.Drawing.SystemIcons]::Information
    $ni.BalloonTipTitle = [string]$req.title
    $ni.BalloonTipText = [string]$req.message
    $ni.Visible = $true
    $ni.ShowBalloonTip(4000)
    Start-Sleep -Milliseconds 250
    $ni.Dispose()
    return @{ ok = $true }
}

[Console]::Out.WriteLine('{"ready":true}')
[Console]::Out.Flush()

while ($null -ne ($line = [Console]::In.ReadLine())) {
    if (-not $line.Trim()) { continue }
    try {
        $req = $line | ConvertFrom-Json
        $res = switch ($req.op) {
            'ping' { @{ ok = $true } }
            'uia_tree' { Handle-UiaTree $req }
            'uia_action' { Handle-UiaAction $req }
            'ocr' { Handle-Ocr $req }
            'list_processes' { Handle-ListProcs $req }
            'system_info' { Handle-SysInfo }
            'notify' { Handle-Notify $req }
            default { throw "Unknown op: $($req.op)" }
        }
        $json = @{ ok = $true; result = $res } | ConvertTo-Json -Depth 7 -Compress
    } catch {
        $errMsg = "$($_.Exception.Message) (line $($_.InvocationInfo.ScriptLineNumber))"
        $json = @{ ok = $false; error = $errMsg } | ConvertTo-Json -Compress
    }
    [Console]::Out.WriteLine($json)
    [Console]::Out.Flush()
}
"""


class _WarmPsWorker:
    """Long-lived PowerShell subprocess keeping UIA & WinRT OCR assemblies warm in memory."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._script_path: Path | None = None
        self._inbox: queue.Queue[str | None] = queue.Queue()

    def _start(self) -> None:
        self._stop_unlocked()
        fd, script_name = tempfile.mkstemp(prefix="freehand-win-worker-", suffix=".ps1")
        os.close(fd)
        self._script_path = Path(script_name)
        # UTF-8 with BOM ensures Windows PowerShell 5.1 always reads UTF-8 scripts cleanly.
        self._script_path.write_text(_PS_WORKER, encoding="utf-8-sig")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self._proc = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(self._script_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        self._inbox = queue.Queue()
        proc = self._proc

        def _reader() -> None:
            assert proc.stdout is not None
            for raw in proc.stdout:
                text = raw.decode("utf-8", "replace").strip()
                if text:
                    self._inbox.put(text)
            self._inbox.put(None)

        threading.Thread(target=_reader, daemon=True).start()
        try:
            hello = self._inbox.get(timeout=15.0)
        except queue.Empty:
            self._stop_unlocked()
            raise RuntimeError("Warm Windows automation worker did not initialize in time.") from None
        if not hello:
            self._stop_unlocked()
            raise RuntimeError("Warm Windows automation worker exited during startup.")

    def _stop_unlocked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except OSError:
                    pass
        if self._script_path is not None:
            try:
                self._script_path.unlink(missing_ok=True)
            except OSError:
                pass
            self._script_path = None

    def close(self) -> None:
        with self._lock:
            self._stop_unlocked()

    def call(self, payload: dict[str, Any], timeout: float = 20.0) -> Any:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._start()
            assert self._proc is not None and self._proc.stdin is not None
            wire = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
            try:
                self._proc.stdin.write(wire)
                self._proc.stdin.flush()
            except OSError:
                self._start()
                assert self._proc is not None and self._proc.stdin is not None
                self._proc.stdin.write(wire)
                self._proc.stdin.flush()
            try:
                line = self._inbox.get(timeout=timeout)
            except queue.Empty:
                self._stop_unlocked()
                raise RuntimeError(f"Windows automation op {payload.get('op')!r} timed out after {timeout:g}s.")
            if line is None:
                self._stop_unlocked()
                raise RuntimeError("Windows automation worker exited unexpectedly.")
            try:
                msg = json.loads(line)
            except ValueError as exc:
                raise RuntimeError(f"Invalid reply from warm Windows worker: {exc}") from None
            if not isinstance(msg, dict) or not msg.get("ok"):
                raise RuntimeError(str((msg or {}).get("error") or "Windows automation worker error."))
            return msg.get("result")


_WORKER = _WarmPsWorker()
atexit.register(_WORKER.close)


def uia_tree(
    hwnd: int = 0,
    max_depth: int = 6,
    max_elements: int = 120,
    interactive_only: bool = True,
) -> dict[str, Any]:
    res = _WORKER.call({
        "op": "uia_tree",
        "hwnd": hwnd,
        "max_depth": max_depth,
        "max_elements": max_elements,
        "interactive_only": interactive_only,
    }, timeout=20.0)
    if not isinstance(res, dict):
        return {"window_title": "", "hwnd": hwnd, "elements": []}
    els = res.get("elements")
    if isinstance(els, dict):
        els = [els]
    elif not isinstance(els, list):
        els = []
    res["elements"] = els
    return res


def uia_action(
    *,
    hwnd: int = 0,
    name: str = "",
    automation_id: str = "",
    control_type: str = "",
    occurrence: int = 0,
    mode: str = "invoke",
    value: str = "",
) -> dict[str, Any]:
    res = _WORKER.call({
        "op": "uia_action",
        "hwnd": hwnd,
        "name": name,
        "automation_id": automation_id,
        "control_type": control_type,
        "occurrence": occurrence,
        "mode": mode,
        "value": value,
    }, timeout=15.0)
    return res if isinstance(res, dict) else {"ok": False, "error": "UI Automation action returned no result."}


def ocr_image(img: Image.Image, language: str = "") -> dict[str, Any]:
    """Run Windows 10/11 built-in WinRT OCR via the warm PowerShell worker."""
    fd, temp_name = tempfile.mkstemp(prefix="freehand-ocr-", suffix=".bmp")
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        # BMP skips zlib compression (~1ms vs ~150ms PNG) since WinRT BitmapDecoder decodes BMP natively.
        img.convert("RGB").save(temp_path, format="BMP")
        res = _WORKER.call({"op": "ocr", "path": str(temp_path.resolve()), "language": language}, timeout=25.0)
    finally:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
    if not isinstance(res, dict):
        return {"language": language, "text": "", "lines": []}
    lines = res.get("lines")
    if isinstance(lines, dict):
        lines = [lines]
    elif not isinstance(lines, list):
        lines = []
    for ln in lines:
        w = ln.get("words")
        if isinstance(w, dict):
            ln["words"] = [w]
        elif not isinstance(w, list):
            ln["words"] = []
    res["lines"] = lines
    return res


def _search_start_menu(name: str) -> str:
    """Locate a Windows Start Menu .lnk shortcut matching *name*."""
    needle = name.strip().lower()
    if not needle:
        return ""
    roots = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
    ]
    exact: list[Path] = []
    partial: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for lnk in root.rglob("*.lnk"):
            stem = lnk.stem.lower()
            if stem == needle:
                exact.append(lnk)
            elif needle in stem:
                partial.append(lnk)
    picked = exact or partial
    return str(picked[0]) if picked else ""


def launch_app(target: str, args: list[str] | None = None, cwd: str | None = None) -> dict[str, Any]:
    """Launch a Windows executable, alias, Start Menu shortcut, URI, or document."""
    raw = str(target or "").strip()
    if not raw:
        raise RuntimeError("target must be a non-empty app name, executable path, file path, or URL/URI.")
    resolved = APP_ALIASES.get(raw.lower(), raw)

    if "://" in resolved or (resolved.endswith(":") and not Path(resolved).exists()):
        os.startfile(resolved)  # type: ignore[attr-defined]
        return {"ok": True, "launched": resolved, "mode": "uri", "pid": None}

    p = Path(resolved)
    if p.exists():
        if p.suffix.lower() not in (".exe", ".bat", ".cmd", ".com") and not args:
            os.startfile(str(p))  # type: ignore[attr-defined]
            return {"ok": True, "launched": str(p), "mode": "shell_open", "pid": None}
        proc = subprocess.Popen([str(p), *(args or [])], cwd=cwd or None)
        return {"ok": True, "launched": str(p), "mode": "process", "pid": proc.pid}

    found = shutil.which(resolved)
    if found:
        proc = subprocess.Popen([found, *(args or [])], cwd=cwd or None)
        return {"ok": True, "launched": found, "mode": "process", "pid": proc.pid}

    shortcut = _search_start_menu(raw)
    if shortcut:
        os.startfile(shortcut)  # type: ignore[attr-defined]
        return {"ok": True, "launched": shortcut, "mode": "start_menu", "pid": None}

    try:
        os.startfile(resolved)  # type: ignore[attr-defined]
        return {"ok": True, "launched": resolved, "mode": "shell_open", "pid": None}
    except OSError as exc:
        raise RuntimeError(f"Could not launch {target!r}: {exc}") from None


def list_processes(filter_text: str = "", limit: int = 50) -> list[dict[str, Any]]:
    res = _WORKER.call({"op": "list_processes", "filter": filter_text, "limit": limit}, timeout=15.0)
    if not isinstance(res, dict):
        return []
    rows = res.get("processes")
    if isinstance(rows, dict):
        return [rows]
    return list(rows) if isinstance(rows, list) else []


def kill_process(pid: int | None = None, name: str = "", force: bool = False) -> dict[str, Any]:
    my_pid = os.getpid()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    if pid is not None:
        if pid in _PROTECTED_PIDS or pid == my_pid:
            raise RuntimeError(f"Refusing to terminate protected PID {pid}.")
        cmd = ["taskkill", "/PID", str(pid)]
        if force:
            cmd.append("/F")
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=15, creationflags=flags)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "").strip() or f"taskkill failed for PID {pid}.")
        return {"ok": True, "pid": pid, "force": force}

    clean = name.strip()
    if not clean:
        raise RuntimeError("Provide either 'pid' or 'name'.")
    if not clean.lower().endswith(".exe"):
        clean += ".exe"
    if clean.lower() in ("system", "csrss.exe", "wininit.exe", "lsass.exe", "smss.exe", "services.exe"):
        raise RuntimeError(f"Refusing to terminate critical Windows process {clean}.")
    cmd = ["taskkill", "/IM", clean]
    if force:
        cmd.append("/F")
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=15, creationflags=flags)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "").strip() or f"taskkill failed for {clean}.")
    return {"ok": True, "name": clean, "force": force}


def system_info() -> dict[str, Any]:
    res = _WORKER.call({"op": "system_info"}, timeout=15.0)
    return res if isinstance(res, dict) else {}


def notify(title: str, message: str) -> dict[str, Any]:
    _WORKER.call({"op": "notify", "title": title[:120], "message": message[:500]}, timeout=10.0)
    return {"ok": True, "title": title[:120], "message": message[:500]}
