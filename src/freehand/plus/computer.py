"""Built-in desktop automation engine (screenshots, mouse, keyboard, windows, clipboard).

Provides a native Windows Win32 backend using ctypes + Pillow (zero extra dependencies)
and an injectable backend interface so every tool can be tested offline without touching
the live desktop.
"""
from __future__ import annotations

import base64
import ctypes
from dataclasses import dataclass, field
import io
import json
import os
from pathlib import Path
import platform
import time
from typing import Any

from PIL import Image, ImageChops, ImageDraw

MAX_TYPE_CHARS = 10_000
MAX_CLIPBOARD_CHARS = 200_000
MAX_WAIT_SECONDS = 30.0
MAX_SCROLL_NOTCHES = 100
MAX_DRAG_DURATION = 5.0
MAX_DRAG_STEPS = 60
MAX_REPEAT = 20
MAX_BATCH_ACTIONS = 25

# Canonical key name -> (Win32 VK code, is_extended_key)
WIN_KEY_MAP: dict[str, tuple[int, bool]] = {
    "backspace": (0x08, False),
    "bs": (0x08, False),
    "tab": (0x09, False),
    "clear": (0x0C, False),
    "enter": (0x0D, False),
    "return": (0x0D, False),
    "shift": (0x10, False),
    "lshift": (0xA0, False),
    "rshift": (0xA1, True),
    "ctrl": (0x11, False),
    "control": (0x11, False),
    "lctrl": (0xA2, False),
    "rctrl": (0xA3, True),
    "alt": (0x12, False),
    "menu": (0x12, False),
    "lalt": (0xA4, False),
    "ralt": (0xA5, True),
    "pause": (0x13, False),
    "capslock": (0x14, False),
    "esc": (0x1B, False),
    "escape": (0x1B, False),
    "space": (0x20, False),
    "pageup": (0x21, True),
    "pgup": (0x21, True),
    "pagedown": (0x22, True),
    "pgdn": (0x22, True),
    "end": (0x23, True),
    "home": (0x24, True),
    "left": (0x25, True),
    "up": (0x26, True),
    "right": (0x27, True),
    "down": (0x28, True),
    "printscreen": (0x2C, True),
    "prtsc": (0x2C, True),
    "insert": (0x2D, True),
    "ins": (0x2D, True),
    "delete": (0x2E, True),
    "del": (0x2E, True),
    "win": (0x5B, True),
    "lwin": (0x5B, True),
    "super": (0x5B, True),
    "meta": (0x5B, True),
    "cmd": (0x5B, True),
    "rwin": (0x5C, True),
    "apps": (0x5D, True),
    "numlock": (0x90, True),
    "scrolllock": (0x91, False),
    "volume_mute": (0xAD, True),
    "volume_down": (0xAE, True),
    "volume_up": (0xAF, True),
    "media_next": (0xB0, True),
    "media_prev": (0xB1, True),
    "media_stop": (0xB2, True),
    "media_play_pause": (0xB3, True),
    ";": (0xBA, False),
    "semicolon": (0xBA, False),
    "=": (0xBB, False),
    "equal": (0xBB, False),
    ",": (0xBC, False),
    "comma": (0xBC, False),
    "-": (0xBD, False),
    "minus": (0xBD, False),
    ".": (0xBE, False),
    "period": (0xBE, False),
    "/": (0xBF, False),
    "slash": (0xBF, False),
    "`": (0xC0, False),
    "grave": (0xC0, False),
    "[": (0xDB, False),
    "lbracket": (0xDB, False),
    "\\": (0xDC, False),
    "backslash": (0xDC, False),
    "]": (0xDD, False),
    "rbracket": (0xDD, False),
    "'": (0xDE, False),
    "quote": (0xDE, False),
}
for _i in range(1, 25):
    WIN_KEY_MAP[f"f{_i}"] = (0x6F + _i, False)
for _c in "0123456789":
    WIN_KEY_MAP[_c] = (ord(_c), False)
for _c in "abcdefghijklmnopqrstuvwxyz":
    WIN_KEY_MAP[_c] = (ord(_c.upper()), False)

MODIFIER_KEYS = frozenset({
    "ctrl", "control", "lctrl", "rctrl",
    "alt", "menu", "lalt", "ralt",
    "shift", "lshift", "rshift",
    "win", "lwin", "rwin", "super", "meta", "cmd",
})


class ComputerError(Exception):
    """Raised when a computer-control operation cannot be completed."""


@dataclass
class Rect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def to_dict(self) -> dict[str, int]:
        return {"left": self.left, "top": self.top, "width": self.width, "height": self.height}


@dataclass
class MonitorInfo:
    index: int
    left: int
    top: int
    width: int
    height: int
    primary: bool = False
    work_area: Rect = field(default_factory=lambda: Rect(0, 0, 0, 0))

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
            "primary": self.primary,
            "work_area": self.work_area.to_dict(),
        }


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    pid: int
    left: int
    top: int
    width: int
    height: int
    minimized: bool = False
    maximized: bool = False
    foreground: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "hwnd": self.hwnd,
            "title": self.title,
            "pid": self.pid,
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
            "minimized": self.minimized,
            "maximized": self.maximized,
            "foreground": self.foreground,
        }


def parse_hotkey(spec: str) -> list[str]:
    """Parse a key combo like 'ctrl+shift+s' or 'plus' into canonical key tokens."""
    raw = str(spec or "").strip()
    if not raw:
        raise ComputerError("keys must be a non-empty key name or hotkey such as 'enter' or 'ctrl+c'.")
    if raw == "+":
        tokens = ["equal"]
    else:
        tokens = [part.strip().lower() for part in raw.split("+") if part.strip()]
    if not tokens:
        raise ComputerError(f"Invalid key specification: {spec!r}")
    if len(tokens) > 6:
        raise ComputerError("At most 6 simultaneous keys are allowed in a key combination.")
    out: list[str] = []
    for tok in tokens:
        if tok == "plus":
            tok = "equal"
        if tok not in WIN_KEY_MAP:
            raise ComputerError(f"Unknown key name: {tok!r}. Examples: enter, esc, tab, ctrl+c, alt+tab, win+r, f5.")
        out.append(tok)
    return out


class ComputerBackend:
    """Platform backend interface for desktop automation."""

    platform_name: str = platform.system()

    def virtual_screen(self) -> Rect:
        raise ComputerError(f"Computer control is not supported on {self.platform_name}.")

    def monitors(self) -> list[MonitorInfo]:
        raise ComputerError(f"Computer control is not supported on {self.platform_name}.")

    def cursor_pos(self) -> tuple[int, int]:
        raise ComputerError(f"Computer control is not supported on {self.platform_name}.")

    def capture(self, bbox: tuple[int, int, int, int]) -> Image.Image:
        raise ComputerError(f"Screen capture is not supported on {self.platform_name}.")

    def mouse_move(self, x: int, y: int) -> tuple[int, int]:
        raise ComputerError(f"Mouse control is not supported on {self.platform_name}.")

    def mouse_button(self, button: str, down: bool) -> None:
        raise ComputerError(f"Mouse control is not supported on {self.platform_name}.")

    def mouse_scroll(self, delta_y: int, delta_x: int) -> None:
        raise ComputerError(f"Mouse scroll is not supported on {self.platform_name}.")

    def key_type(self, text: str, interval: float = 0.0) -> None:
        raise ComputerError(f"Keyboard typing is not supported on {self.platform_name}.")

    def key_combo(self, keys: list[str]) -> None:
        raise ComputerError(f"Keyboard shortcuts are not supported on {self.platform_name}.")

    def list_windows(self) -> list[WindowInfo]:
        raise ComputerError(f"Window enumeration is not supported on {self.platform_name}.")

    def window_action(
        self,
        hwnd: int,
        action: str,
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> None:
        raise ComputerError(f"Window management is not supported on {self.platform_name}.")

    def clipboard_get(self) -> str:
        raise ComputerError(f"Clipboard read is not supported on {self.platform_name}.")

    def clipboard_set(self, text: str) -> None:
        raise ComputerError(f"Clipboard write is not supported on {self.platform_name}.")

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def ui_tree(
        self,
        hwnd: int = 0,
        max_depth: int = 6,
        max_elements: int = 120,
        interactive_only: bool = True,
    ) -> dict[str, Any]:
        raise ComputerError(f"UI Automation is not supported on {self.platform_name}.")

    def ui_action(
        self,
        *,
        hwnd: int = 0,
        name: str = "",
        automation_id: str = "",
        control_type: str = "",
        occurrence: int = 0,
        mode: str = "invoke",
        value: str = "",
    ) -> dict[str, Any]:
        raise ComputerError(f"UI Automation is not supported on {self.platform_name}.")

    def ocr_image(self, img: Image.Image, language: str = "") -> dict[str, Any]:
        raise ComputerError(f"Native OCR is not supported on {self.platform_name}.")

    def launch_app(self, target: str, args: list[str] | None = None, cwd: str | None = None) -> dict[str, Any]:
        raise ComputerError(f"App launching is not supported on {self.platform_name}.")

    def list_processes(self, filter_text: str = "", limit: int = 50) -> list[dict[str, Any]]:
        raise ComputerError(f"Process listing is not supported on {self.platform_name}.")

    def kill_process(self, pid: int | None = None, name: str = "", force: bool = False) -> dict[str, Any]:
        raise ComputerError(f"Process termination is not supported on {self.platform_name}.")

    def system_info(self) -> dict[str, Any]:
        raise ComputerError(f"System info is not supported on {self.platform_name}.")

    def notify(self, title: str, message: str) -> dict[str, Any]:
        raise ComputerError(f"Desktop notifications are not supported on {self.platform_name}.")


# ---- Windows Win32 backend --------------------------------------------------------------------------------------- #
if os.name == "nt":
    from ctypes import wintypes

    _ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", _ULONG_PTR),
        ]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", _ULONG_PTR),
        ]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [
            ("mi", _MOUSEINPUT),
            ("ki", _KEYBDINPUT),
            ("hi", _HARDWAREINPUT),
        ]

    class _INPUT(ctypes.Structure):
        _anonymous_ = ("_u",)
        _fields_ = [
            ("type", wintypes.DWORD),
            ("_u", _INPUTUNION),
        ]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    _INPUT_MOUSE = 0
    _INPUT_KEYBOARD = 1

    _MOUSEEVENTF_MOVE = 0x0001
    _MOUSEEVENTF_LEFTDOWN = 0x0002
    _MOUSEEVENTF_LEFTUP = 0x0004
    _MOUSEEVENTF_RIGHTDOWN = 0x0008
    _MOUSEEVENTF_RIGHTUP = 0x0010
    _MOUSEEVENTF_MIDDLEDOWN = 0x0020
    _MOUSEEVENTF_MIDDLEUP = 0x0040
    _MOUSEEVENTF_WHEEL = 0x0800
    _MOUSEEVENTF_HWHEEL = 0x01000
    _MOUSEEVENTF_VIRTUALDESK = 0x4000
    _MOUSEEVENTF_ABSOLUTE = 0x8000

    _KEYEVENTF_EXTENDEDKEY = 0x0001
    _KEYEVENTF_KEYUP = 0x0002
    _KEYEVENTF_UNICODE = 0x0004

    _SM_XVIRTUALSCREEN = 76
    _SM_YVIRTUALSCREEN = 77
    _SM_CXVIRTUALSCREEN = 78
    _SM_CYVIRTUALSCREEN = 79

    _SW_MAXIMIZE = 3
    _SW_MINIMIZE = 6
    _SW_RESTORE = 9
    _WM_CLOSE = 0x0010
    _CF_UNICODETEXT = 13
    _GMEM_MOVEABLE = 0x0002
    _WHEEL_DELTA = 120

    _MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )
    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    _DPI_INITIALIZED = False

    def _enable_dpi_awareness() -> None:
        """Align Win32 coordinates with physical pixels captured by ImageGrab on HiDPI displays."""
        global _DPI_INITIALIZED
        if _DPI_INITIALIZED:
            return
        _DPI_INITIALIZED = True
        try:
            user32 = ctypes.windll.user32
            user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
            if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return
        except (AttributeError, OSError):
            pass
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            return
        except (AttributeError, OSError):
            pass
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass

    class WindowsBackend(ComputerBackend):
        """Native Win32 automation backend using user32/kernel32 and Pillow ImageGrab."""

        platform_name = "Windows"

        def __init__(self) -> None:
            _enable_dpi_awareness()
            self._user32 = ctypes.WinDLL("user32", use_last_error=True)
            self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._configure_ctypes()

        def _configure_ctypes(self) -> None:
            u = self._user32
            k = self._kernel32
            u.GetSystemMetrics.argtypes = [ctypes.c_int]
            u.GetSystemMetrics.restype = ctypes.c_int
            u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            u.GetCursorPos.restype = wintypes.BOOL
            u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
            u.SendInput.restype = wintypes.UINT
            u.EnumDisplayMonitors.argtypes = [
                wintypes.HDC, ctypes.POINTER(wintypes.RECT), _MONITORENUMPROC, wintypes.LPARAM
            ]
            u.EnumDisplayMonitors.restype = wintypes.BOOL
            u.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
            u.GetMonitorInfoW.restype = wintypes.BOOL
            u.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
            u.EnumWindows.restype = wintypes.BOOL
            u.IsWindowVisible.argtypes = [wintypes.HWND]
            u.IsWindowVisible.restype = wintypes.BOOL
            u.IsWindow.argtypes = [wintypes.HWND]
            u.IsWindow.restype = wintypes.BOOL
            u.IsIconic.argtypes = [wintypes.HWND]
            u.IsIconic.restype = wintypes.BOOL
            u.IsZoomed.argtypes = [wintypes.HWND]
            u.IsZoomed.restype = wintypes.BOOL
            u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
            u.GetWindowTextLengthW.restype = ctypes.c_int
            u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
            u.GetWindowTextW.restype = ctypes.c_int
            u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            u.GetWindowRect.restype = wintypes.BOOL
            u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            u.GetWindowThreadProcessId.restype = wintypes.DWORD
            u.GetForegroundWindow.argtypes = []
            u.GetForegroundWindow.restype = wintypes.HWND
            u.SetForegroundWindow.argtypes = [wintypes.HWND]
            u.SetForegroundWindow.restype = wintypes.BOOL
            u.BringWindowToTop.argtypes = [wintypes.HWND]
            u.BringWindowToTop.restype = wintypes.BOOL
            u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            u.ShowWindow.restype = wintypes.BOOL
            u.MoveWindow.argtypes = [
                wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.BOOL
            ]
            u.MoveWindow.restype = wintypes.BOOL
            u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            u.PostMessageW.restype = wintypes.BOOL
            u.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
            u.AttachThreadInput.restype = wintypes.BOOL
            u.OpenClipboard.argtypes = [wintypes.HWND]
            u.OpenClipboard.restype = wintypes.BOOL
            u.CloseClipboard.argtypes = []
            u.CloseClipboard.restype = wintypes.BOOL
            u.EmptyClipboard.argtypes = []
            u.EmptyClipboard.restype = wintypes.BOOL
            u.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
            u.IsClipboardFormatAvailable.restype = wintypes.BOOL
            u.GetClipboardData.argtypes = [wintypes.UINT]
            u.GetClipboardData.restype = ctypes.c_void_p
            u.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
            u.SetClipboardData.restype = ctypes.c_void_p

            k.GetCurrentThreadId.argtypes = []
            k.GetCurrentThreadId.restype = wintypes.DWORD
            k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
            k.GlobalAlloc.restype = ctypes.c_void_p
            k.GlobalLock.argtypes = [ctypes.c_void_p]
            k.GlobalLock.restype = ctypes.c_void_p
            k.GlobalUnlock.argtypes = [ctypes.c_void_p]
            k.GlobalUnlock.restype = wintypes.BOOL
            k.GlobalFree.argtypes = [ctypes.c_void_p]
            k.GlobalFree.restype = ctypes.c_void_p

        def _send_inputs(self, events: list[_INPUT]) -> None:
            if not events:
                return
            arr = (_INPUT * len(events))(*events)
            sent = self._user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
            if sent != len(events):
                err = ctypes.get_last_error()
                raise ComputerError(f"SendInput sent {sent}/{len(events)} events (Win32 error {err}).")

        def virtual_screen(self) -> Rect:
            u = self._user32
            left = int(u.GetSystemMetrics(_SM_XVIRTUALSCREEN))
            top = int(u.GetSystemMetrics(_SM_YVIRTUALSCREEN))
            width = max(1, int(u.GetSystemMetrics(_SM_CXVIRTUALSCREEN)))
            height = max(1, int(u.GetSystemMetrics(_SM_CYVIRTUALSCREEN)))
            return Rect(left, top, width, height)

        def monitors(self) -> list[MonitorInfo]:
            found: list[MonitorInfo] = []

            def _cb(hmon: Any, _hdc: Any, _rect: Any, _lparam: Any) -> bool:
                info = _MONITORINFO()
                info.cbSize = ctypes.sizeof(_MONITORINFO)
                if self._user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                    m = info.rcMonitor
                    w = info.rcWork
                    found.append(MonitorInfo(
                        index=len(found),
                        left=m.left,
                        top=m.top,
                        width=max(1, m.right - m.left),
                        height=max(1, m.bottom - m.top),
                        primary=bool(info.dwFlags & 1),
                        work_area=Rect(w.left, w.top, max(1, w.right - w.left), max(1, w.bottom - w.top)),
                    ))
                return True

            cb = _MONITORENUMPROC(_cb)
            self._user32.EnumDisplayMonitors(None, None, cb, 0)
            if not found:
                vs = self.virtual_screen()
                return [MonitorInfo(0, vs.left, vs.top, vs.width, vs.height, True, vs)]
            # Keep primary monitor first as index 0 for predictable addressing.
            found.sort(key=lambda mon: (not mon.primary, mon.left, mon.top))
            for idx, mon in enumerate(found):
                mon.index = idx
            return found

        def cursor_pos(self) -> tuple[int, int]:
            pt = wintypes.POINT()
            if not self._user32.GetCursorPos(ctypes.byref(pt)):
                err = ctypes.get_last_error()
                hint = " (desktop is locked or non-interactive)" if err == 5 else ""
                raise ComputerError(f"GetCursorPos failed (Win32 error {err}){hint}.")
            return int(pt.x), int(pt.y)

        def capture(self, bbox: tuple[int, int, int, int]) -> Image.Image:
            from PIL import ImageGrab
            try:
                return ImageGrab.grab(bbox=bbox, all_screens=True)
            except Exception as exc:
                raise ComputerError(f"Screen capture failed: {exc}") from None

        def mouse_move(self, x: int, y: int) -> tuple[int, int]:
            vs = self.virtual_screen()
            nx = round((x - vs.left) * 65535 / max(1, vs.width - 1))
            ny = round((y - vs.top) * 65535 / max(1, vs.height - 1))
            nx = max(0, min(65535, nx))
            ny = max(0, min(65535, ny))
            ev = _INPUT(type=_INPUT_MOUSE, mi=_MOUSEINPUT(
                dx=nx,
                dy=ny,
                dwFlags=_MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK,
            ))
            self._send_inputs([ev])
            return self.cursor_pos()

        def mouse_button(self, button: str, down: bool) -> None:
            flag_map = {
                ("left", True): _MOUSEEVENTF_LEFTDOWN,
                ("left", False): _MOUSEEVENTF_LEFTUP,
                ("right", True): _MOUSEEVENTF_RIGHTDOWN,
                ("right", False): _MOUSEEVENTF_RIGHTUP,
                ("middle", True): _MOUSEEVENTF_MIDDLEDOWN,
                ("middle", False): _MOUSEEVENTF_MIDDLEUP,
            }
            ev = _INPUT(type=_INPUT_MOUSE, mi=_MOUSEINPUT(dwFlags=flag_map[(button, down)]))
            self._send_inputs([ev])

        def mouse_scroll(self, delta_y: int, delta_x: int) -> None:
            events: list[_INPUT] = []
            if delta_y:
                data = ctypes.c_uint32(delta_y * _WHEEL_DELTA).value
                events.append(_INPUT(type=_INPUT_MOUSE, mi=_MOUSEINPUT(mouseData=data, dwFlags=_MOUSEEVENTF_WHEEL)))
            if delta_x:
                data = ctypes.c_uint32(delta_x * _WHEEL_DELTA).value
                events.append(_INPUT(type=_INPUT_MOUSE, mi=_MOUSEINPUT(mouseData=data, dwFlags=_MOUSEEVENTF_HWHEEL)))
            self._send_inputs(events)

        def _vk_event(self, vk: int, extended: bool, keyup: bool) -> _INPUT:
            flags = (_KEYEVENTF_EXTENDEDKEY if extended else 0) | (_KEYEVENTF_KEYUP if keyup else 0)
            return _INPUT(type=_INPUT_KEYBOARD, ki=_KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags))

        def _unicode_events(self, ch: str) -> list[_INPUT]:
            if ch == "\n":
                return [self._vk_event(0x0D, False, False), self._vk_event(0x0D, False, True)]
            if ch == "\t":
                return [self._vk_event(0x09, False, False), self._vk_event(0x09, False, True)]
            raw = ch.encode("utf-16-le")
            units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
            events: list[_INPUT] = []
            for code in units:
                events.append(_INPUT(type=_INPUT_KEYBOARD, ki=_KEYBDINPUT(
                    wVk=0, wScan=code, dwFlags=_KEYEVENTF_UNICODE,
                )))
                events.append(_INPUT(type=_INPUT_KEYBOARD, ki=_KEYBDINPUT(
                    wVk=0, wScan=code, dwFlags=_KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP,
                )))
            return events

        def key_type(self, text: str, interval: float = 0.0) -> None:
            normalized = text.replace("\r\n", "\n").replace("\r", "\n")
            if interval <= 0:
                batch: list[_INPUT] = []
                for ch in normalized:
                    batch.extend(self._unicode_events(ch))
                    if len(batch) >= 256:
                        self._send_inputs(batch)
                        batch = []
                if batch:
                    self._send_inputs(batch)
            else:
                for ch in normalized:
                    self._send_inputs(self._unicode_events(ch))
                    time.sleep(interval)

        def key_combo(self, keys: list[str]) -> None:
            mods = [k for k in keys[:-1] if k in MODIFIER_KEYS]
            non_mods = [k for k in keys if k not in mods]
            if not non_mods:
                # Single modifier tap (e.g. 'win').
                non_mods = [keys[-1]]
                mods = keys[:-1]
            pressed: list[tuple[int, bool]] = []
            try:
                for m in mods:
                    vk, ext = WIN_KEY_MAP[m]
                    self._send_inputs([self._vk_event(vk, ext, False)])
                    pressed.append((vk, ext))
                for k in non_mods:
                    vk, ext = WIN_KEY_MAP[k]
                    self._send_inputs([self._vk_event(vk, ext, False), self._vk_event(vk, ext, True)])
            finally:
                for vk, ext in reversed(pressed):
                    self._send_inputs([self._vk_event(vk, ext, True)])

        def list_windows(self) -> list[WindowInfo]:
            u = self._user32
            fg = int(u.GetForegroundWindow() or 0)
            items: list[WindowInfo] = []

            def _cb(hwnd: int, _lparam: Any) -> bool:
                if not u.IsWindowVisible(hwnd):
                    return True
                length = u.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                u.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.strip()
                if not title:
                    return True
                rect = wintypes.RECT()
                if not u.GetWindowRect(hwnd, ctypes.byref(rect)):
                    return True
                width = rect.right - rect.left
                height = rect.bottom - rect.top
                minimized = bool(u.IsIconic(hwnd))
                if not minimized and (width <= 1 or height <= 1):
                    return True
                pid = wintypes.DWORD(0)
                u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                items.append(WindowInfo(
                    hwnd=int(hwnd),
                    title=title,
                    pid=int(pid.value),
                    left=int(rect.left),
                    top=int(rect.top),
                    width=max(0, int(width)),
                    height=max(0, int(height)),
                    minimized=minimized,
                    maximized=bool(u.IsZoomed(hwnd)),
                    foreground=(int(hwnd) == fg),
                ))
                return True

            cb = _WNDENUMPROC(_cb)
            u.EnumWindows(cb, 0)
            return items

        def window_action(
            self,
            hwnd: int,
            action: str,
            x: int | None = None,
            y: int | None = None,
            width: int | None = None,
            height: int | None = None,
        ) -> None:
            u = self._user32
            if not u.IsWindow(hwnd):
                raise ComputerError(f"Window handle {hwnd} no longer exists.")
            if action == "minimize":
                u.ShowWindow(hwnd, _SW_MINIMIZE)
            elif action == "maximize":
                u.ShowWindow(hwnd, _SW_MAXIMIZE)
            elif action == "restore":
                u.ShowWindow(hwnd, _SW_RESTORE)
            elif action == "close":
                if not u.PostMessageW(hwnd, _WM_CLOSE, 0, 0):
                    raise ComputerError(f"Could not post WM_CLOSE to window {hwnd}.")
            elif action == "move":
                rect = wintypes.RECT()
                u.GetWindowRect(hwnd, ctypes.byref(rect))
                nx = rect.left if x is None else x
                ny = rect.top if y is None else y
                nw = (rect.right - rect.left) if width is None else width
                nh = (rect.bottom - rect.top) if height is None else height
                if u.IsIconic(hwnd):
                    u.ShowWindow(hwnd, _SW_RESTORE)
                if not u.MoveWindow(hwnd, nx, ny, nw, nh, True):
                    raise ComputerError(f"MoveWindow failed for {hwnd} (Win32 error {ctypes.get_last_error()}).")
            elif action == "focus":
                if u.IsIconic(hwnd):
                    u.ShowWindow(hwnd, _SW_RESTORE)
                if not u.SetForegroundWindow(hwnd):
                    # Temporarily attach thread input when Windows blocks background foreground switches.
                    fg = u.GetForegroundWindow()
                    cur_tid = self._kernel32.GetCurrentThreadId()
                    fg_tid = u.GetWindowThreadProcessId(fg, None) if fg else 0
                    attached = bool(fg_tid and fg_tid != cur_tid and u.AttachThreadInput(cur_tid, fg_tid, True))
                    try:
                        u.BringWindowToTop(hwnd)
                        u.SetForegroundWindow(hwnd)
                    finally:
                        if attached:
                            u.AttachThreadInput(cur_tid, fg_tid, False)
            else:
                raise ComputerError(f"Unknown window action: {action!r}")

        def _open_clipboard_retry(self) -> None:
            for _ in range(10):
                if self._user32.OpenClipboard(None):
                    return
                time.sleep(0.02)
            raise ComputerError("Clipboard is currently locked by another application.")

        def clipboard_get(self) -> str:
            u = self._user32
            k = self._kernel32
            self._open_clipboard_retry()
            try:
                if not u.IsClipboardFormatAvailable(_CF_UNICODETEXT):
                    return ""
                handle = u.GetClipboardData(_CF_UNICODETEXT)
                if not handle:
                    return ""
                ptr = k.GlobalLock(handle)
                if not ptr:
                    return ""
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    k.GlobalUnlock(handle)
            finally:
                u.CloseClipboard()

        def clipboard_set(self, text: str) -> None:
            u = self._user32
            k = self._kernel32
            raw = (text + "\x00").encode("utf-16-le")
            hmem = k.GlobalAlloc(_GMEM_MOVEABLE, len(raw))
            if not hmem:
                raise ComputerError("GlobalAlloc failed while writing clipboard.")
            ptr = k.GlobalLock(hmem)
            if not ptr:
                k.GlobalFree(hmem)
                raise ComputerError("GlobalLock failed while writing clipboard.")
            try:
                ctypes.memmove(ptr, raw, len(raw))
            finally:
                k.GlobalUnlock(hmem)
            try:
                self._open_clipboard_retry()
            except Exception:
                k.GlobalFree(hmem)
                raise
            try:
                u.EmptyClipboard()
                if not u.SetClipboardData(_CF_UNICODETEXT, hmem):
                    k.GlobalFree(hmem)
                    raise ComputerError(f"SetClipboardData failed (Win32 error {ctypes.get_last_error()}).")
            finally:
                u.CloseClipboard()

        def ui_tree(
            self,
            hwnd: int = 0,
            max_depth: int = 6,
            max_elements: int = 120,
            interactive_only: bool = True,
        ) -> dict[str, Any]:
            from freehand.plus import computer_win
            try:
                return computer_win.uia_tree(
                    hwnd=hwnd, max_depth=max_depth, max_elements=max_elements, interactive_only=interactive_only,
                )
            except RuntimeError as exc:
                raise ComputerError(str(exc)) from None

        def ui_action(
            self,
            *,
            hwnd: int = 0,
            name: str = "",
            automation_id: str = "",
            control_type: str = "",
            occurrence: int = 0,
            mode: str = "invoke",
            value: str = "",
        ) -> dict[str, Any]:
            from freehand.plus import computer_win
            try:
                return computer_win.uia_action(
                    hwnd=hwnd,
                    name=name,
                    automation_id=automation_id,
                    control_type=control_type,
                    occurrence=occurrence,
                    mode=mode,
                    value=value,
                )
            except RuntimeError as exc:
                raise ComputerError(str(exc)) from None

        def ocr_image(self, img: Image.Image, language: str = "") -> dict[str, Any]:
            from freehand.plus import computer_win
            try:
                return computer_win.ocr_image(img, language=language)
            except RuntimeError as exc:
                raise ComputerError(str(exc)) from None

        def launch_app(self, target: str, args: list[str] | None = None, cwd: str | None = None) -> dict[str, Any]:
            from freehand.plus import computer_win
            try:
                return computer_win.launch_app(target, args=args, cwd=cwd)
            except RuntimeError as exc:
                raise ComputerError(str(exc)) from None

        def list_processes(self, filter_text: str = "", limit: int = 50) -> list[dict[str, Any]]:
            from freehand.plus import computer_win
            try:
                return computer_win.list_processes(filter_text=filter_text, limit=limit)
            except RuntimeError as exc:
                raise ComputerError(str(exc)) from None

        def kill_process(self, pid: int | None = None, name: str = "", force: bool = False) -> dict[str, Any]:
            from freehand.plus import computer_win
            try:
                return computer_win.kill_process(pid=pid, name=name, force=force)
            except RuntimeError as exc:
                raise ComputerError(str(exc)) from None

        def system_info(self) -> dict[str, Any]:
            from freehand.plus import computer_win
            try:
                return computer_win.system_info()
            except RuntimeError as exc:
                raise ComputerError(str(exc)) from None

        def notify(self, title: str, message: str) -> dict[str, Any]:
            from freehand.plus import computer_win
            try:
                return computer_win.notify(title, message)
            except RuntimeError as exc:
                raise ComputerError(str(exc)) from None


class MockBackend(ComputerBackend):
    """In-memory fake desktop backend used for deterministic offline tests."""

    platform_name = "MockOS"

    def __init__(self, width: int = 1920, height: int = 1080) -> None:
        self._screen = Rect(0, 0, width, height)
        self._monitors = [
            MonitorInfo(0, 0, 0, width, height, True, Rect(0, 0, width, height - 40)),
        ]
        self._cursor = (width // 2, height // 2)
        self._windows = [
            WindowInfo(1001, "Notepad - scratch.txt", 4242, 100, 100, 800, 600, foreground=True),
            WindowInfo(1002, "FreeHand Plus", 5150, 200, 120, 1280, 820, foreground=False),
            WindowInfo(1003, "Calculator", 6100, 40, 40, 320, 480, minimized=True, foreground=False),
        ]
        self._clipboard = "initial clipboard"
        self._ui_elements: list[dict[str, Any]] = [
            {
                "id": 1, "name": "File", "control_type": "MenuItem", "automation_id": "MenuFile",
                "left": 110, "top": 130, "width": 44, "height": 24, "center_x": 132, "center_y": 142,
                "enabled": True, "value": "", "patterns": ["Invoke", "ExpandCollapse"], "depth": 1,
            },
            {
                "id": 2, "name": "Text Editor", "control_type": "Edit", "automation_id": "15",
                "left": 110, "top": 160, "width": 780, "height": 480, "center_x": 500, "center_y": 400,
                "enabled": True, "value": "hello", "patterns": ["Value"], "depth": 1,
            },
            {
                "id": 3, "name": "Save", "control_type": "Button", "automation_id": "BtnSave",
                "left": 780, "top": 650, "width": 90, "height": 32, "center_x": 825, "center_y": 666,
                "enabled": True, "value": "", "patterns": ["Invoke"], "depth": 1,
            },
        ]
        self._processes: list[dict[str, Any]] = [
            {"pid": 4242, "name": "notepad", "memory_mb": 24.5, "window_title": "Notepad - scratch.txt"},
            {"pid": 5150, "name": "FreeHand Plus", "memory_mb": 112.0, "window_title": "FreeHand Plus"},
            {"pid": 6100, "name": "CalculatorApp", "memory_mb": 31.2, "window_title": "Calculator"},
        ]
        self.events: list[tuple[str, Any]] = []

    def virtual_screen(self) -> Rect:
        return self._screen

    def monitors(self) -> list[MonitorInfo]:
        return list(self._monitors)

    def cursor_pos(self) -> tuple[int, int]:
        return self._cursor

    def capture(self, bbox: tuple[int, int, int, int]) -> Image.Image:
        self.events.append(("capture", bbox))
        w = max(1, bbox[2] - bbox[0])
        h = max(1, bbox[3] - bbox[1])
        img = Image.new("RGB", (w, h), (32, 48, 72))
        draw = ImageDraw.Draw(img)
        draw.rectangle([4, 4, max(4, w - 5), max(4, h - 5)], outline=(90, 180, 255), width=2)
        return img

    def mouse_move(self, x: int, y: int) -> tuple[int, int]:
        self._cursor = (x, y)
        self.events.append(("mouse_move", (x, y)))
        return self._cursor

    def mouse_button(self, button: str, down: bool) -> None:
        self.events.append(("mouse_button", (button, down, self._cursor)))

    def mouse_scroll(self, delta_y: int, delta_x: int) -> None:
        self.events.append(("mouse_scroll", (delta_y, delta_x, self._cursor)))

    def key_type(self, text: str, interval: float = 0.0) -> None:
        self.events.append(("key_type", (text, interval)))

    def key_combo(self, keys: list[str]) -> None:
        self.events.append(("key_combo", list(keys)))

    def list_windows(self) -> list[WindowInfo]:
        return [WindowInfo(**w.to_dict()) for w in self._windows]

    def window_action(
        self,
        hwnd: int,
        action: str,
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> None:
        target = next((w for w in self._windows if w.hwnd == hwnd), None)
        if target is None:
            raise ComputerError(f"Window handle {hwnd} not found.")
        self.events.append(("window_action", (hwnd, action, x, y, width, height)))
        if action == "focus":
            for w in self._windows:
                w.foreground = (w.hwnd == hwnd)
            target.minimized = False
        elif action == "minimize":
            target.minimized = True
            target.maximized = False
            target.foreground = False
        elif action == "maximize":
            target.minimized = False
            target.maximized = True
        elif action == "restore":
            target.minimized = False
            target.maximized = False
        elif action == "move":
            if x is not None:
                target.left = x
            if y is not None:
                target.top = y
            if width is not None:
                target.width = width
            if height is not None:
                target.height = height
        elif action == "close":
            self._windows = [w for w in self._windows if w.hwnd != hwnd]
        else:
            raise ComputerError(f"Unknown window action: {action!r}")

    def clipboard_get(self) -> str:
        self.events.append(("clipboard_get", None))
        return self._clipboard

    def clipboard_set(self, text: str) -> None:
        self._clipboard = text
        self.events.append(("clipboard_set", text))

    def sleep(self, seconds: float) -> None:
        self.events.append(("sleep", seconds))

    def ui_tree(
        self,
        hwnd: int = 0,
        max_depth: int = 6,
        max_elements: int = 120,
        interactive_only: bool = True,
    ) -> dict[str, Any]:
        self.events.append(("ui_tree", (hwnd, max_depth, max_elements, interactive_only)))
        win = next((w for w in self._windows if (w.hwnd == hwnd if hwnd else w.foreground)), self._windows[0])
        return {
            "window_title": win.title,
            "hwnd": win.hwnd,
            "elements": [dict(e) for e in self._ui_elements[:max_elements]],
        }

    def ui_action(
        self,
        *,
        hwnd: int = 0,
        name: str = "",
        automation_id: str = "",
        control_type: str = "",
        occurrence: int = 0,
        mode: str = "invoke",
        value: str = "",
    ) -> dict[str, Any]:
        matches = []
        for e in self._ui_elements:
            if automation_id and e["automation_id"].lower() != automation_id.lower():
                continue
            if control_type and e["control_type"].lower() != control_type.lower():
                continue
            if name and name.lower() not in e["name"].lower():
                continue
            matches.append(e)
        if not matches:
            return {"ok": False, "error": "No matching UI element found."}
        target = matches[max(0, min(occurrence, len(matches) - 1))]
        self.events.append(("ui_action", (target["name"], mode, value)))
        if mode == "set_value":
            target["value"] = value
            method = "ValuePattern"
        else:
            method = "InvokePattern"
        return {"ok": True, "method": method, **target}

    def ocr_image(self, img: Image.Image, language: str = "") -> dict[str, Any]:
        self.events.append(("ocr_image", (img.size, language)))
        return {
            "language": language or "zh-Hans-CN",
            "text": "Save 提交\nCancel 取消",
            "lines": [
                {
                    "text": "Save 提交",
                    "words": [
                        {"text": "Save", "left": 80, "top": 40, "width": 50, "height": 20},
                        {"text": "提交", "left": 140, "top": 40, "width": 44, "height": 20},
                    ],
                },
                {
                    "text": "Cancel 取消",
                    "words": [
                        {"text": "Cancel", "left": 80, "top": 90, "width": 66, "height": 20},
                        {"text": "取消", "left": 154, "top": 90, "width": 44, "height": 20},
                    ],
                },
            ],
        }

    def launch_app(self, target: str, args: list[str] | None = None, cwd: str | None = None) -> dict[str, Any]:
        self.events.append(("launch_app", (target, args or [], cwd)))
        new_hwnd = max((w.hwnd for w in self._windows), default=1000) + 1
        self._windows.append(WindowInfo(new_hwnd, f"{target} - Launched", 7700, 120, 120, 900, 640))
        return {"ok": True, "launched": target, "mode": "process", "pid": 7700}

    def list_processes(self, filter_text: str = "", limit: int = 50) -> list[dict[str, Any]]:
        needle = filter_text.strip().lower()
        rows = [
            p for p in self._processes
            if not needle or needle in p["name"].lower() or needle in p["window_title"].lower()
        ]
        return rows[:limit]

    def kill_process(self, pid: int | None = None, name: str = "", force: bool = False) -> dict[str, Any]:
        self.events.append(("kill_process", (pid, name, force)))
        before = len(self._processes)
        if pid is not None:
            self._processes = [p for p in self._processes if p["pid"] != pid]
        else:
            needle = name.lower().removesuffix(".exe")
            self._processes = [p for p in self._processes if p["name"].lower() != needle]
        if len(self._processes) == before:
            raise ComputerError("Process not found.")
        return {"ok": True, "pid": pid, "name": name, "force": force}

    def system_info(self) -> dict[str, Any]:
        return {
            "os": "MockOS 11 Pro",
            "version": "10.0.26100",
            "hostname": "MOCK-PC",
            "user": "tester",
            "cpu_cores": 8,
            "ram_total_gb": 32.0,
            "ram_free_gb": 18.4,
            "disks": [{"drive": "C:", "total_gb": 512.0, "free_gb": 220.5}],
            "battery": {"percent": 86, "charging": True},
        }

    def notify(self, title: str, message: str) -> dict[str, Any]:
        self.events.append(("notify", (title, message)))
        return {"ok": True, "title": title, "message": message}


def default_backend() -> ComputerBackend:
    if os.environ.get("FREEHAND_COMPUTER_BACKEND", "").strip().lower() == "mock":
        return MockBackend()
    if os.name == "nt":
        return WindowsBackend()
    return ComputerBackend()


# ---- Grid overlay helper ----------------------------------------------------------------------------------------- #
def _draw_coordinate_grid(
    img: Image.Image,
    origin_x: int,
    origin_y: int,
    orig_w: int,
    orig_h: int,
    step: int,
) -> Image.Image:
    """Overlay screen-coordinate grid lines so vision models can read exact click targets."""
    rgba = img.convert("RGBA")
    overlay = Image.new("RGBA", rgba.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    iw, ih = rgba.size
    sx = iw / max(1, orig_w)
    sy = ih / max(1, orig_h)
    line_color = (255, 64, 64, 110)
    bg_color = (20, 20, 20, 175)
    txt_color = (255, 255, 255, 235)

    for dx in range(step, orig_w, step):
        px = round(dx * sx)
        draw.line([(px, 0), (px, ih)], fill=line_color, width=1)
        label = str(origin_x + dx)
        draw.rectangle([px + 2, 2, px + 6 * len(label) + 6, 15], fill=bg_color)
        draw.text((px + 4, 3), label, fill=txt_color)

    for dy in range(step, orig_h, step):
        py = round(dy * sy)
        draw.line([(0, py), (iw, py)], fill=line_color, width=1)
        label = str(origin_y + dy)
        draw.rectangle([2, py + 2, 6 * len(label) + 6, py + 15], fill=bg_color)
        draw.text((4, py + 3), label, fill=txt_color)

    return Image.alpha_composite(rgba, overlay).convert("RGB")


def _draw_ui_annotations(
    img: Image.Image,
    elements: list[dict[str, Any]],
    origin_x: int,
    origin_y: int,
    orig_w: int,
    orig_h: int,
) -> Image.Image:
    """Draw Set-of-Mark numbered bounding boxes (#1, #2, ...) for UI Automation controls."""
    rgba = img.convert("RGBA")
    overlay = Image.new("RGBA", rgba.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    iw, ih = rgba.size
    sx = iw / max(1, orig_w)
    sy = ih / max(1, orig_h)
    palette = [
        (239, 68, 68, 220),
        (59, 130, 246, 220),
        (16, 185, 129, 220),
        (245, 158, 11, 220),
        (168, 85, 247, 220),
    ]
    for idx, el in enumerate(elements):
        ex = int(el.get("left", 0)) - origin_x
        ey = int(el.get("top", 0)) - origin_y
        ew = int(el.get("width", 0))
        eh = int(el.get("height", 0))
        if ew <= 1 or eh <= 1:
            continue
        x1 = max(0, min(iw - 1, round(ex * sx)))
        y1 = max(0, min(ih - 1, round(ey * sy)))
        x2 = max(0, min(iw - 1, round((ex + ew) * sx)))
        y2 = max(0, min(ih - 1, round((ey + eh) * sy)))
        if x2 <= x1 + 2 or y2 <= y1 + 2:
            continue
        color = palette[idx % len(palette)]
        draw.rectangle([x1, y1, x2, y2], outline=color, width=2)
        tag = f"#{el.get('id', idx + 1)}"
        tw = 6 * len(tag) + 6
        ty = max(0, y1 - 14)
        draw.rectangle([x1, ty, min(iw - 1, x1 + tw), min(ih - 1, ty + 14)], fill=color)
        draw.text((x1 + 3, ty + 2), tag, fill=(255, 255, 255, 255))
    return Image.alpha_composite(rgba, overlay).convert("RGB")


# ---- Validation helpers ------------------------------------------------------------------------------------------ #
def _as_int(val: Any, name: str, *, lo: int | None = None, hi: int | None = None) -> int:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ComputerError(f"{name} must be an integer.")
    num = int(round(val))
    if lo is not None and num < lo:
        raise ComputerError(f"{name} must be >= {lo} (got {num}).")
    if hi is not None and num > hi:
        raise ComputerError(f"{name} must be <= {hi} (got {num}).")
    return num


def _as_float(val: Any, name: str, *, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ComputerError(f"{name} must be a number.")
    num = float(val)
    if lo is not None and num < lo:
        raise ComputerError(f"{name} must be >= {lo:g} (got {num:g}).")
    if hi is not None and num > hi:
        raise ComputerError(f"{name} must be <= {hi:g} (got {num:g}).")
    return num


def _as_bool(val: Any, name: str) -> bool:
    if not isinstance(val, bool):
        raise ComputerError(f"{name} must be true or false.")
    return val


def _json_result(payload: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}]}


# ---- Tool controller --------------------------------------------------------------------------------------------- #
class ComputerController:
    """High-level validated desktop tools backed by a ComputerBackend."""

    def __init__(self, backend: ComputerBackend | None = None) -> None:
        self.backend = backend or default_backend()

    def _validate_point(self, x: int, y: int) -> tuple[int, int]:
        vs = self.backend.virtual_screen()
        if not (vs.left <= x < vs.right and vs.top <= y < vs.bottom):
            raise ComputerError(
                f"Point ({x}, {y}) is outside the virtual screen "
                f"x=[{vs.left}, {vs.right - 1}], y=[{vs.top}, {vs.bottom - 1}]."
            )
        return x, y

    def _find_window(self, hwnd: int | None = None, title: str = "") -> WindowInfo:
        windows = self.backend.list_windows()
        if hwnd is not None:
            for w in windows:
                if w.hwnd == hwnd:
                    return w
            raise ComputerError(f"No visible window with hwnd={hwnd}.")
        needle = title.strip().lower()
        if not needle:
            raise ComputerError("Provide either 'hwnd' or a non-empty 'title' substring.")
        exact = [w for w in windows if w.title.lower() == needle]
        if exact:
            return exact[0]
        matches = [w for w in windows if needle in w.title.lower()]
        if not matches:
            sample = ", ".join(w.title for w in windows[:6]) or "(none)"
            raise ComputerError(f"No visible window matching title {title!r}. Visible: {sample}")
        return matches[0]

    def screen_info(self, _args: dict[str, Any]) -> dict[str, Any]:
        vs = self.backend.virtual_screen()
        mons = self.backend.monitors()
        cx, cy = self.backend.cursor_pos()
        fg = next((w.to_dict() for w in self.backend.list_windows() if w.foreground), None)
        return _json_result({
            "platform": self.backend.platform_name,
            "virtual_screen": vs.to_dict(),
            "monitors": [m.to_dict() for m in mons],
            "cursor": {"x": cx, "y": cy},
            "foreground_window": fg,
        })

    def screenshot(self, args: dict[str, Any]) -> dict[str, Any]:
        all_screens = _as_bool(args.get("all_screens", False), "all_screens")
        grid = _as_bool(args.get("grid", False), "grid")
        annotate_ui = _as_bool(args.get("annotate_ui", False), "annotate_ui")
        fmt = str(args.get("format", "png")).strip().lower()
        if fmt not in ("png", "jpeg", "jpg"):
            raise ComputerError("format must be 'png' or 'jpeg'.")
        if fmt == "jpg":
            fmt = "jpeg"
        quality = _as_int(args.get("quality", 85), "quality", lo=10, hi=95)
        max_width = _as_int(args.get("max_width", 1280), "max_width", lo=0, hi=8192)
        grid_step = _as_int(args.get("grid_step", 200), "grid_step", lo=40, hi=1000)

        vs = self.backend.virtual_screen()
        region = args.get("region")
        win_title = str(args.get("window") or "").strip()
        hwnd_raw = args.get("hwnd")
        target_hwnd = 0

        if region is not None:
            if not isinstance(region, dict):
                raise ComputerError("region must be an object with x, y, width, height.")
            rx = _as_int(region.get("x"), "region.x")
            ry = _as_int(region.get("y"), "region.y")
            rw = _as_int(region.get("width"), "region.width", lo=1, hi=16384)
            rh = _as_int(region.get("height"), "region.height", lo=1, hi=16384)
            left = max(vs.left, rx)
            top = max(vs.top, ry)
            right = min(vs.right, rx + rw)
            bottom = min(vs.bottom, ry + rh)
            if right <= left or bottom <= top:
                raise ComputerError("region does not overlap the virtual screen.")
        elif hwnd_raw is not None or win_title:
            hwnd = _as_int(hwnd_raw, "hwnd") if hwnd_raw is not None else None
            win = self._find_window(hwnd=hwnd, title=win_title)
            target_hwnd = win.hwnd
            if win.minimized or win.width <= 0 or win.height <= 0:
                raise ComputerError(f"Window {win.title!r} is minimized or has zero size; restore it first.")
            left = max(vs.left, win.left)
            top = max(vs.top, win.top)
            right = min(vs.right, win.left + win.width)
            bottom = min(vs.bottom, win.top + win.height)
            if right <= left or bottom <= top:
                raise ComputerError(f"Window {win.title!r} is outside the visible virtual screen.")
        elif all_screens:
            left, top, right, bottom = vs.left, vs.top, vs.right, vs.bottom
        else:
            mons = self.backend.monitors()
            mon_idx = _as_int(args.get("monitor", 0), "monitor", lo=0, hi=max(0, len(mons) - 1))
            mon = mons[mon_idx]
            left, top, right, bottom = mon.left, mon.top, mon.left + mon.width, mon.top + mon.height

        img = self.backend.capture((left, top, right, bottom))
        orig_w, orig_h = img.size
        if max_width > 0 and orig_w > max_width:
            new_h = max(1, round(orig_h * (max_width / orig_w)))
            img = img.resize((max_width, new_h), Image.Resampling.BILINEAR)
        if grid:
            img = _draw_coordinate_grid(img, left, top, orig_w, orig_h, grid_step)

        ui_elements: list[dict[str, Any]] = []
        if annotate_ui:
            tree = self.backend.ui_tree(hwnd=target_hwnd, max_depth=5, max_elements=60, interactive_only=True)
            ui_elements = list(tree.get("elements") or [])
            img = _draw_ui_annotations(img, ui_elements, left, top, orig_w, orig_h)

        buf = io.BytesIO()
        if fmt == "jpeg":
            img.convert("RGB").save(buf, format="JPEG", quality=quality)
            mime = "image/jpeg"
        else:
            # compress_level=1 is ~7x faster than optimize=True (~25ms vs ~180ms) on desktop screenshots.
            img.save(buf, format="PNG", compress_level=1)
            mime = "image/png"
        raw_bytes = buf.getvalue()

        saved_to = ""
        save_path = args.get("save_path")
        if save_path is not None and str(save_path).strip():
            target = Path(str(save_path)).expanduser()
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw_bytes)
                saved_to = str(target.resolve())
            except OSError as exc:
                raise ComputerError(f"Could not write screenshot to {target}: {exc}") from None

        iw, ih = img.size
        meta = {
            "origin_x": left,
            "origin_y": top,
            "screen_width": orig_w,
            "screen_height": orig_h,
            "image_width": iw,
            "image_height": ih,
            "scale_x": round(orig_w / max(1, iw), 4),
            "scale_y": round(orig_h / max(1, ih), 4),
            "grid": grid,
            "annotate_ui": annotate_ui,
            "format": fmt,
            "bytes": len(raw_bytes),
            **({"saved_path": saved_to} if saved_to else {}),
            **({"ui_elements": ui_elements} if annotate_ui else {}),
        }
        return {
            "content": [
                {"type": "image", "data": base64.b64encode(raw_bytes).decode("ascii"), "mimeType": mime},
                {"type": "text", "text": json.dumps(meta, ensure_ascii=False, indent=2)},
            ]
        }

    def mouse_move(self, args: dict[str, Any]) -> dict[str, Any]:
        x, y = self._validate_point(_as_int(args.get("x"), "x"), _as_int(args.get("y"), "y"))
        ax, ay = self.backend.mouse_move(x, y)
        return _json_result({"ok": True, "x": ax, "y": ay})

    def mouse_click(self, args: dict[str, Any]) -> dict[str, Any]:
        button = str(args.get("button", "left")).strip().lower()
        if button not in ("left", "right", "middle"):
            raise ComputerError("button must be 'left', 'right', or 'middle'.")
        action = str(args.get("action", "click")).strip().lower()
        if action not in ("click", "down", "up"):
            raise ComputerError("action must be 'click', 'down', or 'up'.")
        clicks = _as_int(args.get("clicks", 1), "clicks", lo=1, hi=5)

        has_x = args.get("x") is not None
        has_y = args.get("y") is not None
        if has_x != has_y:
            raise ComputerError("Provide both x and y, or omit both to act at the current cursor position.")
        if has_x and has_y:
            x, y = self._validate_point(_as_int(args["x"], "x"), _as_int(args["y"], "y"))
            cx, cy = self.backend.mouse_move(x, y)
        else:
            cx, cy = self.backend.cursor_pos()

        if action == "down":
            self.backend.mouse_button(button, True)
        elif action == "up":
            self.backend.mouse_button(button, False)
        else:
            for i in range(clicks):
                self.backend.mouse_button(button, True)
                self.backend.mouse_button(button, False)
                if i + 1 < clicks:
                    self.backend.sleep(0.04)
        return _json_result({"ok": True, "button": button, "action": action, "clicks": clicks, "x": cx, "y": cy})

    def mouse_drag(self, args: dict[str, Any]) -> dict[str, Any]:
        sx, sy = self._validate_point(_as_int(args.get("start_x"), "start_x"), _as_int(args.get("start_y"), "start_y"))
        ex, ey = self._validate_point(_as_int(args.get("end_x"), "end_x"), _as_int(args.get("end_y"), "end_y"))
        button = str(args.get("button", "left")).strip().lower()
        if button not in ("left", "right", "middle"):
            raise ComputerError("button must be 'left', 'right', or 'middle'.")
        duration = _as_float(args.get("duration", 0.12), "duration", lo=0.0, hi=MAX_DRAG_DURATION)
        steps = _as_int(args.get("steps", 8), "steps", lo=1, hi=MAX_DRAG_STEPS)

        self.backend.mouse_move(sx, sy)
        self.backend.mouse_button(button, True)
        try:
            pause = duration / steps if duration > 0 else 0.0
            for step in range(1, steps + 1):
                t = step / steps
                ix = round(sx + (ex - sx) * t)
                iy = round(sy + (ey - sy) * t)
                self.backend.mouse_move(ix, iy)
                if pause > 0:
                    self.backend.sleep(pause)
        finally:
            self.backend.mouse_button(button, False)
        cx, cy = self.backend.cursor_pos()
        return _json_result({
            "ok": True, "button": button, "start": {"x": sx, "y": sy}, "end": {"x": cx, "y": cy},
        })

    def mouse_scroll(self, args: dict[str, Any]) -> dict[str, Any]:
        dy = _as_int(args.get("delta_y", 0), "delta_y", lo=-MAX_SCROLL_NOTCHES, hi=MAX_SCROLL_NOTCHES)
        dx = _as_int(args.get("delta_x", 0), "delta_x", lo=-MAX_SCROLL_NOTCHES, hi=MAX_SCROLL_NOTCHES)
        if dy == 0 and dx == 0:
            raise ComputerError("Provide a non-zero delta_y (positive=up, negative=down) or delta_x.")
        has_x = args.get("x") is not None
        has_y = args.get("y") is not None
        if has_x != has_y:
            raise ComputerError("Provide both x and y, or omit both to scroll at the current cursor position.")
        if has_x and has_y:
            x, y = self._validate_point(_as_int(args["x"], "x"), _as_int(args["y"], "y"))
            cx, cy = self.backend.mouse_move(x, y)
        else:
            cx, cy = self.backend.cursor_pos()
        self.backend.mouse_scroll(dy, dx)
        return _json_result({"ok": True, "delta_y": dy, "delta_x": dx, "x": cx, "y": cy})

    def key_type(self, args: dict[str, Any]) -> dict[str, Any]:
        text = args.get("text")
        if not isinstance(text, str) or not text:
            raise ComputerError("text must be a non-empty string.")
        if len(text) > MAX_TYPE_CHARS:
            raise ComputerError(f"text exceeds the {MAX_TYPE_CHARS} character limit.")
        enter = _as_bool(args.get("enter", False), "enter")
        interval = _as_float(args.get("interval", 0.0), "interval", lo=0.0, hi=0.5)
        self.backend.key_type(text, interval=interval)
        if enter:
            self.backend.key_combo(["enter"])
        return _json_result({"ok": True, "typed_chars": len(text), "enter": enter})

    def key_press(self, args: dict[str, Any]) -> dict[str, Any]:
        keys = parse_hotkey(str(args.get("keys") or ""))
        repeat = _as_int(args.get("repeat", 1), "repeat", lo=1, hi=MAX_REPEAT)
        for i in range(repeat):
            self.backend.key_combo(keys)
            if i + 1 < repeat:
                self.backend.sleep(0.03)
        return _json_result({"ok": True, "keys": "+".join(keys), "repeat": repeat})

    def list_windows(self, args: dict[str, Any]) -> dict[str, Any]:
        needle = str(args.get("filter") or "").strip().lower()
        include_min = _as_bool(args.get("include_minimized", True), "include_minimized")
        limit = _as_int(args.get("limit", 50), "limit", lo=1, hi=200)
        rows = self.backend.list_windows()
        if not include_min:
            rows = [w for w in rows if not w.minimized]
        if needle:
            rows = [w for w in rows if needle in w.title.lower()]
        return _json_result({"count": len(rows), "windows": [w.to_dict() for w in rows[:limit]]})

    def focus_window(self, args: dict[str, Any]) -> dict[str, Any]:
        hwnd_raw = args.get("hwnd")
        hwnd = _as_int(hwnd_raw, "hwnd") if hwnd_raw is not None else None
        title = str(args.get("title") or "")
        action = str(args.get("action", "focus")).strip().lower()
        if action not in ("focus", "minimize", "maximize", "restore", "move", "close"):
            raise ComputerError("action must be one of: focus, minimize, maximize, restore, move, close.")
        win = self._find_window(hwnd=hwnd, title=title)
        x = _as_int(args["x"], "x") if args.get("x") is not None else None
        y = _as_int(args["y"], "y") if args.get("y") is not None else None
        width = _as_int(args["width"], "width", lo=50, hi=16384) if args.get("width") is not None else None
        height = _as_int(args["height"], "height", lo=50, hi=16384) if args.get("height") is not None else None
        if action == "move" and all(v is None for v in (x, y, width, height)):
            raise ComputerError("action='move' requires at least one of x, y, width, height.")
        self.backend.window_action(win.hwnd, action, x=x, y=y, width=width, height=height)
        return _json_result({"ok": True, "action": action, "hwnd": win.hwnd, "title": win.title})

    def clipboard_get(self, args: dict[str, Any]) -> dict[str, Any]:
        max_chars = _as_int(args.get("max_chars", 50_000), "max_chars", lo=1, hi=MAX_CLIPBOARD_CHARS)
        text = self.backend.clipboard_get()
        truncated = len(text) > max_chars
        return _json_result({"text": text[:max_chars], "length": len(text), "truncated": truncated})

    def clipboard_set(self, args: dict[str, Any]) -> dict[str, Any]:
        text = args.get("text")
        if not isinstance(text, str):
            raise ComputerError("text must be a string.")
        if len(text) > MAX_CLIPBOARD_CHARS:
            raise ComputerError(f"text exceeds the {MAX_CLIPBOARD_CHARS} character limit.")
        self.backend.clipboard_set(text)
        return _json_result({"ok": True, "length": len(text)})

    def wait(self, args: dict[str, Any]) -> dict[str, Any]:
        seconds = _as_float(args.get("seconds", 1.0), "seconds", lo=0.05, hi=MAX_WAIT_SECONDS)
        self.backend.sleep(seconds)
        return _json_result({"ok": True, "slept_seconds": seconds})

    def _resolve_target_hwnd(self, args: dict[str, Any]) -> int:
        hwnd_raw = args.get("hwnd")
        win_title = str(args.get("window") or "").strip()
        if hwnd_raw is not None:
            return _as_int(hwnd_raw, "hwnd")
        if win_title:
            return self._find_window(title=win_title).hwnd
        return 0

    def ui_tree(self, args: dict[str, Any]) -> dict[str, Any]:
        hwnd = self._resolve_target_hwnd(args)
        max_depth = _as_int(args.get("max_depth", 6), "max_depth", lo=1, hi=12)
        max_elements = _as_int(args.get("max_elements", 100), "max_elements", lo=1, hi=300)
        interactive_only = _as_bool(args.get("interactive_only", True), "interactive_only")
        tree = self.backend.ui_tree(
            hwnd=hwnd, max_depth=max_depth, max_elements=max_elements, interactive_only=interactive_only,
        )
        return _json_result({
            "window_title": tree.get("window_title", ""),
            "hwnd": tree.get("hwnd", hwnd),
            "count": len(tree.get("elements") or []),
            "elements": tree.get("elements") or [],
        })

    def ui_find(self, args: dict[str, Any]) -> dict[str, Any]:
        hwnd = self._resolve_target_hwnd(args)
        name = str(args.get("name") or "").strip().lower()
        aid = str(args.get("automation_id") or "").strip().lower()
        ctype = str(args.get("control_type") or "").strip().lower()
        if not (name or aid or ctype):
            raise ComputerError("Provide at least one of: name, automation_id, control_type.")
        max_depth = _as_int(args.get("max_depth", 8), "max_depth", lo=1, hi=12)
        tree = self.backend.ui_tree(hwnd=hwnd, max_depth=max_depth, max_elements=250, interactive_only=False)
        found = []
        for el in tree.get("elements") or []:
            if aid and str(el.get("automation_id") or "").lower() != aid:
                continue
            if ctype and str(el.get("control_type") or "").lower() != ctype:
                continue
            if name and name not in str(el.get("name") or "").lower():
                continue
            found.append(el)
        return _json_result({"window_title": tree.get("window_title", ""), "count": len(found), "matches": found})

    def ui_click(self, args: dict[str, Any]) -> dict[str, Any]:
        hwnd = self._resolve_target_hwnd(args)
        name = str(args.get("name") or "").strip()
        aid = str(args.get("automation_id") or "").strip()
        ctype = str(args.get("control_type") or "").strip()
        occurrence = _as_int(args.get("occurrence", 0), "occurrence", lo=0, hi=50)
        button = str(args.get("button", "left")).strip().lower()
        if button not in ("left", "right", "middle"):
            raise ComputerError("button must be 'left', 'right', or 'middle'.")
        clicks = _as_int(args.get("clicks", 1), "clicks", lo=1, hi=3)
        physical = _as_bool(args.get("physical_click", False), "physical_click")
        if not (name or aid or ctype):
            raise ComputerError("Provide at least one of: name, automation_id, control_type.")

        mode = "locate" if (physical or button != "left" or clicks != 1) else "invoke"
        res = self.backend.ui_action(
            hwnd=hwnd, name=name, automation_id=aid, control_type=ctype, occurrence=occurrence, mode=mode,
        )
        if not res.get("ok"):
            raise ComputerError(str(res.get("error") or "Matching UI control not found."))
        if mode == "locate" or res.get("method") == "coords_fallback":
            cx, cy = self._validate_point(int(res["center_x"]), int(res["center_y"]))
            self.backend.mouse_move(cx, cy)
            for i in range(clicks):
                self.backend.mouse_button(button, True)
                self.backend.mouse_button(button, False)
                if i + 1 < clicks:
                    self.backend.sleep(0.04)
            res["method"] = f"mouse_{button}_click"
        return _json_result(res)

    def ui_set_value(self, args: dict[str, Any]) -> dict[str, Any]:
        hwnd = self._resolve_target_hwnd(args)
        name = str(args.get("name") or "").strip()
        aid = str(args.get("automation_id") or "").strip()
        ctype = str(args.get("control_type") or "").strip()
        value = args.get("value")
        if not isinstance(value, str):
            raise ComputerError("value must be a string.")
        if len(value) > MAX_TYPE_CHARS:
            raise ComputerError(f"value exceeds the {MAX_TYPE_CHARS} character limit.")
        if not (name or aid or ctype):
            raise ComputerError("Provide at least one of: name, automation_id, control_type.")
        occurrence = _as_int(args.get("occurrence", 0), "occurrence", lo=0, hi=50)
        enter = _as_bool(args.get("enter", False), "enter")

        res = self.backend.ui_action(
            hwnd=hwnd, name=name, automation_id=aid, control_type=ctype,
            occurrence=occurrence, mode="set_value", value=value,
        )
        if not res.get("ok"):
            raise ComputerError(str(res.get("error") or "Matching input control not found."))
        if res.get("method") == "focus_fallback":
            if int(res.get("width", 0)) > 0 and int(res.get("height", 0)) > 0:
                cx, cy = self._validate_point(int(res["center_x"]), int(res["center_y"]))
                self.backend.mouse_move(cx, cy)
                self.backend.mouse_button("left", True)
                self.backend.mouse_button("left", False)
            self.backend.key_combo(["ctrl", "a"])
            if value:
                self.backend.key_type(value)
            else:
                self.backend.key_combo(["backspace"])
            res["method"] = "focus_and_type"
        if enter:
            self.backend.key_combo(["enter"])
        return _json_result({**res, "enter": enter})

    def _capture_bbox(self, args: dict[str, Any]) -> tuple[int, int, int, int]:
        vs = self.backend.virtual_screen()
        region = args.get("region")
        win_title = str(args.get("window") or "").strip()
        hwnd_raw = args.get("hwnd")
        if region is not None:
            if not isinstance(region, dict):
                raise ComputerError("region must be an object with x, y, width, height.")
            rx = _as_int(region.get("x"), "region.x")
            ry = _as_int(region.get("y"), "region.y")
            rw = _as_int(region.get("width"), "region.width", lo=1, hi=16384)
            rh = _as_int(region.get("height"), "region.height", lo=1, hi=16384)
            left, top = max(vs.left, rx), max(vs.top, ry)
            right, bottom = min(vs.right, rx + rw), min(vs.bottom, ry + rh)
            if right <= left or bottom <= top:
                raise ComputerError("region does not overlap the virtual screen.")
            return left, top, right, bottom
        if hwnd_raw is not None or win_title:
            hwnd = _as_int(hwnd_raw, "hwnd") if hwnd_raw is not None else None
            win = self._find_window(hwnd=hwnd, title=win_title)
            if win.minimized or win.width <= 0 or win.height <= 0:
                raise ComputerError(f"Window {win.title!r} is minimized or has zero size; restore it first.")
            left, top = max(vs.left, win.left), max(vs.top, win.top)
            right, bottom = min(vs.right, win.left + win.width), min(vs.bottom, win.top + win.height)
            if right <= left or bottom <= top:
                raise ComputerError(f"Window {win.title!r} is outside the visible virtual screen.")
            return left, top, right, bottom
        mons = self.backend.monitors()
        mon_idx = _as_int(args.get("monitor", 0), "monitor", lo=0, hi=max(0, len(mons) - 1))
        mon = mons[mon_idx]
        return mon.left, mon.top, mon.left + mon.width, mon.top + mon.height

    def ocr_screen(self, args: dict[str, Any]) -> dict[str, Any]:
        left, top, right, bottom = self._capture_bbox(args)
        language = str(args.get("language") or "").strip()
        img = self.backend.capture((left, top, right, bottom))
        raw = self.backend.ocr_image(img, language=language)
        lines_out = []
        for ln in raw.get("lines") or []:
            words_out = []
            for w in ln.get("words") or []:
                wl = left + int(w.get("left", 0))
                wt = top + int(w.get("top", 0))
                ww = int(w.get("width", 0))
                wh = int(w.get("height", 0))
                words_out.append({
                    "text": str(w.get("text") or ""),
                    "left": wl, "top": wt, "width": ww, "height": wh,
                    "center_x": wl + ww // 2, "center_y": wt + wh // 2,
                })
            if words_out:
                l_left = min(w["left"] for w in words_out)
                l_top = min(w["top"] for w in words_out)
                l_right = max(w["left"] + w["width"] for w in words_out)
                l_bottom = max(w["top"] + w["height"] for w in words_out)
                lines_out.append({
                    "text": str(ln.get("text") or ""),
                    "left": l_left, "top": l_top,
                    "width": l_right - l_left, "height": l_bottom - l_top,
                    "center_x": (l_left + l_right) // 2, "center_y": (l_top + l_bottom) // 2,
                    "words": words_out,
                })
        return _json_result({
            "language": raw.get("language", ""),
            "origin_x": left, "origin_y": top,
            "text": str(raw.get("text") or ""),
            "line_count": len(lines_out),
            "lines": lines_out,
        })

    def click_text(self, args: dict[str, Any]) -> dict[str, Any]:
        needle = str(args.get("text") or "").strip()
        if not needle:
            raise ComputerError("text must be a non-empty string to search on screen.")
        occurrence = _as_int(args.get("occurrence", 0), "occurrence", lo=0, hi=50)
        button = str(args.get("button", "left")).strip().lower()
        if button not in ("left", "right", "middle"):
            raise ComputerError("button must be 'left', 'right', or 'middle'.")
        clicks = _as_int(args.get("clicks", 1), "clicks", lo=1, hi=3)

        ocr_data = json.loads(self.ocr_screen(args)["content"][0]["text"])
        low = needle.lower()
        compact_low = "".join(low.split())
        hits: list[dict[str, Any]] = []
        for ln in ocr_data.get("lines") or []:
            # Prefer exact word match, then line match (handles Chinese spacing differences in WinRT OCR).
            for w in ln.get("words") or []:
                if low in w["text"].lower():
                    hits.append({"matched": w["text"], "center_x": w["center_x"], "center_y": w["center_y"]})
            line_text = ln.get("text", "")
            if low in line_text.lower() or compact_low in "".join(line_text.lower().split()):
                if not any(h["center_y"] == ln["center_y"] and low in h["matched"].lower() for h in hits):
                    hits.append({"matched": line_text, "center_x": ln["center_x"], "center_y": ln["center_y"]})
        if not hits:
            raise ComputerError(f"Text {needle!r} was not found via OCR on screen.")
        picked = hits[max(0, min(occurrence, len(hits) - 1))]
        cx, cy = self._validate_point(int(picked["center_x"]), int(picked["center_y"]))
        self.backend.mouse_move(cx, cy)
        for i in range(clicks):
            self.backend.mouse_button(button, True)
            self.backend.mouse_button(button, False)
            if i + 1 < clicks:
                self.backend.sleep(0.04)
        return _json_result({
            "ok": True, "query": needle, "matched": picked["matched"],
            "x": cx, "y": cy, "button": button, "clicks": clicks, "total_matches": len(hits),
        })

    def launch_app(self, args: dict[str, Any]) -> dict[str, Any]:
        target = str(args.get("target") or "").strip()
        if not target:
            raise ComputerError("target must be an app name, path, URI, or URL.")
        raw_args = args.get("args") or []
        if not isinstance(raw_args, list) or not all(isinstance(a, str) for a in raw_args):
            raise ComputerError("args must be a list of strings.")
        cwd = str(args.get("cwd") or "").strip() or None
        res = self.backend.launch_app(target, args=raw_args, cwd=cwd)
        wait_title = str(args.get("wait_window") or "").strip()
        if wait_title:
            timeout = _as_float(args.get("timeout", 10.0), "timeout", lo=0.5, hi=MAX_WAIT_SECONDS)
            win = self._poll_window(wait_title, state="present", timeout=timeout)
            res["window"] = win
        return _json_result(res)

    def _poll_window(self, title: str, *, state: str, timeout: float) -> dict[str, Any] | None:
        needle = title.strip().lower()
        if not needle:
            raise ComputerError("title must be a non-empty window title substring.")
        deadline = time.monotonic() + timeout
        while True:
            match = next((w for w in self.backend.list_windows() if needle in w.title.lower()), None)
            if state == "present" and match is not None:
                return match.to_dict()
            if state == "gone" and match is None:
                return None
            if time.monotonic() >= deadline:
                raise ComputerError(f"Timed out after {timeout:g}s waiting for window {title!r} to be {state}.")
            self.backend.sleep(0.25)

    def wait_for_window(self, args: dict[str, Any]) -> dict[str, Any]:
        title = str(args.get("title") or "").strip()
        state = str(args.get("state", "present")).strip().lower()
        if state not in ("present", "gone"):
            raise ComputerError("state must be 'present' or 'gone'.")
        timeout = _as_float(args.get("timeout", 10.0), "timeout", lo=0.25, hi=MAX_WAIT_SECONDS)
        win = self._poll_window(title, state=state, timeout=timeout)
        return _json_result({"ok": True, "state": state, "window": win})

    def list_processes(self, args: dict[str, Any]) -> dict[str, Any]:
        flt = str(args.get("filter") or "").strip()
        limit = _as_int(args.get("limit", 50), "limit", lo=1, hi=200)
        rows = self.backend.list_processes(filter_text=flt, limit=limit)
        return _json_result({"count": len(rows), "processes": rows})

    def kill_process(self, args: dict[str, Any]) -> dict[str, Any]:
        pid_raw = args.get("pid")
        pid = _as_int(pid_raw, "pid", lo=1) if pid_raw is not None else None
        name = str(args.get("name") or "").strip()
        if pid is None and not name:
            raise ComputerError("Provide either 'pid' or 'name'.")
        force = _as_bool(args.get("force", False), "force")
        return _json_result(self.backend.kill_process(pid=pid, name=name, force=force))

    def system_info(self, _args: dict[str, Any]) -> dict[str, Any]:
        return _json_result(self.backend.system_info())

    def notify(self, args: dict[str, Any]) -> dict[str, Any]:
        title = str(args.get("title") or "FreeHand Plus").strip()
        message = str(args.get("message") or "").strip()
        if not message:
            raise ComputerError("message must be a non-empty string.")
        return _json_result(self.backend.notify(title, message))

    @staticmethod
    def _frame_diff_ratio(img_a: Image.Image, img_b: Image.Image) -> float:
        """Fast mean normalized pixel difference on 160x90 grayscale thumbnails (<2ms)."""
        ta = img_a.convert("L").resize((160, 90), Image.Resampling.BILINEAR)
        tb = img_b.convert("L").resize((160, 90), Image.Resampling.BILINEAR)
        diff = ImageChops.difference(ta, tb)
        # Fraction of pixels whose luminance changed by at least 12/255.
        hist = diff.histogram()
        total = max(1, sum(hist))
        changed = sum(hist[12:])
        return changed / total

    def wait_for_change(self, args: dict[str, Any]) -> dict[str, Any]:
        timeout = _as_float(args.get("timeout", 5.0), "timeout", lo=0.1, hi=MAX_WAIT_SECONDS)
        interval = _as_float(args.get("interval", 0.08), "interval", lo=0.03, hi=1.0)
        threshold = _as_float(args.get("threshold", 0.01), "threshold", lo=0.0005, hi=1.0)
        screenshot_after = _as_bool(args.get("screenshot_after", False), "screenshot_after")
        bbox = self._capture_bbox(args)

        t0 = time.monotonic()
        baseline = self.backend.capture(bbox)
        deadline = t0 + timeout
        changed = False
        ratio = 0.0
        polls = 0
        while True:
            self.backend.sleep(interval)
            polls += 1
            current = self.backend.capture(bbox)
            ratio = self._frame_diff_ratio(baseline, current)
            if ratio >= threshold:
                changed = True
                break
            if time.monotonic() >= deadline:
                break

        elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
        meta = {
            "ok": True,
            "changed": changed,
            "diff_ratio": round(ratio, 4),
            "polls": polls,
            "elapsed_ms": elapsed_ms,
        }
        if screenshot_after:
            shot_args = {"format": "jpeg", "max_width": 1024, **(args.get("screenshot_args") or {})}
            for k in ("monitor", "window", "hwnd", "region"):
                if k in args and k not in shot_args:
                    shot_args[k] = args[k]
            shot = self.screenshot(shot_args)
            shot_meta = json.loads(shot["content"][-1]["text"])
            shot["content"][-1]["text"] = json.dumps({**meta, "screenshot": shot_meta}, ensure_ascii=False, indent=2)
            return shot
        return _json_result(meta)

    def screen_snapshot(self, args: dict[str, Any]) -> dict[str, Any]:
        """Single-call fast observe: fast JPEG screenshot + window/cursor state + UI Automation controls."""
        t0 = time.monotonic()
        include_ui = _as_bool(args.get("include_ui", True), "include_ui")
        annotate_ui = _as_bool(args.get("annotate_ui", include_ui), "annotate_ui")
        shot_args: dict[str, Any] = {
            "format": str(args.get("format") or "jpeg"),
            "quality": args.get("quality", 78),
            "max_width": args.get("max_width", 1024),
            "grid": args.get("grid", False),
            "annotate_ui": annotate_ui,
        }
        for k in ("monitor", "all_screens", "window", "hwnd", "region"):
            if k in args:
                shot_args[k] = args[k]
        shot = self.screenshot(shot_args)
        shot_meta = json.loads(shot["content"][-1]["text"])

        cx, cy = self.backend.cursor_pos()
        fg = next((w.to_dict() for w in self.backend.list_windows() if w.foreground), None)
        ui_elements = shot_meta.pop("ui_elements", None)
        if include_ui and ui_elements is None:
            target_hwnd = self._resolve_target_hwnd(args)
            tree = self.backend.ui_tree(hwnd=target_hwnd, max_depth=5, max_elements=60, interactive_only=True)
            ui_elements = list(tree.get("elements") or [])

        combined = {
            "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
            "cursor": {"x": cx, "y": cy},
            "foreground_window": fg,
            "screenshot": shot_meta,
            **({"ui_elements": ui_elements} if include_ui else {}),
        }
        shot["content"][-1]["text"] = json.dumps(combined, ensure_ascii=False, indent=2)
        return shot

    def action_batch(self, args: dict[str, Any]) -> dict[str, Any]:
        """Execute a sequence of desktop actions in one MCP call to eliminate per-step LLM round-trips."""
        actions = args.get("actions")
        if not isinstance(actions, list) or not actions:
            raise ComputerError("actions must be a non-empty list of {tool, args} steps.")
        if len(actions) > MAX_BATCH_ACTIONS:
            raise ComputerError(f"At most {MAX_BATCH_ACTIONS} actions are allowed per batch.")
        delay_ms = _as_int(args.get("delay_ms", 40), "delay_ms", lo=0, hi=5000)
        stop_on_error = _as_bool(args.get("stop_on_error", True), "stop_on_error")
        screenshot_after = _as_bool(args.get("screenshot_after", False), "screenshot_after")

        t0 = time.monotonic()
        results: list[dict[str, Any]] = []
        failed = False
        for idx, step in enumerate(actions):
            if not isinstance(step, dict) or not isinstance(step.get("tool"), str):
                raise ComputerError(f"Action #{idx} must be an object with a 'tool' name.")
            tool_name = step["tool"].strip()
            if tool_name == "action_batch":
                raise ComputerError("Nested action_batch is not allowed.")
            step_args = step.get("args") if isinstance(step.get("args"), dict) else {}
            st0 = time.monotonic()
            try:
                out = self.call_tool(tool_name, step_args)
                summary_text = next((p["text"] for p in out.get("content") or [] if p.get("type") == "text"), "{}")
                try:
                    parsed = json.loads(summary_text)
                except ValueError:
                    parsed = summary_text
                results.append({
                    "step": idx, "tool": tool_name, "ok": True,
                    "ms": round((time.monotonic() - st0) * 1000, 1),
                    "result": parsed,
                })
            except (ComputerError, KeyError) as exc:
                failed = True
                results.append({
                    "step": idx, "tool": tool_name, "ok": False,
                    "ms": round((time.monotonic() - st0) * 1000, 1),
                    "error": str(exc),
                })
                if stop_on_error:
                    break
            if delay_ms > 0 and idx + 1 < len(actions):
                self.backend.sleep(delay_ms / 1000.0)

        payload: dict[str, Any] = {
            "ok": not failed,
            "completed": len(results),
            "total": len(actions),
            "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
            "steps": results,
        }
        if screenshot_after:
            shot_args = {"format": "jpeg", "quality": 78, "max_width": 1024, **(args.get("screenshot_args") or {})}
            shot = self.screenshot(shot_args)
            payload["screenshot"] = json.loads(shot["content"][-1]["text"])
            shot["content"][-1]["text"] = json.dumps(payload, ensure_ascii=False, indent=2)
            return shot
        return _json_result(payload)

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = arguments if isinstance(arguments, dict) else {}
        handlers = {
            "screen_info": self.screen_info,
            "screenshot": self.screenshot,
            "screen_snapshot": self.screen_snapshot,
            "action_batch": self.action_batch,
            "wait_for_change": self.wait_for_change,
            "mouse_move": self.mouse_move,
            "mouse_click": self.mouse_click,
            "mouse_drag": self.mouse_drag,
            "mouse_scroll": self.mouse_scroll,
            "key_type": self.key_type,
            "key_press": self.key_press,
            "list_windows": self.list_windows,
            "focus_window": self.focus_window,
            "clipboard_get": self.clipboard_get,
            "clipboard_set": self.clipboard_set,
            "wait": self.wait,
            "ui_tree": self.ui_tree,
            "ui_find": self.ui_find,
            "ui_click": self.ui_click,
            "ui_set_value": self.ui_set_value,
            "ocr_screen": self.ocr_screen,
            "click_text": self.click_text,
            "launch_app": self.launch_app,
            "wait_for_window": self.wait_for_window,
            "list_processes": self.list_processes,
            "kill_process": self.kill_process,
            "system_info": self.system_info,
            "notify": self.notify,
        }
        fn = handlers.get(name)
        if fn is None:
            raise KeyError(name)
        return fn(args)


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "screen_info",
        "description": "Return virtual desktop bounds, monitors, current cursor position, and active window.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "screenshot",
        "description": (
            "Capture a screenshot of a monitor, all monitors, a region, or a specific window. "
            "Returns an image plus exact screen-coordinate mapping metadata. Set grid=true to overlay "
            "screen-coordinate labels for precise clicking."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "monitor": {"type": "integer", "description": "Monitor index (0 = primary)."},
                "all_screens": {"type": "boolean", "description": "Capture the full multi-monitor virtual desktop."},
                "window": {"type": "string", "description": "Capture a window matching this title substring."},
                "hwnd": {"type": "integer", "description": "Capture a window by exact HWND."},
                "region": {
                    "type": "object",
                    "description": "Screen region to capture.",
                    "properties": {
                        "x": {"type": "integer"},
                        "y": {"type": "integer"},
                        "width": {"type": "integer"},
                        "height": {"type": "integer"},
                    },
                    "required": ["x", "y", "width", "height"],
                },
                "max_width": {
                    "type": "integer",
                    "description": "Downscale output width (default 1280, 0 = native resolution).",
                },
                "grid": {"type": "boolean", "description": "Overlay screen-coordinate grid lines and labels."},
                "grid_step": {"type": "integer", "description": "Grid spacing in screen pixels (default 200)."},
                "annotate_ui": {
                    "type": "boolean",
                    "description": (
                        "Overlay numbered UI Automation bounding boxes (#1, #2, ...) and return element index."
                    ),
                },
                "format": {"type": "string", "enum": ["png", "jpeg"], "description": "Output image format."},
                "quality": {"type": "integer", "description": "JPEG quality 10-95 (default 85)."},
                "save_path": {"type": "string", "description": "Optional path to also save the image file."},
            },
        },
    },
    {
        "name": "mouse_move",
        "description": "Move the mouse cursor to absolute screen coordinates (x, y).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "Absolute screen X pixel."},
                "y": {"type": "integer", "description": "Absolute screen Y pixel."},
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "mouse_click",
        "description": "Click, double-click, press, or release a mouse button at optional (x, y) screen coordinates.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "Optional screen X coordinate to move to before clicking."},
                "y": {"type": "integer", "description": "Optional screen Y coordinate to move to before clicking."},
                "button": {"type": "string", "enum": ["left", "right", "middle"], "description": "Mouse button."},
                "clicks": {"type": "integer", "description": "Number of clicks (1-5, e.g. 2 for double-click)."},
                "action": {"type": "string", "enum": ["click", "down", "up"], "description": "Button action."},
            },
        },
    },
    {
        "name": "mouse_drag",
        "description": "Drag the mouse smoothly from (start_x, start_y) to (end_x, end_y).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "start_x": {"type": "integer"},
                "start_y": {"type": "integer"},
                "end_x": {"type": "integer"},
                "end_y": {"type": "integer"},
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "duration": {"type": "number", "description": "Drag duration in seconds (default 0.25, max 5)."},
                "steps": {"type": "integer", "description": "Interpolation steps (default 12, max 60)."},
            },
            "required": ["start_x", "start_y", "end_x", "end_y"],
        },
    },
    {
        "name": "mouse_scroll",
        "description": "Scroll the mouse wheel vertically (delta_y: positive=up, negative=down) or horizontally.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "delta_y": {"type": "integer", "description": "Vertical scroll notches (+ up, - down)."},
                "delta_x": {"type": "integer", "description": "Horizontal scroll notches (+ right, - left)."},
                "x": {"type": "integer", "description": "Optional screen X coordinate to hover before scrolling."},
                "y": {"type": "integer", "description": "Optional screen Y coordinate to hover before scrolling."},
            },
        },
    },
    {
        "name": "key_type",
        "description": "Type Unicode text (supports English, Chinese/CJK, symbols, newlines) into the active window.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to type."},
                "enter": {"type": "boolean", "description": "Press Enter after typing."},
                "interval": {"type": "number", "description": "Optional delay in seconds between characters (0-0.5)."},
            },
            "required": ["text"],
        },
    },
    {
        "name": "key_press",
        "description": "Press a key or hotkey combination such as 'enter', 'esc', 'ctrl+c', 'alt+tab', 'win+r', 'f5'.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keys": {"type": "string", "description": "Key or '+'-joined hotkey combo."},
                "repeat": {"type": "integer", "description": "Number of times to press (1-20, default 1)."},
            },
            "required": ["keys"],
        },
    },
    {
        "name": "list_windows",
        "description": "List visible top-level windows with hwnd, title, pid, bounds, and state.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filter": {"type": "string", "description": "Optional case-insensitive title substring filter."},
                "include_minimized": {"type": "boolean", "description": "Include minimized windows (default true)."},
                "limit": {"type": "integer", "description": "Maximum windows to return (default 50)."},
            },
        },
    },
    {
        "name": "focus_window",
        "description": "Focus, minimize, maximize, restore, move/resize, or close a window by hwnd or title.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "hwnd": {"type": "integer", "description": "Window handle from list_windows."},
                "title": {"type": "string", "description": "Case-insensitive window title substring."},
                "action": {
                    "type": "string",
                    "enum": ["focus", "minimize", "maximize", "restore", "move", "close"],
                    "description": "Window action (default focus).",
                },
                "x": {"type": "integer", "description": "New left position (for action='move')."},
                "y": {"type": "integer", "description": "New top position (for action='move')."},
                "width": {"type": "integer", "description": "New width in pixels (for action='move')."},
                "height": {"type": "integer", "description": "New height in pixels (for action='move')."},
            },
        },
    },
    {
        "name": "clipboard_get",
        "description": "Read plain Unicode text currently stored in the system clipboard.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_chars": {"type": "integer", "description": "Maximum characters to return (default 50000)."},
            },
        },
    },
    {
        "name": "clipboard_set",
        "description": "Write plain Unicode text to the system clipboard.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to copy into the clipboard."},
            },
            "required": ["text"],
        },
    },
    {
        "name": "wait",
        "description": "Wait for a short duration (0.05 to 30 seconds) for UI transitions to settle.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "seconds": {"type": "number", "description": "Seconds to wait (default 1.0, max 30)."},
            },
        },
    },
    {
        "name": "ui_tree",
        "description": (
            "Inspect the Windows UI Automation accessibility tree of the active or named window, returning "
            "controls (Button, Edit, MenuItem, TabItem, Hyperlink, etc.) with exact screen coordinates."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "hwnd": {"type": "integer", "description": "Optional target window HWND."},
                "window": {"type": "string", "description": "Optional target window title substring."},
                "max_depth": {"type": "integer", "description": "Tree traversal depth (1-12, default 6)."},
                "max_elements": {"type": "integer", "description": "Maximum elements to return (1-300, default 100)."},
                "interactive_only": {
                    "type": "boolean",
                    "description": "Filter to interactive controls (default true).",
                },
            },
        },
    },
    {
        "name": "ui_find",
        "description": "Search UI Automation controls by name substring, control_type, or automation_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "hwnd": {"type": "integer"},
                "window": {"type": "string"},
                "name": {"type": "string", "description": "Case-insensitive control name substring."},
                "control_type": {"type": "string", "description": "e.g. Button, Edit, MenuItem, TabItem, CheckBox."},
                "automation_id": {"type": "string", "description": "Exact AutomationId."},
                "max_depth": {"type": "integer"},
            },
        },
    },
    {
        "name": "ui_click",
        "description": "Invoke or click a UI Automation control directly by name, automation_id, or control_type.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "hwnd": {"type": "integer"},
                "window": {"type": "string"},
                "name": {"type": "string"},
                "automation_id": {"type": "string"},
                "control_type": {"type": "string"},
                "occurrence": {"type": "integer", "description": "0-based index when multiple controls match."},
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "clicks": {"type": "integer"},
                "physical_click": {
                    "type": "boolean",
                    "description": "Force physical mouse click instead of UIA Invoke.",
                },
            },
        },
    },
    {
        "name": "ui_set_value",
        "description": "Set text into a UI Edit/ComboBox control via UIA ValuePattern (or focus+type fallback).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "hwnd": {"type": "integer"},
                "window": {"type": "string"},
                "name": {"type": "string"},
                "automation_id": {"type": "string"},
                "control_type": {"type": "string"},
                "value": {"type": "string", "description": "Text to set."},
                "occurrence": {"type": "integer"},
                "enter": {"type": "boolean", "description": "Press Enter after setting value."},
            },
            "required": ["value"],
        },
    },
    {
        "name": "ocr_screen",
        "description": (
            "Run Windows built-in offline OCR (supports Chinese/English) on a screen, region, or window, "
            "returning recognized text lines and exact screen bounding boxes for clicking."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "monitor": {"type": "integer"},
                "window": {"type": "string"},
                "hwnd": {"type": "integer"},
                "region": {
                    "type": "object",
                    "properties": {
                        "x": {"type": "integer"}, "y": {"type": "integer"},
                        "width": {"type": "integer"}, "height": {"type": "integer"},
                    },
                    "required": ["x", "y", "width", "height"],
                },
                "language": {"type": "string", "description": "Optional BCP-47 tag such as zh-Hans-CN or en-US."},
            },
        },
    },
    {
        "name": "click_text",
        "description": "Find visible text on screen using Windows native OCR and click its center.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to locate and click."},
                "occurrence": {"type": "integer", "description": "0-based match index."},
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "clicks": {"type": "integer"},
                "monitor": {"type": "integer"},
                "window": {"type": "string"},
                "hwnd": {"type": "integer"},
                "region": {"type": "object"},
                "language": {"type": "string"},
            },
            "required": ["text"],
        },
    },
    {
        "name": "launch_app",
        "description": (
            "Launch a Windows app by alias (notepad, calc, msedge, explorer, settings), "
            "Start Menu name, path, or URI."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "App name, executable path, document path, or URI."},
                "args": {"type": "array", "items": {"type": "string"}},
                "cwd": {"type": "string"},
                "wait_window": {"type": "string", "description": "Optional window title substring to wait for."},
                "timeout": {"type": "number", "description": "Wait timeout in seconds (default 10)."},
            },
            "required": ["target"],
        },
    },
    {
        "name": "wait_for_window",
        "description": "Wait until a window matching title appears (state='present') or closes (state='gone').",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Case-insensitive window title substring."},
                "state": {"type": "string", "enum": ["present", "gone"]},
                "timeout": {"type": "number", "description": "Timeout in seconds (default 10, max 30)."},
            },
            "required": ["title"],
        },
    },
    {
        "name": "list_processes",
        "description": "List running Windows processes sorted by memory usage (pid, name, memory_mb, window_title).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filter": {"type": "string", "description": "Optional substring filter on process name or title."},
                "limit": {"type": "integer", "description": "Max processes to return (default 50)."},
            },
        },
    },
    {
        "name": "kill_process",
        "description": "Terminate a running process by PID or executable name (refuses critical system processes).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pid": {"type": "integer"},
                "name": {"type": "string"},
                "force": {"type": "boolean"},
            },
        },
    },
    {
        "name": "system_info",
        "description": "Return Windows OS version, hostname, CPU cores, RAM, disk free space, and battery status.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "notify",
        "description": "Display a native Windows desktop balloon notification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "message": {"type": "string"},
            },
            "required": ["message"],
        },
    },
    {
        "name": "screen_snapshot",
        "description": (
            "Fast single-call observe: captures a lightweight JPEG screenshot (with optional Set-of-Mark UI boxes), "
            "foreground window, cursor position, and interactive UI Automation controls all at once."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "monitor": {"type": "integer"},
                "window": {"type": "string"},
                "hwnd": {"type": "integer"},
                "region": {"type": "object"},
                "include_ui": {"type": "boolean", "description": "Include UIA interactive controls (default true)."},
                "annotate_ui": {"type": "boolean", "description": "Overlay numbered UI boxes on screenshot."},
                "grid": {"type": "boolean"},
                "max_width": {"type": "integer", "description": "Default 1024 for fast vision inference."},
                "format": {"type": "string", "enum": ["jpeg", "png"]},
                "quality": {"type": "integer"},
            },
        },
    },
    {
        "name": "action_batch",
        "description": (
            "Execute up to 25 GUI actions sequentially in ONE single call (eliminating extra LLM round-trips), "
            "optionally returning a fast JPEG verification screenshot at the end."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "actions": {
                    "type": "array",
                    "description": (
                        "Ordered list of {tool, args} objects, e.g. focus_window -> ui_set_value -> key_press."
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "tool": {"type": "string"},
                            "args": {"type": "object"},
                        },
                        "required": ["tool"],
                    },
                },
                "delay_ms": {"type": "integer", "description": "Pause between steps in ms (default 40)."},
                "stop_on_error": {"type": "boolean", "description": "Stop immediately on first error (default true)."},
                "screenshot_after": {"type": "boolean", "description": "Return a fast JPEG screenshot after batch."},
                "screenshot_args": {"type": "object"},
            },
            "required": ["actions"],
        },
    },
    {
        "name": "wait_for_change",
        "description": (
            "Smart screen-diff wait: polls rapidly (~80ms) and returns the moment the screen or window changes, "
            "instead of wasting seconds on a fixed wait()."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "timeout": {"type": "number", "description": "Max seconds to wait (default 5.0, max 30)."},
                "interval": {"type": "number", "description": "Polling interval in seconds (default 0.08)."},
                "threshold": {"type": "number", "description": "Changed pixel fraction to trigger (default 0.01)."},
                "monitor": {"type": "integer"},
                "window": {"type": "string"},
                "hwnd": {"type": "integer"},
                "region": {"type": "object"},
                "screenshot_after": {"type": "boolean", "description": "Attach fresh JPEG screenshot once changed."},
                "screenshot_args": {"type": "object"},
            },
        },
    },
]
