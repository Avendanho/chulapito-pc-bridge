"""Tela viva no segundo monitor via Win32 GDI puro (stdlib + ctypes).
- Criada com WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW e exibida apenas com SWP_NOACTIVATE | HWND_BOTTOM.
- GARANTIDO nunca roubar foco (GetForegroundWindow permanece inalterado).
- Nao aparece na barra de tarefas, Alt+Tab nem GET /apps.
- Fecha/oculta imediatamente quando streaming, jogo Steam ou janela do usuario ocupa o 2o monitor.
"""

import ctypes
from ctypes import wintypes
import datetime
import threading
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

WS_POPUP = 0x80000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

WM_DESTROY = 0x0002
WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
WM_MOUSEACTIVATE = 0x0021
WM_TIMER = 0x0113
WM_APP_SHOW = 0x8001
WM_APP_HIDE = 0x8002
WM_APP_REFRESH = 0x8003
WM_APP_QUIT = 0x8004

MA_NOACTIVATE = 3
SW_HIDE = 0
HWND_BOTTOM = wintypes.HWND(1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_HIDEWINDOW = 0x0080

SRCCOPY = 0x00CC0020
TRANSPARENT = 1
CLEARTYPE_QUALITY = 5
DT_LEFT = 0x0000
DT_RIGHT = 0x0002
DT_CENTER = 0x0001
DT_SINGLELINE = 0x0020
DT_VCENTER = 0x0004
DT_END_ELLIPSIS = 0x8000
PS_SOLID = 0


def _rgb(r, g, b):
    return r | (g << 8) | (b << 16)


# Paleta Direção B ("Console Tátil")
COL_BG = _rgb(0x12, 0x13, 0x15)
COL_CARD = _rgb(0x19, 0x1B, 0x1E)
COL_BORDER = _rgb(0x2E, 0x32, 0x3A)
COL_TEXT = _rgb(0xEC, 0xEE, 0xF0)
COL_MUTED = _rgb(0x9B, 0xA1, 0xAB)
COL_ACCENT = _rgb(0xE3, 0xB3, 0x41)
COL_GREEN = _rgb(0x38, 0xC1, 0x72)
COL_INFO = _rgb(0x4E, 0x9C, 0xFF)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wintypes.HDC),
        ("fErase", wintypes.BOOL),
        ("rcPaint", wintypes.RECT),
        ("fRestore", wintypes.BOOL),
        ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


user32.DefWindowProcW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = (ctypes.POINTER(WNDCLASSW),)
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = (
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
)
user32.CreateWindowExW.restype = wintypes.HWND
user32.GetMessageW.argtypes = (ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
user32.GetMessageW.restype = ctypes.c_int
user32.TranslateMessage.argtypes = (ctypes.POINTER(MSG),)
user32.DispatchMessageW.argtypes = (ctypes.POINTER(MSG),)
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.PostQuitMessage.argtypes = (ctypes.c_int,)
user32.SetTimer.argtypes = (wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p)
user32.KillTimer.argtypes = (wintypes.HWND, ctypes.c_size_t)
user32.BeginPaint.argtypes = (wintypes.HWND, ctypes.POINTER(PAINTSTRUCT))
user32.BeginPaint.restype = wintypes.HDC
user32.EndPaint.argtypes = (wintypes.HWND, ctypes.POINTER(PAINTSTRUCT))
user32.InvalidateRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT), wintypes.BOOL)
user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user32.FillRect.argtypes = (wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH)
user32.DrawTextW.argtypes = (wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT), wintypes.UINT)
user32.DestroyWindow.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.restype = wintypes.BOOL

gdi32.CreateSolidBrush.argtypes = (wintypes.COLORREF,)
gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
gdi32.CreatePen.argtypes = (ctypes.c_int, ctypes.c_int, wintypes.COLORREF)
gdi32.CreatePen.restype = wintypes.HANDLE
gdi32.CreateFontW.argtypes = (
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR,
)
gdi32.CreateFontW.restype = wintypes.HANDLE
gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HANDLE)
gdi32.SelectObject.restype = wintypes.HANDLE
gdi32.DeleteObject.argtypes = (wintypes.HANDLE,)
gdi32.SetBkMode.argtypes = (wintypes.HDC, ctypes.c_int)
gdi32.SetTextColor.argtypes = (wintypes.HDC, wintypes.COLORREF)
gdi32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = (wintypes.HDC, ctypes.c_int, ctypes.c_int)
gdi32.CreateCompatibleBitmap.restype = wintypes.HANDLE
gdi32.BitBlt.argtypes = (wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD)
gdi32.DeleteDC.argtypes = (wintypes.HDC,)
gdi32.RoundRect.argtypes = (wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)

kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE


class AmbientDisplayManager:
    def __init__(
        self,
        store,
        get_secondary_monitor_fn,
        get_idle_seconds_fn,
        should_hide_fn,
        get_dashboard_data_fn,
    ):
        self.store = store
        self._get_secondary_monitor = get_secondary_monitor_fn
        self._get_idle_seconds = get_idle_seconds_fn
        self._should_hide = should_hide_fn
        self._get_dashboard_data = get_dashboard_data_fn

        self._lock = threading.RLock()
        self._hwnd = None
        self._ready = threading.Event()
        self._visible = False
        self._manual_force = False
        self._manual_suppressed = False
        self._last_rect = None
        self._last_hide_reason = ""
        self._wndproc_ref = None
        self._thread = None
        self._cached_data = {}
        self._last_data_ts = 0.0

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="ambient-display")
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def stop(self):
        hwnd = self._hwnd
        if hwnd:
            try:
                user32.PostMessageW(hwnd, WM_APP_QUIT, 0, 0)
            except Exception:
                pass

    def get_hwnd(self):
        return self._hwnd

    def get_runtime_status(self):
        sec = None
        try:
            sec = self._get_secondary_monitor()
        except Exception:
            sec = None
        with self._lock:
            return {
                "visivel": bool(self._visible),
                "monitor_secundario_disponivel": sec is not None,
                "monitor_label": f"{sec['rect']['width']}x{sec['rect']['height']}" if sec and sec.get("rect") else "",
                "motivo_oculta": self._last_hide_reason,
            }

    def notify_activity_hide(self, reason="streaming ou jogo aberto"):
        with self._lock:
            self._manual_force = False
            self._last_hide_reason = reason
            self._visible = False
        hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_APP_HIDE, 0, 0)

    def show_now(self):
        sec = self._get_secondary_monitor()
        if not sec or not sec.get("rect"):
            return 400, {"ok": False, "error": "segundo monitor nao encontrado"}
        hide_reason = self._should_hide(self._hwnd)
        if hide_reason:
            return 409, {"ok": False, "error": f"nao abri a tela viva agora: {hide_reason}"}
        self.start()
        self._refresh_data(force=True)
        with self._lock:
            self._manual_force = True
            self._manual_suppressed = False
            self._last_rect = dict(sec["rect"])
            self._last_hide_reason = ""
            self._visible = True
        hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_APP_SHOW, 0, 0)
            user32.PostMessageW(hwnd, WM_APP_REFRESH, 0, 0)
        return 200, {"ok": True, "visivel": True, "message": "Tela viva ligada no segundo monitor (sem roubar foco)."}

    def hide_now(self):
        with self._lock:
            self._manual_force = False
            self._manual_suppressed = True
            self._visible = False
            self._last_hide_reason = "desligada pelo usuario"
        hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_APP_HIDE, 0, 0)
        return 200, {"ok": True, "visivel": False, "message": "Tela viva desligada."}

    def _refresh_data(self, force=False):
        now = time.monotonic()
        if not force and (now - self._last_data_ts) < 3.0:
            return
        self._last_data_ts = now
        try:
            self.store.sync_canvas_if_due(force=False)
        except Exception:
            pass
        try:
            data = self._get_dashboard_data() or {}
        except Exception:
            data = {}
        with self._lock:
            self._cached_data = data

    def _evaluate_watchdog(self):
        hwnd = self._hwnd
        if not hwnd:
            return
        sec = None
        try:
            sec = self._get_secondary_monitor()
        except Exception:
            sec = None
        if not sec or not sec.get("rect"):
            with self._lock:
                was_vis = self._visible
                self._visible = False
                self._manual_force = False
                self._last_hide_reason = "segundo monitor desconectado"
            if was_vis:
                user32.ShowWindow(hwnd, SW_HIDE)
            return

        hide_reason = ""
        try:
            hide_reason = self._should_hide(hwnd) or ""
        except Exception:
            hide_reason = ""

        if hide_reason:
            with self._lock:
                was_vis = self._visible
                self._visible = False
                self._manual_force = False
                self._last_hide_reason = hide_reason
            if was_vis:
                user32.ShowWindow(hwnd, SW_HIDE)
            return

        with self._lock:
            auto_enabled = bool(self.store.get_compact_state().get("ativo_ocioso"))
            idle_min = int(self.store.get_compact_state().get("minutos_ocioso", 5))
            force_on = self._manual_force
            suppressed = self._manual_suppressed
            is_vis = self._visible

        idle_s = 0.0
        try:
            idle_s = float(self._get_idle_seconds() or 0.0)
        except Exception:
            idle_s = 0.0

        # Se usuario voltou a mexer, libera supressao manual para proxima ociosidade
        if suppressed and idle_s < 5.0 and auto_enabled:
            with self._lock:
                self._manual_suppressed = False
                suppressed = False

        should_show = force_on or (auto_enabled and not suppressed and idle_s >= idle_min * 60)
        if should_show:
            r = sec["rect"]
            with self._lock:
                self._last_rect = dict(r)
                self._visible = True
                self._last_hide_reason = ""
            self._refresh_data(force=not is_vis)
            user32.SetWindowPos(
                hwnd, HWND_BOTTOM,
                int(r["left"]), int(r["top"]), int(r["width"]), int(r["height"]),
                SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
            user32.InvalidateRect(hwnd, None, False)
        elif is_vis:
            with self._lock:
                self._visible = False
            user32.ShowWindow(hwnd, SW_HIDE)

    def _run_loop(self):
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = "ChulapitoAmbientDisplayWnd"

        def wnd_proc(hwnd, msg, wp, lp):
            if msg == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE
            if msg == WM_ERASEBKGND:
                return 1
            if msg == WM_PAINT:
                self._paint(hwnd)
                return 0
            if msg == WM_TIMER:
                self._evaluate_watchdog()
                return 0
            if msg == WM_APP_SHOW:
                with self._lock:
                    r = dict(self._last_rect) if self._last_rect else None
                if r:
                    user32.SetWindowPos(
                        hwnd, HWND_BOTTOM,
                        int(r["left"]), int(r["top"]), int(r["width"]), int(r["height"]),
                        SWP_NOACTIVATE | SWP_SHOWWINDOW,
                    )
                    user32.InvalidateRect(hwnd, None, False)
                return 0
            if msg == WM_APP_HIDE:
                user32.ShowWindow(hwnd, SW_HIDE)
                return 0
            if msg == WM_APP_REFRESH:
                user32.InvalidateRect(hwnd, None, False)
                return 0
            if msg == WM_APP_QUIT:
                user32.KillTimer(hwnd, 1)
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wp, lp)

        self._wndproc_ref = WNDPROC(wnd_proc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(
            WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
            cls_name,
            "Chulapito Tela Viva",
            WS_POPUP,
            0, 0, 1280, 720,
            None, None, hinst, None,
        )
        self._hwnd = hwnd
        self._ready.set()
        if not hwnd:
            return
        user32.SetTimer(hwnd, 1, 1000, None)
        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _paint(self, hwnd):
        ps = PAINTSTRUCT()
        hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
        if not hdc:
            return
        try:
            crect = wintypes.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(crect))
            w = max(1, crect.right - crect.left)
            h = max(1, crect.bottom - crect.top)

            memdc = gdi32.CreateCompatibleDC(hdc)
            bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
            old_bmp = gdi32.SelectObject(memdc, bmp)
            try:
                self._draw_dashboard(memdc, w, h)
                gdi32.BitBlt(hdc, 0, 0, w, h, memdc, 0, 0, SRCCOPY)
            finally:
                gdi32.SelectObject(memdc, old_bmp)
                gdi32.DeleteObject(bmp)
                gdi32.DeleteDC(memdc)
        finally:
            user32.EndPaint(hwnd, ctypes.byref(ps))

    def _draw_dashboard(self, dc, w, h):
        scale = max(0.8, min(2.2, h / 1080.0))

        def px(v):
            return max(1, int(round(v * scale)))

        bg_br = gdi32.CreateSolidBrush(COL_BG)
        card_br = gdi32.CreateSolidBrush(COL_CARD)
        pen = gdi32.CreatePen(PS_SOLID, px(1), COL_BORDER)
        accent_br = gdi32.CreateSolidBrush(COL_ACCENT)
        green_br = gdi32.CreateSolidBrush(COL_GREEN)
        info_br = gdi32.CreateSolidBrush(COL_INFO)
        try:
            full = wintypes.RECT(0, 0, w, h)
            user32.FillRect(dc, ctypes.byref(full), bg_br)
            gdi32.SetBkMode(dc, TRANSPARENT)

            f_clock = gdi32.CreateFontW(-px(164), 0, 0, 0, 700, 0, 0, 0, 0, 0, 0, CLEARTYPE_QUALITY, 0, "Segoe UI")
            f_date = gdi32.CreateFontW(-px(34), 0, 0, 0, 400, 0, 0, 0, 0, 0, 0, CLEARTYPE_QUALITY, 0, "Segoe UI")
            f_label = gdi32.CreateFontW(-px(20), 0, 0, 0, 600, 0, 0, 0, 0, 0, 0, CLEARTYPE_QUALITY, 0, "Consolas")
            f_title = gdi32.CreateFontW(-px(28), 0, 0, 0, 600, 0, 0, 0, 0, 0, 0, CLEARTYPE_QUALITY, 0, "Segoe UI")
            f_body = gdi32.CreateFontW(-px(24), 0, 0, 0, 400, 0, 0, 0, 0, 0, 0, CLEARTYPE_QUALITY, 0, "Segoe UI")
            try:
                with self._lock:
                    data = dict(self._cached_data)

                pad = px(64)
                now = datetime.datetime.now()
                weekdays = ["Segunda-feira", "Terça-feira", "Quarta-feira", "Quinta-feira", "Sexta-feira", "Sábado", "Domingo"]
                months = ["", "jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
                date_str = f"{weekdays[now.weekday()]}, {now.day} de {months[now.month]} de {now.year}"

                def draw_card(x1, y1, x2, y2):
                    old_b = gdi32.SelectObject(dc, card_br)
                    old_p = gdi32.SelectObject(dc, pen)
                    gdi32.RoundRect(dc, x1, y1, x2, y2, px(18), px(18))
                    gdi32.SelectObject(dc, old_b)
                    gdi32.SelectObject(dc, old_p)

                def draw_txt(font, color, text, x1, y1, x2, y2, flags=DT_LEFT | DT_SINGLELINE | DT_END_ELLIPSIS):
                    old_f = gdi32.SelectObject(dc, font)
                    gdi32.SetTextColor(dc, color)
                    rc = wintypes.RECT(x1, y1, x2, y2)
                    user32.DrawTextW(dc, str(text), -1, ctypes.byref(rc), flags)
                    gdi32.SelectObject(dc, old_f)

                # Header band
                draw_txt(f_label, COL_ACCENT, "EL CHULAPITO · TELA VIVA", pad, px(40), w // 2, px(76))
                foco = data.get("foco") or {}
                if foco.get("ativo"):
                    rm = int(foco.get("restante_seg", 0))
                    ftxt = f"FOCO ATIVO · {rm // 60:02d}:{rm % 60:02d}"
                    draw_txt(f_label, COL_GREEN, ftxt, w // 2, px(40), w - pad, px(76), DT_RIGHT | DT_SINGLELINE)
                else:
                    draw_txt(f_label, COL_MUTED, "SEGUNDO MONITOR · SEM ROUBAR FOCO", w // 2, px(40), w - pad, px(76), DT_RIGHT | DT_SINGLELINE)

                # Clock block
                draw_txt(f_clock, COL_TEXT, now.strftime("%H:%M"), pad, px(90), w - pad, px(285))
                draw_txt(f_date, COL_MUTED, date_str, pad, px(278), w - pad, px(330))

                # Telemetry strip
                midia = data.get("midia") or {}
                cpu = data.get("cpu_percent", "--")
                ram = (data.get("ram") or {}).get("percent", "--")
                gpu = data.get("gpu") or {}
                gpu_txt = f"{gpu.get('temp_c', '--')}°C" if gpu.get("available") else "--"
                bat = data.get("bateria") or {}
                bat_txt = f"{bat.get('percent', '--')}%{' · AC' if bat.get('ac_online') else ''}"

                y_cards = px(370)
                gap = px(28)
                col_w = (w - pad * 2 - gap) // 2

                # Left column: Spotify / Media + Hardware
                draw_card(pad, y_cards, pad + col_w, y_cards + px(210))
                dot = wintypes.RECT(pad + px(26), y_cards + px(30), pad + px(36), y_cards + px(40))
                user32.FillRect(dc, ctypes.byref(dot), green_br if midia.get("active") else pen)
                draw_txt(f_label, COL_MUTED, "SPOTIFY / MÍDIA", pad + px(48), y_cards + px(22), pad + col_w - px(24), y_cards + px(52))
                if midia.get("active") and midia.get("title"):
                    draw_txt(f_title, COL_TEXT, midia.get("title"), pad + px(26), y_cards + px(70), pad + col_w - px(24), y_cards + px(118))
                    draw_txt(f_body, COL_MUTED, midia.get("artist") or midia.get("app") or "", pad + px(26), y_cards + px(124), pad + col_w - px(24), y_cards + px(164))
                else:
                    draw_txt(f_title, COL_MUTED, "Nada tocando agora", pad + px(26), y_cards + px(82), pad + col_w - px(24), y_cards + px(130))

                draw_card(pad, y_cards + px(236), pad + col_w, y_cards + px(410))
                draw_txt(f_label, COL_MUTED, "NOTEBOOK AO VIVO", pad + px(26), y_cards + px(260), pad + col_w - px(24), y_cards + px(290))
                draw_txt(f_title, COL_TEXT, f"CPU {cpu}%   RAM {ram}%", pad + px(26), y_cards + px(304), pad + col_w - px(24), y_cards + px(346))
                draw_txt(f_body, COL_MUTED, f"GPU {gpu_txt}   ·   Bateria {bat_txt}", pad + px(26), y_cards + px(352), pad + col_w - px(24), y_cards + px(390))

                # Right column: Tasks & Deliveries
                rx = pad + col_w + gap
                tarefas = data.get("tarefas") or []
                entregas = data.get("entregas") or []

                draw_card(rx, y_cards, rx + col_w, y_cards + px(285))
                dot2 = wintypes.RECT(rx + px(26), y_cards + px(30), rx + px(36), y_cards + px(40))
                user32.FillRect(dc, ctypes.byref(dot2), info_br if tarefas else pen)
                draw_txt(f_label, COL_MUTED, "TAREFAS E PRAZOS", rx + px(48), y_cards + px(22), rx + col_w - px(24), y_cards + px(52))
                if tarefas:
                    ty = y_cards + px(68)
                    for item in tarefas[:4]:
                        ttl = item.get("titulo", "")
                        pr = item.get("prazo", "")
                        draw_txt(f_body, COL_TEXT, ttl, rx + px(26), ty, rx + col_w - px(160), ty + px(40))
                        if pr:
                            draw_txt(f_label, COL_ACCENT, pr, rx + col_w - px(154), ty + px(4), rx + col_w - px(24), ty + px(38), DT_RIGHT | DT_SINGLELINE)
                        ty += px(48)
                else:
                    draw_txt(f_body, COL_MUTED, "Nenhuma tarefa configurada.", rx + px(26), y_cards + px(84), rx + col_w - px(24), y_cards + px(130))
                    draw_txt(f_label, COL_MUTED, "Adicione no painel ou conecte um feed .ics", rx + px(26), y_cards + px(138), rx + col_w - px(24), y_cards + px(176))

                draw_card(rx, y_cards + px(311), rx + col_w, y_cards + px(540))
                dot3 = wintypes.RECT(rx + px(26), y_cards + px(341), rx + px(36), y_cards + px(351))
                user32.FillRect(dc, ctypes.byref(dot3), accent_br if entregas else pen)
                draw_txt(f_label, COL_MUTED, "ENTREGAS A CAMINHO", rx + px(48), y_cards + px(333), rx + col_w - px(24), y_cards + px(363))
                if entregas:
                    ey = y_cards + px(378)
                    for item in entregas[:3]:
                        draw_txt(f_body, COL_TEXT, item.get("titulo", ""), rx + px(26), ey, rx + col_w - px(160), ey + px(40))
                        pr = item.get("prazo", "") or item.get("detalhe", "")
                        if pr:
                            draw_txt(f_label, COL_MUTED, pr, rx + col_w - px(154), ey + px(4), rx + col_w - px(24), ey + px(38), DT_RIGHT | DT_SINGLELINE)
                        ey += px(48)
                else:
                    draw_txt(f_body, COL_MUTED, "Nenhuma entrega cadastrada.", rx + px(26), y_cards + px(398), rx + col_w - px(24), y_cards + px(442))

                # Footer
                draw_txt(f_label, COL_MUTED, "Desliga automaticamente ao abrir streaming ou jogo · Controle pelo painel no celular", pad, h - px(62), w - pad, h - px(26))
            finally:
                for f in (f_clock, f_date, f_label, f_title, f_body):
                    gdi32.DeleteObject(f)
        finally:
            for o in (bg_br, card_br, pen, accent_br, green_br, info_br):
                gdi32.DeleteObject(o)
