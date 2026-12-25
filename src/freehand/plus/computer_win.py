"""Windows native bridges for UI Automation, WinRT OCR, app launching, processes, and system info.

All PowerShell invocations use UTF-16LE `-EncodedCommand`, `stdin=DEVNULL`, and strict timeouts
so they never suffer from quote escaping or stdin hang issues.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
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
    """Run a PowerShell snippet via -EncodedCommand and parse its UTF-8 JSON stdout."""
    body = (
        "$ErrorActionPreference = 'Stop'\n"
        "$ProgressPreference = 'SilentlyContinue'\n"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        + script
    )
    enc = base64.b64encode(body.encode("utf-16-le")).decode("ascii")
    env = {**os.environ, **(env_extra or {})}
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
        )
    except FileNotFoundError:
        raise RuntimeError("powershell.exe is not available on this system.") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Windows automation command timed out after {timeout:g}s.") from None
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        # Strip verbose PowerShell CLIXML headers if present.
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


_PS_UIA_TREE = r"""
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$hwnd = [int64]$env:FH_HWND
$maxDepth = [int]$env:FH_MAX_DEPTH
$maxEls = [int]$env:FH_MAX_ELS
$interactiveOnly = ($env:FH_INTERACTIVE -eq '1')

if ($hwnd -gt 0) {
    $root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$hwnd)
} else {
    $root = [System.Windows.Automation.AutomationElement]::FocusedElement
    if ($null -eq $root) { $root = [System.Windows.Automation.AutomationElement]::RootElement }
    $walkerUp = [System.Windows.Automation.TreeWalker]::ControlViewWalker
    $cur = $root
    while ($null -ne $cur) {
        $parent = $walkerUp.GetParent($cur)
        if ($null -eq $parent -or $parent -eq [System.Windows.Automation.AutomationElement]::RootElement) {
            $root = $cur
            break
        }
        $cur = $parent
    }
}

$interactiveTypes = @(
    'Button','Edit','Document','MenuItem','TabItem','ListItem','TreeItem',
    'Hyperlink','CheckBox','RadioButton','ComboBox','Slider','Spinner',
    'SplitButton','DataItem','HeaderItem','ToolBar','MenuBar'
)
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
                    if ($null -ne $v) { $val = ([string]$v).Substring(0, [Math]::Min(200, ([string]$v).Length)) }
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
@{
    window_title = $winTitle
    hwnd = $hwnd
    elements = @($items)
} | ConvertTo-Json -Depth 5 -Compress
"""


def uia_tree(
    hwnd: int = 0,
    max_depth: int = 6,
    max_elements: int = 120,
    interactive_only: bool = True,
) -> dict[str, Any]:
    res = run_ps_json(
        _PS_UIA_TREE,
        env_extra={
            "FH_HWND": str(hwnd),
            "FH_MAX_DEPTH": str(max_depth),
            "FH_MAX_ELS": str(max_elements),
            "FH_INTERACTIVE": "1" if interactive_only else "0",
        },
        timeout=20.0,
    )
    if not isinstance(res, dict):
        return {"window_title": "", "hwnd": hwnd, "elements": []}
    els = res.get("elements")
    if isinstance(els, dict):
        els = [els]
    elif not isinstance(els, list):
        els = []
    res["elements"] = els
    return res


_PS_UIA_ACTION = r"""
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$hwnd = [int64]$env:FH_HWND
$targetName = $env:FH_TARGET_NAME
$targetAid = $env:FH_TARGET_AID
$targetType = $env:FH_TARGET_TYPE
$targetIdx = [int]$env:FH_TARGET_IDX
$mode = $env:FH_MODE
$newVal = $env:FH_VALUE

if ($hwnd -gt 0) {
    $root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$hwnd)
} else {
    $root = [System.Windows.Automation.AutomationElement]::FocusedElement
    if ($null -eq $root) { $root = [System.Windows.Automation.AutomationElement]::RootElement }
    $wu = [System.Windows.Automation.TreeWalker]::ControlViewWalker
    $cur = $root
    while ($null -ne $cur) {
        $p = $wu.GetParent($cur)
        if ($null -eq $p -or $p -eq [System.Windows.Automation.AutomationElement]::RootElement) { $root = $cur; break }
        $cur = $p
    }
}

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
            if ($targetType -ne '' -and $ctype.ToLowerInvariant() -ne $targetType.ToLowerInvariant()) { $ok = $false }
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
if ($matches.Count -eq 0) {
    @{ ok = $false; error = 'No matching UI element found.' } | ConvertTo-Json -Compress
    exit 0
}
$idx = [Math]::Max(0, [Math]::Min($targetIdx, $matches.Count - 1))
$el = $matches[$idx]
$c = $el.Current
$rect = $c.BoundingRectangle
function SafeInt($v) {
    if ([double]::IsInfinity($v) -or [double]::IsNaN($v)) { return 0 }
    return [int][Math]::Round($v)
}
$left = SafeInt $rect.Left
$top = SafeInt $rect.Top
$w = SafeInt $rect.Width
$h = SafeInt $rect.Height
$method = 'none'

if ($mode -eq 'invoke') {
    $pat = $null
    if ($el.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pat)) {
        $pat.Invoke()
        $method = 'InvokePattern'
    } elseif ($el.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$pat)) {
        $pat.Toggle()
        $method = 'TogglePattern'
    } elseif ($el.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pat)) {
        $pat.Select()
        $method = 'SelectionItemPattern'
    } elseif ($el.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$pat)) {
        $pat.Expand()
        $method = 'ExpandCollapsePattern'
    } else {
        try { $el.SetFocus() } catch {}
        $method = 'coords_fallback'
    }
} elseif ($mode -eq 'set_value') {
    $pat = $null
    $vPatId = [System.Windows.Automation.ValuePattern]::Pattern
    if ($el.TryGetCurrentPattern($vPatId, [ref]$pat) -and (-not $pat.Current.IsReadOnly)) {
        $pat.SetValue($newVal)
        $method = 'ValuePattern'
    } else {
        try { $el.SetFocus() } catch {}
        $method = 'focus_fallback'
    }
}

@{
    ok = $true
    method = $method
    name = if ($null -ne $c.Name) { $c.Name.Trim() } else { '' }
    control_type = ($c.ControlType.ProgrammaticName -replace '^ControlType\.', '')
    automation_id = if ($null -ne $c.AutomationId) { $c.AutomationId.Trim() } else { '' }
    left = $left
    top = $top
    width = $w
    height = $h
    center_x = $left + [int]($w / 2)
    center_y = $top + [int]($h / 2)
} | ConvertTo-Json -Compress
"""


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
    res = run_ps_json(
        _PS_UIA_ACTION,
        env_extra={
            "FH_HWND": str(hwnd),
            "FH_TARGET_NAME": name,
            "FH_TARGET_AID": automation_id,
            "FH_TARGET_TYPE": control_type,
            "FH_TARGET_IDX": str(occurrence),
            "FH_MODE": mode,
            "FH_VALUE": value,
        },
        timeout=15.0,
    )
    if not isinstance(res, dict):
        return {"ok": False, "error": "UI Automation action returned no result."}
    return res


_PS_OCR = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($op, $resultType) {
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

$langTag = $env:FH_OCR_LANG
$engine = $null
if ($langTag -and $langTag.Trim().Length -gt 0) {
    $lang = [Windows.Globalization.Language]::new($langTag.Trim())
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}
if ($null -eq $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}
if ($null -eq $engine) {
    $avail = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
    if ($avail.Count -gt 0) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($avail[0]) }
}
if ($null -eq $engine) {
    throw "No Windows OCR language pack is installed."
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:FH_OCR_IMG)) ([Windows.Storage.StorageFile])
$readMode = [Windows.Storage.FileAccessMode]::Read
$stream = Await ($file.OpenAsync($readMode)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
$lines = @()
foreach ($ln in $res.Lines) {
    $words = @()
    foreach ($w in $ln.Words) {
        $r = $w.BoundingRect
        $words += @{
            text = $w.Text
            left = [int][Math]::Round($r.X)
            top = [int][Math]::Round($r.Y)
            width = [int][Math]::Round($r.Width)
            height = [int][Math]::Round($r.Height)
        }
    }
    $lines += @{ text = $ln.Text; words = $words }
}
@{
    language = $engine.RecognizerLanguage.LanguageTag
    text = $res.Text
    lines = $lines
} | ConvertTo-Json -Depth 6 -Compress
"""


def ocr_image(img: Image.Image, language: str = "") -> dict[str, Any]:
    """Run Windows 10/11 built-in WinRT OCR on a PIL Image."""
    fd, temp_name = tempfile.mkstemp(prefix="freehand-ocr-", suffix=".png")
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        img.save(temp_path, format="PNG")
        res = run_ps_json(
            _PS_OCR,
            env_extra={"FH_OCR_IMG": str(temp_path.resolve()), "FH_OCR_LANG": language},
            timeout=25.0,
        )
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
    picked = (exact or partial)
    return str(picked[0]) if picked else ""


def launch_app(target: str, args: list[str] | None = None, cwd: str | None = None) -> dict[str, Any]:
    """Launch a Windows executable, alias, Start Menu shortcut, URI, or document."""
    raw = str(target or "").strip()
    if not raw:
        raise RuntimeError("target must be a non-empty app name, executable path, file path, or URL/URI.")
    resolved = APP_ALIASES.get(raw.lower(), raw)

    # URI schemes (ms-settings:, https://, mailto:, etc.) or non-executable files use shell open.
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

    # Final fallback: try Windows shell open (handles registered App Paths like winword.exe/msedge.exe).
    try:
        os.startfile(resolved)  # type: ignore[attr-defined]
        return {"ok": True, "launched": resolved, "mode": "shell_open", "pid": None}
    except OSError as exc:
        raise RuntimeError(f"Could not launch {target!r}: {exc}") from None


_PS_LIST_PROCS = r"""
$filter = $env:FH_FILTER.ToLowerInvariant()
$limit = [int]$env:FH_LIMIT
$procs = Get-Process | Sort-Object WorkingSet64 -Descending
$out = New-Object System.Collections.Generic.List[object]
foreach ($p in $procs) {
    $name = if ($null -ne $p.ProcessName) { $p.ProcessName } else { '' }
    $title = if ($null -ne $p.MainWindowTitle) { $p.MainWindowTitle } else { '' }
    $inName = $name.ToLowerInvariant().Contains($filter)
    $inTitle = $title.ToLowerInvariant().Contains($filter)
    if ($filter -ne '' -and (-not $inName) -and (-not $inTitle)) {
        continue
    }
    $out.Add(@{
        pid = [int]$p.Id
        name = $name
        memory_mb = [Math]::Round($p.WorkingSet64 / 1MB, 1)
        window_title = $title
    }) | Out-Null
    if ($out.Count -ge $limit) { break }
}
@{ processes = @($out) } | ConvertTo-Json -Depth 4 -Compress
"""


def list_processes(filter_text: str = "", limit: int = 50) -> list[dict[str, Any]]:
    res = run_ps_json(
        _PS_LIST_PROCS,
        env_extra={"FH_FILTER": filter_text, "FH_LIMIT": str(limit)},
        timeout=15.0,
    )
    if not isinstance(res, dict):
        return []
    rows = res.get("processes")
    if isinstance(rows, dict):
        return [rows]
    return list(rows) if isinstance(rows, list) else []


def kill_process(pid: int | None = None, name: str = "", force: bool = False) -> dict[str, Any]:
    my_pid = os.getpid()
    if pid is not None:
        if pid in _PROTECTED_PIDS or pid == my_pid:
            raise RuntimeError(f"Refusing to terminate protected PID {pid}.")
        cmd = ["taskkill", "/PID", str(pid)]
        if force:
            cmd.append("/F")
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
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
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "").strip() or f"taskkill failed for {clean}.")
    return {"ok": True, "name": clean, "force": force}


_PS_SYSINFO = r"""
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
@{
    os = $os.Caption
    version = $os.Version
    hostname = $env:COMPUTERNAME
    user = $env:USERNAME
    cpu_cores = [int]$cs.NumberOfLogicalProcessors
    ram_total_gb = [Math]::Round($os.TotalVisibleMemorySize / 1MB, 1)
    ram_free_gb = [Math]::Round($os.FreePhysicalMemory / 1MB, 1)
    disks = $disks
    battery = $battery
} | ConvertTo-Json -Depth 4 -Compress
"""


def system_info() -> dict[str, Any]:
    res = run_ps_json(_PS_SYSINFO, timeout=15.0)
    return res if isinstance(res, dict) else {}


_PS_NOTIFY = r"""
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$ni = New-Object System.Windows.Forms.NotifyIcon
$ni.Icon = [System.Drawing.SystemIcons]::Information
$ni.BalloonTipTitle = $env:FH_TITLE
$ni.BalloonTipText = $env:FH_MSG
$ni.Visible = $true
$ni.ShowBalloonTip(4000)
Start-Sleep -Milliseconds 300
$ni.Dispose()
@{ ok = $true } | ConvertTo-Json -Compress
"""


def notify(title: str, message: str) -> dict[str, Any]:
    run_ps_json(_PS_NOTIFY, env_extra={"FH_TITLE": title[:120], "FH_MSG": message[:500]}, timeout=10.0)
    return {"ok": True, "title": title[:120], "message": message[:500]}
