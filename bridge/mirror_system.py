"""Primitivas Win32 do Espelho: tela virtual, bloqueio/UAC, indicador WDA_EXCLUDEFROMCAPTURE e SendInput.

Seguro para importar em CI/headless Linux (imports Win32 apenas quando os.name == 'nt').
"""

from __future__ import annotations

import os
import threading
import time

from mirror_geometry import (
    MirrorGeometry,
    normalized_to_physical_pixel,
    physical_pixel_to_sendinput_abs,
)

# Win32 mouse constants
INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
ABS_MOVE_FLAGS = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

DESKTOP_READOBJECTS = 0x0001
UOI_NAME = 2
WTSSessionInfoEx = 25
WTS_SESSIONSTATE_LOCK = 0

WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
LWA_ALPHA = 0x00000002
WDA_MONITOR = 0x00000001
WDA_EXCLUDEFROMCAPTURE = 0x00000011
HTTRANSPARENT = -1
MA_NOACTIVATE = 3
WM_NCHITTEST = 0x0084
WM_MOUSEACTIVATE = 0x0021
WM_PAINT = 0x000F
WM_DESTROY = 0x0002
WM_APP = 0x8000
WM_APP_SHOW = WM_APP + 21
WM_APP_UPDATE = WM_APP + 22
WM_APP_HIDE = WM_APP + 23
WM_APP_QUIT = WM_APP + 24


def get_virtual_screen_rect() -> dict | None:
    if os.name != "nt":
        return None
    try:
        import ctypes
        user32 = ctypes.windll.user32
        vx = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        vy = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
        vw = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        vh = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        if vw > 0 and vh > 0:
            return {"left": vx, "top": vy, "width": vw, "height": vh}
    except Exception:
        pass
    return None


def _is_wts_session_locked() -> bool | None:
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    class _WTSINFOEX_LEVEL1_W(ctypes.Structure):
        _fields_ = [
            ("SessionId", wintypes.ULONG),
            ("SessionState", ctypes.c_int),
            ("SessionFlags", wintypes.LONG),
            ("WinStationName", wintypes.WCHAR * 33),
            ("UserName", wintypes.WCHAR * 21),
            ("DomainName", wintypes.WCHAR * 18),
            ("LogonTime", ctypes.c_int64),  # forca alinhamento de 8 bytes em x64
        ]

    class _WTSINFOEXW(ctypes.Structure):
        _fields_ = [
            ("Level", wintypes.DWORD),
            ("Data", _WTSINFOEX_LEVEL1_W),
        ]

    wtsapi32 = ctypes.windll.wtsapi32
    p_buf = ctypes.c_void_p(0)
    bytes_ret = wintypes.DWORD(0)
    try:
        ok = wtsapi32.WTSQuerySessionInformationW(
            wintypes.HANDLE(0),
            wintypes.DWORD(0xFFFFFFFF),
            WTSSessionInfoEx,
            ctypes.byref(p_buf),
            ctypes.byref(bytes_ret),
        )
        if not ok or not p_buf.value or bytes_ret.value < 20:
            return None
        info = ctypes.cast(p_buf.value, ctypes.POINTER(_WTSINFOEXW)).contents
        if info.Level == 1:
            return info.Data.SessionFlags == WTS_SESSIONSTATE_LOCK
    except Exception:
        return None
    finally:
        if p_buf.value:
            try:
                wtsapi32.WTSFreeMemory(p_buf)
            except Exception:
                pass
    return None


def detect_desktop_security_state() -> dict:
    """Detecta tela bloqueada ou Desktop Seguro (UAC/Winlogon) sem nunca tentar burlar protecoes."""
    if os.name != "nt":
        return {"state": "default", "capturable": True, "desktop_name": "Default", "message": ""}

    wts_locked = _is_wts_session_locked()
    if wts_locked is True:
        return {
            "state": "locked",
            "capturable": False,
            "desktop_name": "Winlogon",
            "message": "A tela do notebook está bloqueada. Desbloqueie direto no notebook para continuar vendo.",
        }

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    hdesk = None
    try:
        hdesk = user32.OpenInputDesktop(0, False, DESKTOP_READOBJECTS)
        if not hdesk:
            return {
                "state": "secure_desktop",
                "capturable": False,
                "desktop_name": "Winlogon",
                "message": "Tela protegida do Windows (UAC ou permissão de administrador) ativa. Confirme ou feche no notebook para retomar.",
            }
        buf = ctypes.create_unicode_buffer(128)
        needed = wintypes.DWORD(0)
        ok = user32.GetUserObjectInformationW(hdesk, UOI_NAME, buf, ctypes.sizeof(buf), ctypes.byref(needed))
        name = buf.value.strip() if ok else ""
        low = name.lower()
        if low == "screen-saver":
            return {
                "state": "locked",
                "capturable": False,
                "desktop_name": name,
                "message": "Proteção de tela ativa no notebook. Desbloqueie ou mexa no mouse para continuar.",
            }
        if low and low != "default":
            return {
                "state": "secure_desktop",
                "capturable": False,
                "desktop_name": name,
                "message": "Tela protegida do Windows ativa. Confirme ou feche no notebook para retomar o espelho.",
            }
        return {"state": "default", "capturable": True, "desktop_name": name or "Default", "message": ""}
    except Exception:
        return {"state": "default", "capturable": True, "desktop_name": "Default", "message": ""}
    finally:
        if hdesk:
            try:
                user32.CloseDesktop(hdesk)
            except Exception:
                pass


def _default_send_mouse_event(flags: int, dx: int = 0, dy: int = 0, mouse_data: int = 0) -> None:
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class _INPUT_U(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_U)]

    inp = _INPUT()
    inp.type = INPUT_MOUSE
    inp.u.mi = _MOUSEINPUT(int(dx), int(dy), int(mouse_data) & 0xFFFFFFFF, int(flags), 0, 0)
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


class MirrorInputController:
    """Controla ponteiro absoluto multi-monitor com watchdog anti-botao-preso."""

    DRAG_IDLE_TIMEOUT_SEC = 4.0
    DRAG_MAX_DURATION_SEC = 30.0

    def __init__(
        self,
        send_mouse_fn=None,
        send_unicode_text_fn=None,
        send_virtual_key_fn=None,
        send_virtual_key_combo_fn=None,
        clock_fn=None,
    ):
        self._send_mouse = send_mouse_fn or _default_send_mouse_event
        self._send_text = send_unicode_text_fn
        self._send_vk = send_virtual_key_fn
        self._send_combo = send_virtual_key_combo_fn
        self._clock = clock_fn or time.monotonic
        self._lock = threading.Lock()
        self._held_buttons: set[str] = set()
        self._drag_started_at = 0.0
        self._drag_last_at = 0.0

    def held_buttons(self) -> set[str]:
        with self._lock:
            return set(self._held_buttons)

    def _down_flag(self, button: str) -> int:
        return MOUSEEVENTF_RIGHTDOWN if button == "right" else MOUSEEVENTF_LEFTDOWN

    def _up_flag(self, button: str) -> int:
        return MOUSEEVENTF_RIGHTUP if button == "right" else MOUSEEVENTF_LEFTUP

    def release_all_buttons(self) -> list[str]:
        with self._lock:
            to_release = list(self._held_buttons)
            self._held_buttons.clear()
            self._drag_started_at = 0.0
            self._drag_last_at = 0.0
        for btn in to_release:
            try:
                self._send_mouse(self._up_flag(btn), 0, 0, 0)
            except Exception:
                pass
        return to_release

    def check_drag_watchdog(self) -> bool:
        now = self._clock()
        should_release = False
        with self._lock:
            if self._held_buttons:
                if (now - self._drag_last_at) >= self.DRAG_IDLE_TIMEOUT_SEC or (now - self._drag_started_at) >= self.DRAG_MAX_DURATION_SEC:
                    should_release = True
        if should_release:
            self.release_all_buttons()
            return True
        return False

    def move_norm(self, geom: MirrorGeometry, nx: float, ny: float) -> dict:
        px, py, dead = normalized_to_physical_pixel(geom, nx, ny, clamp_dead_zone=True)
        ax, ay = physical_pixel_to_sendinput_abs(px, py, geom.virtual_screen)
        self._send_mouse(ABS_MOVE_FLAGS, ax, ay, 0)
        with self._lock:
            if self._held_buttons:
                self._drag_last_at = self._clock()
        return {"ok": True, "px": px, "py": py, "abs_x": ax, "abs_y": ay, "dead_zone": dead}

    def click_norm(self, geom: MirrorGeometry, nx: float, ny: float, button: str = "left", double: bool = False) -> dict:
        px, py, dead = normalized_to_physical_pixel(geom, nx, ny, clamp_dead_zone=True)
        if dead:
            return {"ok": True, "ignored": True, "reason": "dead_zone"}
        ax, ay = physical_pixel_to_sendinput_abs(px, py, geom.virtual_screen)
        self._send_mouse(ABS_MOVE_FLAGS, ax, ay, 0)
        df = self._down_flag(button)
        uf = self._up_flag(button)
        self._send_mouse(df, 0, 0, 0)
        self._send_mouse(uf, 0, 0, 0)
        if double:
            time.sleep(0.03)
            self._send_mouse(df, 0, 0, 0)
            self._send_mouse(uf, 0, 0, 0)
        return {"ok": True, "px": px, "py": py, "abs_x": ax, "abs_y": ay, "button": button, "double": bool(double)}

    def drag_norm(self, geom: MirrorGeometry, phase: str, button: str = "left", nx: float | None = None, ny: float | None = None) -> dict:
        now = self._clock()
        if phase == "start":
            if nx is None or ny is None:
                return {"ok": False, "error": "coordenadas obrigatorias"}
            px, py, dead = normalized_to_physical_pixel(geom, nx, ny, clamp_dead_zone=True)
            if dead:
                return {"ok": True, "ignored": True, "reason": "dead_zone"}
            ax, ay = physical_pixel_to_sendinput_abs(px, py, geom.virtual_screen)
            self._send_mouse(ABS_MOVE_FLAGS, ax, ay, 0)
            with self._lock:
                if button not in self._held_buttons:
                    self._send_mouse(self._down_flag(button), 0, 0, 0)
                    self._held_buttons.add(button)
                    if self._drag_started_at <= 0:
                        self._drag_started_at = now
                self._drag_last_at = now
            return {"ok": True, "fase": "start", "px": px, "py": py}

        if phase == "move":
            if nx is None or ny is None:
                return {"ok": False, "error": "coordenadas obrigatorias"}
            return self.move_norm(geom, nx, ny)

        if phase == "end":
            if nx is not None and ny is not None:
                self.move_norm(geom, nx, ny)
            with self._lock:
                was_held = button in self._held_buttons
                self._held_buttons.discard(button)
                if not self._held_buttons:
                    self._drag_started_at = 0.0
                    self._drag_last_at = 0.0
            if was_held:
                self._send_mouse(self._up_flag(button), 0, 0, 0)
            return {"ok": True, "fase": "end", "released": was_held}
        return {"ok": False, "error": "fase invalida"}

    def scroll(self, geom: MirrorGeometry, dy: int = 0, dx: int = 0, nx: float | None = None, ny: float | None = None) -> dict:
        if nx is not None and ny is not None:
            self.move_norm(geom, nx, ny)
        if dy:
            self._send_mouse(MOUSEEVENTF_WHEEL, 0, 0, int(dy) & 0xFFFFFFFF)
        if dx:
            self._send_mouse(MOUSEEVENTF_HWHEEL, 0, 0, int(dx) & 0xFFFFFFFF)
        return {"ok": True, "dy": int(dy), "dx": int(dx)}

    def type_text(self, texto: str, enviar_enter: bool = False) -> dict:
        if self._send_text is None:
            return {"ok": False, "error": "teclado virtual indisponivel"}
        self._send_text(texto, press_enter=bool(enviar_enter))
        return {"ok": True, "chars": len(texto)}

    def send_key_seq(self, vks: tuple[int, ...]) -> dict:
        if len(vks) == 1 and self._send_vk is not None:
            self._send_vk(int(vks[0]))
            return {"ok": True}
        if len(vks) > 1 and self._send_combo is not None:
            self._send_combo(list(vks))
            return {"ok": True}
        return {"ok": False, "error": "envio de tecla indisponivel"}


class MirrorIndicatorOverlay:
    """Pilula discreta no topo do monitor principal com WDA_EXCLUDEFROMCAPTURE (nao entra no video)."""

    def __init__(self, get_primary_monitor_fn=None):
        self._get_primary = get_primary_monitor_fn
        self._hwnd = None
        self._thread = None
        self._ready = threading.Event()
        self._modo = "olhar"
        self._visible = False
        self._excluded = False
        self._wndproc_ref = None

    def get_hwnd(self) -> int | None:
        return int(self._hwnd) if self._hwnd else None

    def is_visible(self) -> bool:
        return bool(self._visible)

    def is_excluded(self) -> bool:
        return bool(self._excluded)

    def _ensure_thread(self) -> None:
        if os.name != "nt":
            return
        if self._thread and self._thread.is_alive():
            return
        self._ready.clear()
        self._thread = threading.Thread(target=self._run_loop, name="chulapito-mirror-pill", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)

    def _compute_rect(self):
        prim = self._get_primary() if callable(self._get_primary) else None
        if isinstance(prim, dict):
            r = prim.get("rect") if isinstance(prim.get("rect"), dict) else prim
            left = int(r.get("left", 0))
            top = int(r.get("top", 0))
            width = int(r.get("width", 1920))
            scale = max(1.0, float(prim.get("scale_pct") or 100) / 100.0)
        else:
            left, top, width, scale = 0, 0, 1920, 1.0
        w = int((308 if self._modo == "controlar" else 258) * scale)
        h = int(34 * scale)
        x = left + max(0, (width - w) // 2)
        y = top + int(12 * scale)
        return x, y, w, h, scale

    def _run_loop(self) -> None:
        import ctypes
        from ctypes import wintypes

        LRESULT = ctypes.c_ssize_t
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        # Declaracoes explicitas x64 para evitar OverflowError / truncamento de ponteiros em DefWindowProcW e handles GDI
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.restype = wintypes.BOOL
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SetWindowPos.restype = wintypes.BOOL
        user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
        user32.SetWindowRgn.restype = ctypes.c_int
        user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
        user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
        user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT), wintypes.BOOL]
        user32.InvalidateRect.restype = wintypes.BOOL
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.DestroyWindow.restype = wintypes.BOOL
        user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetClientRect.restype = wintypes.BOOL
        user32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH]
        user32.FillRect.restype = ctypes.c_int
        user32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT), wintypes.UINT]
        user32.DrawTextW.restype = ctypes.c_int
        user32.BeginPaint.argtypes = [wintypes.HWND, ctypes.c_void_p]
        user32.BeginPaint.restype = wintypes.HDC
        user32.EndPaint.argtypes = [wintypes.HWND, ctypes.c_void_p]
        user32.EndPaint.restype = wintypes.BOOL
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        user32.PostQuitMessage.restype = None
        user32.RegisterClassW.argtypes = [ctypes.c_void_p]
        user32.RegisterClassW.restype = wintypes.ATOM
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = ctypes.c_int
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.TranslateMessage.restype = wintypes.BOOL
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.restype = LRESULT

        gdi32.CreateSolidBrush.argtypes = [wintypes.COLORREF]
        gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
        gdi32.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.COLORREF]
        gdi32.CreatePen.restype = wintypes.HPEN
        gdi32.CreateFontW.argtypes = [
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
            wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR,
        ]
        gdi32.CreateFontW.restype = wintypes.HFONT
        gdi32.CreateRoundRectRgn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        gdi32.CreateRoundRectRgn.restype = wintypes.HRGN
        gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi32.SelectObject.restype = wintypes.HGDIOBJ
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi32.DeleteObject.restype = wintypes.BOOL
        gdi32.Ellipse.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        gdi32.Ellipse.restype = wintypes.BOOL
        gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
        gdi32.SetBkMode.restype = ctypes.c_int
        gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
        gdi32.SetTextColor.restype = wintypes.COLORREF

        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        class _WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HICON),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
            ]

        class _PAINTSTRUCT(ctypes.Structure):
            _fields_ = [
                ("hdc", wintypes.HDC),
                ("fErase", wintypes.BOOL),
                ("rcPaint", wintypes.RECT),
                ("fRestore", wintypes.BOOL),
                ("fIncUpdate", wintypes.BOOL),
                ("rgbReserved", ctypes.c_byte * 32),
            ]

        def _paint(hwnd):
            ps = _PAINTSTRUCT()
            hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            if not hdc:
                return
            try:
                rc = wintypes.RECT()
                user32.GetClientRect(hwnd, ctypes.byref(rc))
                w = rc.right - rc.left
                h = rc.bottom - rc.top
                bg = gdi32.CreateSolidBrush(0x001C1816)  # #16181C (BGR)
                user32.FillRect(hdc, ctypes.byref(rc), bg)
                gdi32.DeleteObject(bg)

                dot_color = 0x0041B3E3 if self._modo == "controlar" else 0x0072C138  # amber / green (BGR)
                dot_br = gdi32.CreateSolidBrush(dot_color)
                dot_pen = gdi32.CreatePen(0, 1, dot_color)
                old_br = gdi32.SelectObject(hdc, dot_br)
                old_pen = gdi32.SelectObject(hdc, dot_pen)
                d = max(8, h // 3)
                dy = (h - d) // 2
                gdi32.Ellipse(hdc, 14, dy, 14 + d, dy + d)
                gdi32.SelectObject(hdc, old_br)
                gdi32.SelectObject(hdc, old_pen)
                gdi32.DeleteObject(dot_br)
                gdi32.DeleteObject(dot_pen)

                gdi32.SetBkMode(hdc, 1)  # TRANSPARENT
                gdi32.SetTextColor(hdc, 0x00F0EEEC)  # #ECEEF0 (BGR)
                font = gdi32.CreateFontW(-max(12, int(h * 0.44)), 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
                old_font = gdi32.SelectObject(hdc, font)
                label = "Espelho ativo · Controle no celular" if self._modo == "controlar" else "Espelho ativo no celular"
                tr = wintypes.RECT(14 + d + 10, 0, w - 10, h)
                user32.DrawTextW(hdc, label, -1, ctypes.byref(tr), 0x24)  # DT_SINGLELINE | DT_VCENTER
                gdi32.SelectObject(hdc, old_font)
                gdi32.DeleteObject(font)
            finally:
                user32.EndPaint(hwnd, ctypes.byref(ps))

        def _wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_NCHITTEST:
                return HTTRANSPARENT
            if msg == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE
            if msg == WM_PAINT:
                _paint(hwnd)
                return 0
            if msg == WM_APP_SHOW or msg == WM_APP_UPDATE:
                x, y, w, h, _ = self._compute_rect()
                hrgn = gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, h, h)
                user32.SetWindowRgn(hwnd, hrgn, True)
                user32.SetWindowPos(hwnd, wintypes.HWND(-1), x, y, w, h, 0x0010 | 0x0040)  # NOACTIVATE | SHOWWINDOW
                user32.InvalidateRect(hwnd, None, True)
                return 0
            if msg == WM_APP_HIDE:
                user32.ShowWindow(hwnd, 0)
                return 0
            if msg == WM_APP_QUIT:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(_wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = "ChulapitoMirrorIndicatorWnd"
        wc = _WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassW(ctypes.byref(wc))

        ex_style = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT | WS_EX_LAYERED
        x, y, w, h, _ = self._compute_rect()
        hwnd = user32.CreateWindowExW(ex_style, cls_name, "Espelho Ativo", WS_POPUP, x, y, w, h, None, None, hinst, None)
        self._hwnd = hwnd
        if hwnd:
            try:
                user32.SetLayeredWindowAttributes(hwnd, 0, 236, LWA_ALPHA)
                if user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
                    self._excluded = True
                else:
                    user32.SetWindowDisplayAffinity(hwnd, WDA_MONITOR)
                    self._excluded = False
            except Exception:
                self._excluded = False
        self._ready.set()
        if not hwnd:
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        self._hwnd = None

    def show(self, modo: str = "olhar") -> dict:
        self._modo = "controlar" if modo == "controlar" else "olhar"
        self._visible = True
        if os.name == "nt":
            self._ensure_thread()
            if self._hwnd:
                import ctypes
                ctypes.windll.user32.PostMessageW(self._hwnd, WM_APP_SHOW, 0, 0)
        return {"visible": True, "excluded_from_capture": self._excluded, "hwnd": self.get_hwnd()}

    def update_mode(self, modo: str) -> None:
        self._modo = "controlar" if modo == "controlar" else "olhar"
        if os.name == "nt" and self._visible and self._hwnd:
            import ctypes
            ctypes.windll.user32.PostMessageW(self._hwnd, WM_APP_UPDATE, 0, 0)

    def hide(self) -> None:
        self._visible = False
        if os.name == "nt" and self._hwnd:
            import ctypes
            ctypes.windll.user32.PostMessageW(self._hwnd, WM_APP_HIDE, 0, 0)

    def stop(self) -> None:
        self._visible = False
        if os.name == "nt" and self._hwnd:
            import ctypes
            ctypes.windll.user32.PostMessageW(self._hwnd, WM_APP_QUIT, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
