import ctypes
from ctypes import wintypes
import ipaddress
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import win_audio
import win_system
import bridge_features
import ambient_display
import download_manager
import etapa3_features
import etapa4_features
import etapa_a_audio
import clipboard_image
import dualsense_hid
import installer
import mirror_stream
import monitor_ddc
import onboarding
import phone_cam
import physical_triggers
import ps5_bridge
import replay_buffer
import screen_summary
import travel_tab
import upload_manager
import window_layouts
import screen_capture
import updater
import version
import wake_monitor
import youtube_search

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

BRIDGE_DIR = Path(__file__).resolve().parent
BASE = BRIDGE_DIR.parent
_ENV_DATA_DIR = os.environ.get("CHULAPITO_DATA_DIR", "").strip()
DATA_DIR = Path(_ENV_DATA_DIR).resolve() if _ENV_DATA_DIR else BASE
DATA_DIR.mkdir(parents=True, exist_ok=True)
WEB_DIR = BASE / "web"
CONFIG_PATH = DATA_DIR / "config.json"
CONFIG_EXAMPLE_PATH = BASE / "config.example.json"
TOKEN_PATH = DATA_DIR / "token.txt"
APP_VERSION = version.read_version(BASE)
PANEL_PATH = WEB_DIR / "painel.html"
CONVIDADO_PATH = WEB_DIR / "convidado.html"
ICONS_DIR = WEB_DIR / "icons"

# Mapa fechado de arquivos estaticos do PWA (sem acesso arbitrario a disco, sem exigir token).
STATIC_PWA_FILES = {
    "/manifest.webmanifest": (
        WEB_DIR / "manifest.webmanifest",
        "application/manifest+json; charset=utf-8",
        "no-cache",
        None,
    ),
    "/sw.js": (
        WEB_DIR / "sw.js",
        "application/javascript; charset=utf-8",
        "no-cache, no-store, must-revalidate",
        "/",
    ),
    "/favicon.ico": (
        ICONS_DIR / "icon-192.png",
        "image/png",
        "public, max-age=86400",
        None,
    ),
    "/icons/icon.svg": (
        ICONS_DIR / "icon.svg",
        "image/svg+xml; charset=utf-8",
        "public, max-age=86400",
        None,
    ),
    "/icons/icon-180.png": (
        ICONS_DIR / "icon-180.png",
        "image/png",
        "public, max-age=86400",
        None,
    ),
    "/icons/icon-192.png": (
        ICONS_DIR / "icon-192.png",
        "image/png",
        "public, max-age=86400",
        None,
    ),
    "/icons/icon-512.png": (
        ICONS_DIR / "icon-512.png",
        "image/png",
        "public, max-age=86400",
        None,
    ),
    "/icons/icon-maskable-512.png": (
        ICONS_DIR / "icon-maskable-512.png",
        "image/png",
        "public, max-age=86400",
        None,
    ),
}
MAX_BODY_BYTES = 8192
MAX_URL_LENGTH = 2048
MAX_TEXT_CHARS = 2000
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
BLOCKED_FILE_EXTENSIONS = frozenset({
    ".exe", ".msi", ".msp", ".bat", ".cmd", ".ps1", ".psm1", ".psd1",
    ".js", ".jse", ".mjs", ".vbs", ".vbe", ".wsf", ".wsh", ".scr",
    ".com", ".pif", ".hta", ".lnk", ".reg", ".dll", ".sys", ".cpl",
    ".jar", ".py", ".pyw", ".sh", ".appx", ".msix", ".inf", ".scf", ".url",
})
RESERVED_WIN_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
})
AUMID_PATTERN = re.compile(r"^[A-Za-z0-9._-]+![A-Za-z0-9._-]+$")
CHROME_PROFILE_PATTERN = re.compile(r"^[A-Za-z0-9 _.-]{1,64}$")
EXPLORER_PATH = os.path.expandvars(r"%WINDIR%\explorer.exe")
TAILSCALE_IPV4_NET = ipaddress.ip_network("100.64.0.0/10")
TAILSCALE_IPV6_NET = ipaddress.ip_network("fd7a:115c:a1e0::/48")

# Processos que a ponte NUNCA pode fechar, mesmo se aparecerem por engano no config.json.
PROTECTED_PROCESSES = frozenset({
    # Sistema Windows
    "system",
    "registry",
    "memory compression",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "winlogon.exe",
    "services.exe",
    "lsass.exe",
    "lsaiso.exe",
    "svchost.exe",
    "dwm.exe",
    "explorer.exe",
    "sihost.exe",
    "taskhostw.exe",
    "runtimebroker.exe",
    "fontdrvhost.exe",
    "conhost.exe",
    "audiodg.exe",
    "spoolsv.exe",
    "searchindexer.exe",
    "securityhealthservice.exe",
    "msmpeng.exe",
    "ctfmon.exe",
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    # A propria ponte e Python
    "python.exe",
    "pythonw.exe",
    "python3.exe",
    "python3.14.exe",
    "py.exe",
    "uv.exe",
    # Tailscale
    "tailscale.exe",
    "tailscaled.exe",
    "tailscale-ipn.exe",
    # Antigravity
    "agy.exe",
    "antigravity.exe",
    # Sunshine (streaming de jogos)
    "sunshine.exe",
    "sunshinesvc.exe",
    # Apps que nao devem ser fechados no modo jogo / servicos Acer
    "discord.exe",
    "steam.exe",
    "steamwebhelper.exe",
    "spotify.exe",
    "spotifylauncher.exe",
    "nitrosense.exe",
    "acercentralservice.exe",
    "aceragentservice.exe",
    "acersystemcentralservice.exe",
    "acerhardwareservice.exe",
})

# --- Estruturas Win32 para SendInput e fechamento educado de processos ---
ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800

EXTENDED_VKS = frozenset({0x25, 0x26, 0x27, 0x28})  # Setas esquerda, cima, direita, baixo
MAX_MOUSE_DELTA_CAP = 60
MAX_SCROLL_DELTA_CAP = 600

TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
WM_CLOSE = 0x0010
PROCESS_TERMINATE = 0x0001
SYNCHRONIZE = 0x00100000


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", INPUT_UNION),
    ]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ULONG_PTR),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shcore = ctypes.WinDLL("shcore", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

# Ativa Per-Monitor DPI Awareness V2 para coordenadas fisicas exatas entre monitores com escalas diferentes.
try:
    user32.SetProcessDpiAwarenessContext.argtypes = (ctypes.c_void_p,)
    user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), wintypes.LPARAM
)

SW_RESTORE = 9
SW_MAXIMIZE = 3
SW_SHOW = 5
GW_OWNER = 4
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
DWMWA_CLOAKED = 14
MONITOR_DEFAULTTONEAREST = 2
MONITORINFOF_PRIMARY = 1
HWND_TOPMOST = ctypes.c_void_p(-1)
HWND_NOTOPMOST = ctypes.c_void_p(-2)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_SHOWWINDOW = 0x0040
VK_F11 = 0x7A
VK_F = 0x46
VK_ESCAPE = 0x1B
VK_F6 = 0x75
YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"})
STREAMING_BROWSERS = frozenset({
    "chrome.exe",
    "msedge.exe",
    "brave.exe",
    "opera.exe",
    "firefox.exe",
    "vivaldi.exe",
})

STREAMING_STATE_PATH = Path(tempfile.gettempdir()) / "chulapito_streaming_windows.json"
STREAMING_LOCK = threading.Lock()
STREAMING_CLOSE_GRACE_SECONDS = 4.0

SCENE_LOCK = threading.Lock()
ACTIVE_SCENE = "normal"
LAST_STREAMING_SERVICE = "youtube"
LAST_SCENE_UNDO = None
SLEEP_TIMER_STATE = {
    "active": False,
    "ends_at": None,
    "minutes": 0,
    "action": "suspender",
    "stop_event": None,
    "thread": None,
}

STREAMING_SERVICES = {
    "youtube": {
        "label": "YouTube",
        "chrome_keywords": ("youtube",),
        "store_keywords": (),
        "domains": ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"),
    },
    "prime_video": {
        "label": "Prime Video",
        "chrome_keywords": ("prime video", "primevideo"),
        "store_keywords": ("prime video",),
        "domains": ("primevideo.com", "www.primevideo.com"),
    },
    "crunchyroll": {
        "label": "Crunchyroll",
        "chrome_keywords": ("crunchyroll",),
        "store_keywords": ("crunchyroll",),
        "domains": ("crunchyroll.com", "www.crunchyroll.com"),
    },
}

WORK_TITLE_GUARD = (
    "canvas",
    "portal de estudos",
    "painel el chulapito",
    "chulapito pc bridge",
    "github",
    "gmail",
    "google docs",
    "google drive",
    "google sheets",
    "outlook",
    "microsoft teams",
    "visual studio",
    "notion",
    "whatsapp",
)

user32.IsWindow.argtypes = (wintypes.HWND,)
user32.IsWindow.restype = wintypes.BOOL

user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.EnumWindows.argtypes = (WNDENUMPROC, wintypes.LPARAM)
user32.EnumWindows.restype = wintypes.BOOL
user32.EnumChildWindows.argtypes = (wintypes.HWND, WNDENUMPROC, wintypes.LPARAM)
user32.EnumChildWindows.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetClassNameW.restype = ctypes.c_int
dwmapi.DwmGetWindowAttribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.PostMessageW.restype = wintypes.BOOL
user32.EnumDisplayMonitors.argtypes = (wintypes.HDC, ctypes.POINTER(RECT), MONITORENUMPROC, wintypes.LPARAM)
user32.EnumDisplayMonitors.restype = wintypes.BOOL
user32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW))
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.IsIconic.restype = wintypes.BOOL
user32.IsZoomed.argtypes = (wintypes.HWND,)
user32.IsZoomed.restype = wintypes.BOOL
user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(RECT))
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetWindowLongW.restype = wintypes.LONG
user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
user32.ShowWindow.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = (
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
)
user32.SetWindowPos.restype = wintypes.BOOL
user32.GetForegroundWindow.argtypes = ()
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = (wintypes.HWND,)
user32.BringWindowToTop.restype = wintypes.BOOL
user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
user32.AttachThreadInput.restype = wintypes.BOOL

shcore.GetDpiForMonitor.argtypes = (
    wintypes.HMONITOR, ctypes.c_int, ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT)
)
shcore.GetDpiForMonitor.restype = ctypes.c_long

kernel32.GetCurrentThreadId.argtypes = ()
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
kernel32.Process32FirstW.restype = wintypes.BOOL
kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
kernel32.Process32NextW.restype = wintypes.BOOL
kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
kernel32.TerminateProcess.restype = wintypes.BOOL
kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
kernel32.CloseHandle.restype = wintypes.BOOL


def load_config():
    cfg, _created = onboarding.ensure_config_exists(CONFIG_PATH, CONFIG_EXAMPLE_PATH)
    return cfg


def load_or_create_token():
    token, created = onboarding.load_or_create_token_safe(TOKEN_PATH)
    if created:
        print("Chave de acesso criada com seguranca em token.txt.", flush=True)
    return token


CONFIG_LOCK = threading.RLock()


def validate_host(host):
    host_str = str(host).strip()
    if host_str.lower() == "localhost":
        return host_str
    try:
        addr = ipaddress.ip_address(host_str)
    except ValueError as exc:
        raise ValueError(f"host invalido em config.json: {host_str!r}") from exc
    if addr.is_loopback or addr in TAILSCALE_IPV4_NET or addr in TAILSCALE_IPV6_NET:
        return host_str
    raise ValueError(
        f"host nao permitido ({host_str}): use 127.0.0.1 (local) ou um IP privado Tailscale (100.64.0.0/10)."
    )


CONFIG = load_config()
TOKEN = load_or_create_token()
HOST = validate_host(CONFIG.get("host", "127.0.0.1"))
PORT = int(CONFIG.get("port", 8765))
COMMANDS = CONFIG.get("commands", {})
if not isinstance(COMMANDS, dict):
    COMMANDS = {}
for _builtin_k, _builtin_v in onboarding.BUILTIN_SYSTEM_COMMANDS.items():
    COMMANDS.setdefault(_builtin_k, dict(_builtin_v))
CLOSABLE_APPS = CONFIG.get("closable_apps", [])
CLOSE_GRACE_SECONDS = float(CONFIG.get("close_grace_seconds", 5))
BROWSER_PATH = os.path.expandvars(
    str(CONFIG.get("browser_path", r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe")).strip()
)


def get_browser_process_names():
    name = Path(BROWSER_PATH).name.lower() if BROWSER_PATH else "chrome.exe"
    return {name or "chrome.exe"}
DOWNLOADS_DIR = Path(
    os.path.expandvars(str(CONFIG.get("downloads_dir", r"%USERPROFILE%\Downloads\Chulapito")).strip())
)
CONFIG_MAX_TEXT_CHARS = min(max(1, int(CONFIG.get("max_text_chars", MAX_TEXT_CHARS))), MAX_TEXT_CHARS)
CONFIG_MAX_UPLOAD_BYTES = min(
    max(1024, int(CONFIG.get("max_upload_mb", 15)) * 1024 * 1024), MAX_UPLOAD_BYTES
)


def _validate_vk(vk_code):
    if not isinstance(vk_code, int) or isinstance(vk_code, bool) or not (1 <= vk_code <= 254):
        raise ValueError("codigo de tecla virtual invalido no config.json")
    return vk_code


def _key_flags(vk_code, key_up=False):
    flags = KEYEVENTF_EXTENDEDKEY if vk_code in EXTENDED_VKS else 0
    if key_up:
        flags |= KEYEVENTF_KEYUP
    return flags


def send_virtual_key(vk_code):
    vk_code = _validate_vk(vk_code)
    scan_code = user32.MapVirtualKeyW(vk_code, 0)
    inputs = (INPUT * 2)()
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].union.ki = KEYBDINPUT(
        wVk=vk_code, wScan=scan_code, dwFlags=_key_flags(vk_code, False), time=0, dwExtraInfo=0
    )
    inputs[1].type = INPUT_KEYBOARD
    inputs[1].union.ki = KEYBDINPUT(
        wVk=vk_code, wScan=scan_code, dwFlags=_key_flags(vk_code, True), time=0, dwExtraInfo=0
    )
    sent = user32.SendInput(2, inputs, ctypes.sizeof(INPUT))
    if sent != 2:
        err = ctypes.get_last_error()
        raise OSError(f"SendInput enviou {sent}/2 eventos (WinError {err})")


def send_virtual_key_combo(vk_codes, hold_seconds=0.0):
    if not isinstance(vk_codes, list) or not (1 <= len(vk_codes) <= 4):
        raise ValueError("combinacao de teclas invalida no config.json")
    validated = [_validate_vk(vk) for vk in vk_codes]
    if hold_seconds and hold_seconds > 0:
        downs = (INPUT * len(validated))()
        ups = (INPUT * len(validated))()
        for idx, vk in enumerate(validated):
            scan = user32.MapVirtualKeyW(vk, 0)
            downs[idx].type = INPUT_KEYBOARD
            downs[idx].union.ki = KEYBDINPUT(
                wVk=vk, wScan=scan, dwFlags=_key_flags(vk, False), time=0, dwExtraInfo=0
            )
        for idx, vk in enumerate(reversed(validated)):
            scan = user32.MapVirtualKeyW(vk, 0)
            ups[idx].type = INPUT_KEYBOARD
            ups[idx].union.ki = KEYBDINPUT(
                wVk=vk, wScan=scan, dwFlags=_key_flags(vk, True), time=0, dwExtraInfo=0
            )
        sent_down = user32.SendInput(len(validated), downs, ctypes.sizeof(INPUT))
        try:
            time.sleep(hold_seconds)
        finally:
            sent_up = user32.SendInput(len(validated), ups, ctypes.sizeof(INPUT))
        if sent_down != len(validated) or sent_up != len(validated):
            err = ctypes.get_last_error()
            raise OSError(f"SendInput enviou {sent_down}+{sent_up}/{len(validated) * 2} eventos (WinError {err})")
        return
    total = len(validated) * 2
    inputs = (INPUT * total)()
    idx = 0
    for vk in validated:
        scan = user32.MapVirtualKeyW(vk, 0)
        inputs[idx].type = INPUT_KEYBOARD
        inputs[idx].union.ki = KEYBDINPUT(
            wVk=vk, wScan=scan, dwFlags=_key_flags(vk, False), time=0, dwExtraInfo=0
        )
        idx += 1
    for vk in reversed(validated):
        scan = user32.MapVirtualKeyW(vk, 0)
        inputs[idx].type = INPUT_KEYBOARD
        inputs[idx].union.ki = KEYBDINPUT(
            wVk=vk, wScan=scan, dwFlags=_key_flags(vk, True), time=0, dwExtraInfo=0
        )
        idx += 1
    sent = user32.SendInput(total, inputs, ctypes.sizeof(INPUT))
    if sent != total:
        err = ctypes.get_last_error()
        raise OSError(f"SendInput enviou {sent}/{total} eventos (WinError {err})")


def send_unicode_text(text, press_enter=False):
    """Digita texto Unicode no app em foco via SendInput (nunca executa comando)."""
    events = []
    for ch in text:
        if ch == "\r":
            continue
        if ch == "\n":
            scan = user32.MapVirtualKeyW(0x0D, 0)
            events.append((0x0D, scan, 0))
            events.append((0x0D, scan, KEYEVENTF_KEYUP))
            continue
        # Codifica em UTF-16LE para lidar inclusive com emojis / pares substitutos
        u16 = ch.encode("utf-16-le")
        for i in range(0, len(u16), 2):
            unit = int.from_bytes(u16[i : i + 2], "little")
            events.append((0, unit, KEYEVENTF_UNICODE))
            events.append((0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    if press_enter:
        scan = user32.MapVirtualKeyW(0x0D, 0)
        events.append((0x0D, scan, 0))
        events.append((0x0D, scan, KEYEVENTF_KEYUP))
    # Envia em blocos seguros de ate 128 eventos
    chunk_size = 128
    for start in range(0, len(events), chunk_size):
        chunk = events[start : start + chunk_size]
        arr = (INPUT * len(chunk))()
        for idx, (vk, scan, flags) in enumerate(chunk):
            arr[idx].type = INPUT_KEYBOARD
            arr[idx].union.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
        sent = user32.SendInput(len(chunk), arr, ctypes.sizeof(INPUT))
        if sent != len(chunk):
            err = ctypes.get_last_error()
            raise OSError(f"SendInput unicode enviou {sent}/{len(chunk)} (WinError {err})")


def sanitize_and_save_upload(raw_filename, content_bytes):
    """Valida extensao, saneia nome e salva exclusivamente em Downloads\\Chulapito sem abrir/executar."""
    if not content_bytes:
        return 400, {"ok": False, "error": "arquivo vazio"}
    if len(content_bytes) > CONFIG_MAX_UPLOAD_BYTES:
        mb = CONFIG_MAX_UPLOAD_BYTES // (1024 * 1024)
        return 413, {"ok": False, "error": f"arquivo excede o limite de {mb} MB"}

    decoded_name = urllib.parse.unquote(str(raw_filename or "")).strip()
    base_name = Path(decoded_name.replace("\\", "/")).name.strip(" .")
    if not base_name:
        return 400, {"ok": False, "error": "nome de arquivo invalido"}

    # Remove caracteres perigosos/invalidos no Windows
    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", base_name)
    safe_name = re.sub(r"\s+", " ", safe_name).strip(" .")
    if not safe_name or len(safe_name) > 160:
        return 400, {"ok": False, "error": "nome de arquivo invalido apos saneamento"}

    # Verifica extensao bloqueada (ultima extensao e qualquer extensao dupla perigosa)
    suffixes = [s.lower() for s in Path(safe_name).suffixes]
    for sfx in suffixes:
        if sfx in BLOCKED_FILE_EXTENSIONS:
            return 400, {
                "ok": False,
                "error": f"tipo de arquivo bloqueado por seguranca ({sfx})",
            }

    stem = Path(safe_name).stem.upper()
    if stem in RESERVED_WIN_NAMES:
        safe_name = f"arquivo_{safe_name}"

    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    base_resolved = DOWNLOADS_DIR.resolve()
    dest = (base_resolved / safe_name).resolve()
    if dest.parent != base_resolved:
        return 400, {"ok": False, "error": "caminho de destino fora da pasta permitida"}

    # Evita sobrescrever arquivo existente
    counter = 1
    orig_stem = dest.stem
    orig_suffix = dest.suffix
    while dest.exists():
        dest = (base_resolved / f"{orig_stem}_{counter}{orig_suffix}").resolve()
        counter += 1
        if counter > 999:
            return 500, {"ok": False, "error": "muitos arquivos com o mesmo nome"}

    dest.write_bytes(content_bytes)
    win_system.record_history("enviar_arquivo", True, f"salvo {dest.name} ({len(content_bytes)} bytes)")
    return 200, {
        "ok": True,
        "command": "enviar_arquivo",
        "filename": dest.name,
        "size_bytes": len(content_bytes),
        "folder": str(base_resolved),
        "message": f"Arquivo salvo em Downloads\\Chulapito\\{dest.name} ({len(content_bytes)} bytes, nao aberto automaticamente)",
    }


def move_window_to_monitor_maximized(hwnd, target_monitor):
    """Move janela para o monitor escolhido e maximiza (sem forcar tela cheia, para links comuns)."""
    if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.1)
    wa = target_monitor["work_area"]
    w1 = min(1400, max(640, wa["width"] - 80))
    h1 = min(840, max(480, wa["height"] - 80))
    user32.SetWindowPos(hwnd, 0, wa["left"] + 40, wa["top"] + 40, w1, h1, SWP_NOZORDER | SWP_SHOWWINDOW)
    time.sleep(0.15)
    user32.SetWindowPos(hwnd, 0, wa["left"], wa["top"], wa["width"], wa["height"], SWP_NOZORDER | SWP_SHOWWINDOW)
    user32.ShowWindow(hwnd, SW_MAXIMIZE)
    focus_window_safely(hwnd)
    final_mon = get_window_monitor(hwnd)
    return {
        "monitor": final_mon["device"] if final_mon else "desconhecido",
        "monitor_resolution": final_mon["resolution"] if final_mon else "",
    }


def send_mouse_move(dx, dy):
    if not (isinstance(dx, int) and not isinstance(dx, bool) and isinstance(dy, int) and not isinstance(dy, bool)):
        raise ValueError("dx e dy devem ser inteiros")
    if dx == 0 and dy == 0:
        return
    inp = (INPUT * 1)()
    inp[0].type = INPUT_MOUSE
    inp[0].union.mi = MOUSEINPUT(
        dx=dx, dy=dy, mouseData=0, dwFlags=MOUSEEVENTF_MOVE, time=0, dwExtraInfo=0
    )
    sent = user32.SendInput(1, inp, ctypes.sizeof(INPUT))
    if sent != 1:
        err = ctypes.get_last_error()
        raise OSError(f"SendInput mouse move enviou {sent}/1 (WinError {err})")


def send_mouse_click(button):
    if button == "left":
        down_flag, up_flag = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
    elif button == "right":
        down_flag, up_flag = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    else:
        raise ValueError("botao de mouse invalido no config.json")
    inputs = (INPUT * 2)()
    inputs[0].type = INPUT_MOUSE
    inputs[0].union.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=down_flag, time=0, dwExtraInfo=0)
    inputs[1].type = INPUT_MOUSE
    inputs[1].union.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=up_flag, time=0, dwExtraInfo=0)
    sent = user32.SendInput(2, inputs, ctypes.sizeof(INPUT))
    if sent != 2:
        err = ctypes.get_last_error()
        raise OSError(f"SendInput mouse click enviou {sent}/2 (WinError {err})")


def send_mouse_scroll(delta):
    if not isinstance(delta, int) or isinstance(delta, bool) or not (-MAX_SCROLL_DELTA_CAP <= delta <= MAX_SCROLL_DELTA_CAP):
        raise ValueError("delta de rolagem invalido no config.json")
    inp = (INPUT * 1)()
    inp[0].type = INPUT_MOUSE
    inp[0].union.mi = MOUSEINPUT(
        dx=0,
        dy=0,
        mouseData=delta & 0xFFFFFFFF,
        dwFlags=MOUSEEVENTF_WHEEL,
        time=0,
        dwExtraInfo=0,
    )
    sent = user32.SendInput(1, inp, ctypes.sizeof(INPUT))
    if sent != 1:
        err = ctypes.get_last_error()
        raise OSError(f"SendInput rolagem enviou {sent}/1 (WinError {err})")


def validate_https_url(raw_url, allowed_domains=None):
    if not isinstance(raw_url, str):
        return None, "campo url obrigatorio e deve ser texto"
    url = raw_url.strip()
    if not url:
        return None, "campo url vazio"
    if len(url) > MAX_URL_LENGTH:
        return None, "url muito longa"
    if any(ord(ch) < 32 or ch.isspace() or ch == "\\" for ch in url):
        return None, "url invalida: contem espacos ou caracteres nao permitidos"

    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return None, "url malformada"

    if parsed.scheme.lower() != "https":
        return None, "url rejeitada: apenas esquema https e permitido"
    if parsed.username is not None or parsed.password is not None:
        return None, "url rejeitada: credenciais na URL nao sao permitidas"

    try:
        port = parsed.port
    except ValueError:
        return None, "url rejeitada: porta invalida"
    if port is not None and port != 443:
        return None, "url rejeitada: apenas porta padrao https (443) e permitida"

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return None, "url rejeitada: dominio ausente"

    netloc_lower = parsed.netloc.lower()
    if netloc_lower not in (hostname, f"{hostname}:443"):
        return None, "url rejeitada: host invalido"

    if allowed_domains is not None:
        allowed_set = {str(d).strip().lower() for d in allowed_domains if str(d).strip()}
        if hostname not in allowed_set:
            lista = ", ".join(sorted(allowed_set))
            return None, f"dominio nao permitido ({hostname}): aceitos apenas {lista}"

    return url, None


def open_url_in_chrome(url, new_window=False, profile_directory=None):
    if not BROWSER_PATH or not os.path.isabs(BROWSER_PATH) or not os.path.lexists(BROWSER_PATH):
        return False, f"navegador nao encontrado em {BROWSER_PATH}"
    argv = [BROWSER_PATH]
    if profile_directory:
        prof = str(profile_directory).strip()
        if not CHROME_PROFILE_PATTERN.match(prof):
            return False, "perfil do Chrome invalido no config.json"
        argv.append(f"--profile-directory={prof}")
    if new_window:
        argv.append("--new-window")
    argv.append(url)
    try:
        subprocess.Popen(argv, shell=False, stdin=subprocess.DEVNULL)
    except Exception as exc:
        return False, str(exc)
    return True, f"abri {url} no Chrome"


def _monitor_dict_from_handle(hmon):
    mi = MONITORINFOEXW()
    mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
    if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None
    dpix = wintypes.UINT(96)
    dpiy = wintypes.UINT(96)
    try:
        shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dpix), ctypes.byref(dpiy))
    except Exception:
        pass
    r = mi.rcMonitor
    w = mi.rcWork
    return {
        "device": mi.szDevice,
        "primary": bool(mi.dwFlags & MONITORINFOF_PRIMARY),
        "rect": {
            "left": int(r.left),
            "top": int(r.top),
            "right": int(r.right),
            "bottom": int(r.bottom),
            "width": int(r.right - r.left),
            "height": int(r.bottom - r.top),
        },
        "work_area": {
            "left": int(w.left),
            "top": int(w.top),
            "right": int(w.right),
            "bottom": int(w.bottom),
            "width": int(w.right - w.left),
            "height": int(w.bottom - w.top),
        },
        "resolution": f"{int(r.right - r.left)}x{int(r.bottom - r.top)}",
        "scale_pct": round(int(dpix.value) * 100 / 96),
    }


def get_monitors():
    monitors = []

    def _cb(hmon, _hdc, _lprect, _lparam):
        info = _monitor_dict_from_handle(hmon)
        if info:
            monitors.append(info)
        return True

    user32.EnumDisplayMonitors(0, None, MONITORENUMPROC(_cb), 0)
    return monitors


def get_secondary_monitor():
    monitors = get_monitors()
    for mon in monitors:
        if not mon["primary"]:
            return mon, monitors
    return None, monitors


def get_window_title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def get_window_monitor(hwnd):
    hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    if not hmon:
        return None
    return _monitor_dict_from_handle(hmon)


def is_window_fullscreen(hwnd):
    if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return False
    mon = get_window_monitor(hwnd)
    if not mon:
        return False
    r = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return False
    mr = mon["rect"]
    covers_monitor = (
        r.left <= mr["left"] + 2
        and r.top <= mr["top"] + 2
        and r.right >= mr["right"] - 2
        and r.bottom >= mr["bottom"] - 2
    )
    if not covers_monitor:
        return False
    style = user32.GetWindowLongW(hwnd, GWL_STYLE) & 0xFFFFFFFF
    has_caption = bool(style & WS_CAPTION)
    has_thickframe = bool(style & WS_THICKFRAME)
    # Em Chrome/Edge/UWP maximizados no Windows 11, WS_CAPTION e WS_THICKFRAME ficam ativos;
    # em tela cheia real (F11 ou player HTML5), ambos sao removidos.
    return not has_caption or not has_thickframe


def list_visible_windows_for_processes(proc_names):
    wanted = {p.lower() for p in proc_names}
    snap = snapshot_processes()
    pid_to_proc = {}
    for pname in wanted:
        for pid in snap.get(pname, set()):
            pid_to_proc[pid] = pname
    if not pid_to_proc:
        return {}

    found = {}

    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetWindow(hwnd, GW_OWNER):
            return True
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pname = pid_to_proc.get(int(pid.value))
        if not pname:
            return True
        title = get_window_title(hwnd)
        if not title:
            return True
        r = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        if (r.right - r.left) < 200 or (r.bottom - r.top) < 150:
            return True
        found[int(hwnd)] = {
            "hwnd": int(hwnd),
            "pid": int(pid.value),
            "process": pname,
            "title": title,
        }
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return found


def focus_window_safely(hwnd):
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.1)

    fg = user32.GetForegroundWindow()
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)

    attached_fg = False
    attached_target = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if target_tid and target_tid != cur_tid and target_tid != fg_tid:
            attached_target = bool(user32.AttachThreadInput(cur_tid, target_tid, True))
        user32.ShowWindow(hwnd, SW_SHOW)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached_target:
            user32.AttachThreadInput(cur_tid, target_tid, False)
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)

    time.sleep(0.08)
    if user32.GetForegroundWindow() == hwnd:
        return True

    # Fallback seguro sem pressionar teclas de menu (alterna topmost rapidamente).
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.08)
    return user32.GetForegroundWindow() == hwnd


def _is_youtube_video_url(url):
    try:
        parsed = urllib.parse.urlsplit(str(url or ""))
        host = (parsed.hostname or "").lower()
        path = (parsed.path or "").lower()
        if host == "youtu.be":
            return len(path.strip("/")) >= 6
        if host in YOUTUBE_HOSTS:
            if path.startswith("/watch"):
                qs = urllib.parse.parse_qs(parsed.query)
                return bool(qs.get("v"))
            return path.startswith(("/shorts/", "/live/", "/embed/"))
    except Exception:
        return False
    return False


def _is_youtube_window_title(title):
    return "youtube" in str(title or "").lower()


def _is_youtube_video_window_title(title):
    t = " ".join(str(title or "").strip().lower().split())
    if "youtube" not in t:
        return False
    non_video_titles = {
        "youtube",
        "youtube - google chrome",
        "youtube - microsoft edge",
        "youtube - brave",
        "youtube - opera",
        "nova guia",
        "new tab",
        "sem título",
        "sem titulo",
        "untitled",
        "carregando",
        "loading",
    }
    if t in non_video_titles:
        return False
    if t.startswith(("sem título", "sem titulo", "untitled", "https://www.youtube.com", "www.youtube.com")):
        return False
    return True


def move_window_to_secondary_and_fullscreen(hwnd, target_monitor, use_f11=True):
    warnings = []
    cur_mon = get_window_monitor(hwnd)

    # Se ja estiver em tela cheia no monitor secundario, apenas traz para frente.
    if is_window_fullscreen(hwnd) and cur_mon and cur_mon["device"] == target_monitor["device"]:
        focus_window_safely(hwnd)
        return {
            "monitor": cur_mon["device"],
            "monitor_resolution": cur_mon["resolution"],
            "on_secondary_monitor": not cur_mon["primary"],
            "fullscreen": True,
            "warnings": warnings,
        }

    # Se estiver em tela cheia em outro monitor, sai primeiro para mover com seguranca.
    if is_window_fullscreen(hwnd):
        focus_window_safely(hwnd)
        send_virtual_key(VK_F11)
        time.sleep(0.35)

    if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.12)

    wa = target_monitor["work_area"]
    w1 = min(1600, max(640, wa["width"] - 80))
    h1 = min(900, max(480, wa["height"] - 80))

    # Dois passos de SetWindowPos para lidar corretamente com mudanca de DPI entre monitores.
    user32.SetWindowPos(
        hwnd, 0, wa["left"] + 40, wa["top"] + 40, w1, h1, SWP_NOZORDER | SWP_SHOWWINDOW
    )
    time.sleep(0.18)
    user32.SetWindowPos(
        hwnd, 0, wa["left"], wa["top"], wa["width"], wa["height"], SWP_NOZORDER | SWP_SHOWWINDOW
    )
    user32.ShowWindow(hwnd, SW_MAXIMIZE)
    time.sleep(0.2)

    focused = focus_window_safely(hwnd)
    if use_f11:
        if not focused:
            warnings.append("janela movida mas o Windows nao liberou o foco imediato para enviar F11")
        else:
            time.sleep(0.15)
            if not is_window_fullscreen(hwnd):
                send_virtual_key(VK_F11)
                deadline = time.monotonic() + 1.6
                while time.monotonic() < deadline:
                    if is_window_fullscreen(hwnd):
                        break
                    time.sleep(0.15)

    final_mon = get_window_monitor(hwnd)
    final_fs = is_window_fullscreen(hwnd)
    if not final_mon or final_mon["device"] != target_monitor["device"]:
        warnings.append("nao foi possivel confirmar a janela no monitor secundario")
    if use_f11 and not final_fs:
        warnings.append("janela aberta e maximizada, mas nao confirmou tela cheia automatica (use o botao Tela cheia)")

    return {
        "monitor": final_mon["device"] if final_mon else "desconhecido",
        "monitor_resolution": final_mon["resolution"] if final_mon else "",
        "on_secondary_monitor": bool(final_mon and not final_mon["primary"]),
        "fullscreen": final_fs,
        "warnings": warnings,
    }


def _poll_fullscreen_state(hwnd, expected, timeout_seconds=0.9):
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if not user32.IsWindow(hwnd):
            return False
        if is_window_fullscreen(hwnd) == expected:
            return True
        time.sleep(0.1)
    return user32.IsWindow(hwnd) and (is_window_fullscreen(hwnd) == expected)


def _send_youtube_fullscreen_key_attempts(hwnd):
    """Tenta entrar em tela cheia do player do YouTube usando apenas F (e F6 apenas como ultimo recurso, sem clicar no video)."""
    # Tentativa 1: F direto com a janela em foco (sem mover foco com F6 para nao sair do documento).
    if focus_window_safely(hwnd):
        send_virtual_key(VK_F)
        if _poll_fullscreen_state(hwnd, True, 1.0):
            return True, "F"
    # Tentativa 2: aguarda o player HTML5 terminar de montar o listener JS e tenta F novamente.
    time.sleep(1.0)
    if user32.IsWindow(hwnd) and focus_window_safely(hwnd):
        send_virtual_key(VK_F)
        if _poll_fullscreen_state(hwnd, True, 1.0):
            return True, "F"
    # Tentativa 3 (ultimo recurso): F6 para trazer foco da barra de endereco para o documento + F.
    time.sleep(0.5)
    if user32.IsWindow(hwnd) and focus_window_safely(hwnd):
        send_virtual_key(VK_F6)
        time.sleep(0.15)
        send_virtual_key(VK_F)
        if _poll_fullscreen_state(hwnd, True, 1.0):
            return True, "F"
    return bool(user32.IsWindow(hwnd) and is_window_fullscreen(hwnd)), "F"


def request_video_player_fullscreen(hwnd, timeout_seconds=7.0):
    wait_limit = min(max(2.0, float(timeout_seconds)), 6.0)
    deadline = time.monotonic() + wait_limit
    while time.monotonic() < deadline:
        if not user32.IsWindow(hwnd):
            return False
        cur_title = get_window_title(hwnd)
        if _is_youtube_video_window_title(cur_title):
            break
        time.sleep(0.25)
    if not user32.IsWindow(hwnd):
        return False
    if is_window_fullscreen(hwnd):
        return True
    # Aguarda o player HTML5 do YouTube registrar o atalho F (o titulo muda antes do JS do player terminar).
    time.sleep(2.0)
    if is_window_fullscreen(hwnd):
        return True
    ok_fs, _ = _send_youtube_fullscreen_key_attempts(hwnd)
    return ok_fs


def wait_for_streaming_window(proc_names, before_hwnds, title_hints=None, timeout_seconds=9.0, allow_existing_match=False):
    hints = [h.lower() for h in (title_hints or []) if h]
    start = time.monotonic()
    deadline = start + timeout_seconds
    while time.monotonic() < deadline:
        current = list_visible_windows_for_processes(proc_names)
        new_wins = [w for h, w in current.items() if h not in before_hwnds]
        if new_wins:
            if hints:
                for w in new_wins:
                    if any(hint in w["title"].lower() for hint in hints):
                        return w
            # Se nao exige dica especifica ou ja passou 0.8s, retorna a janela nova encontrada.
            if not hints or (time.monotonic() - start) >= 0.8:
                return new_wins[0]
        elif allow_existing_match and hints and (time.monotonic() - start) >= 1.4:
            for w in current.values():
                if any(hint in w["title"].lower() for hint in hints):
                    return w
        time.sleep(0.25)

    # Tentativa final por titulo existente se o app reutilizou janela ja aberta.
    if allow_existing_match and hints:
        current = list_visible_windows_for_processes(proc_names)
        for w in current.values():
            if any(hint in w["title"].lower() for hint in hints):
                return w
    return None


def place_streaming_window(proc_names, before_hwnds, title_hints=None, allow_existing_match=False, use_f11=True):
    sec_mon, all_mons = get_secondary_monitor()
    win = wait_for_streaming_window(
        proc_names,
        before_hwnds,
        title_hints=title_hints,
        timeout_seconds=9.0,
        allow_existing_match=allow_existing_match,
    )
    if not win:
        return {
            "window_found": False,
            "on_secondary_monitor": False,
            "fullscreen": False,
            "warnings": ["app iniciado, mas a janela nao apareceu dentro do tempo limite para mover ao 2o monitor"],
        }

    # Pequena espera para o Chrome/Edge finalizar o frame inicial antes de mover/maximizar.
    time.sleep(0.35)
    if not sec_mon:
        cur_mon = get_window_monitor(win["hwnd"])
        return {
            "window_found": True,
            "window_title": win["title"],
            "monitor": cur_mon["device"] if cur_mon else "desconhecido",
            "monitor_resolution": cur_mon["resolution"] if cur_mon else "",
            "on_secondary_monitor": False,
            "fullscreen": is_window_fullscreen(win["hwnd"]),
            "warnings": [
                f"apenas {len(all_mons)} monitor ativo detectado no Windows; janela mantida no monitor principal"
            ],
        }

    placed = move_window_to_secondary_and_fullscreen(win["hwnd"], sec_mon, use_f11=use_f11)
    placed["window_found"] = True
    placed["window_hwnd"] = win["hwnd"]
    placed["window_title"] = get_window_title(win["hwnd"]) or win["title"]
    return placed


def detect_streaming_service_from_url(url):
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return None
    for svc_key, info in STREAMING_SERVICES.items():
        if host in info["domains"]:
            return svc_key
    return None


def _load_tracked_streaming_windows():
    if not STREAMING_STATE_PATH.exists():
        return {}
    try:
        data = json.loads(STREAMING_STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
    except Exception:
        return {}
    cleaned = {}
    for svc, entries in data.items():
        if svc not in STREAMING_SERVICES or not isinstance(entries, list):
            continue
        alive = []
        seen = set()
        for item in entries:
            if not isinstance(item, dict):
                continue
            hwnd = item.get("hwnd")
            surface = item.get("surface", "")
            if isinstance(hwnd, int) and hwnd not in seen and user32.IsWindow(hwnd):
                seen.add(hwnd)
                alive.append({"hwnd": hwnd, "surface": surface})
        if alive:
            cleaned[svc] = alive
    return cleaned


def _save_tracked_streaming_windows(state):
    try:
        STREAMING_STATE_PATH.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def register_streaming_window(service_key, hwnd, surface):
    if not service_key or service_key not in STREAMING_SERVICES or not hwnd:
        return
    with STREAMING_LOCK:
        state = _load_tracked_streaming_windows()
        entries = state.get(service_key, [])
        entries = [e for e in entries if e.get("hwnd") != int(hwnd)]
        entries.append({"hwnd": int(hwnd), "surface": surface})
        state[service_key] = entries
        _save_tracked_streaming_windows(state)


def _unregister_streaming_hwnds(hwnds_to_remove):
    if not hwnds_to_remove:
        return
    with STREAMING_LOCK:
        state = _load_tracked_streaming_windows()
        changed = False
        for svc in list(state.keys()):
            new_entries = [e for e in state[svc] if e.get("hwnd") not in hwnds_to_remove]
            if len(new_entries) != len(state[svc]):
                changed = True
                if new_entries:
                    state[svc] = new_entries
                else:
                    del state[svc]
        if changed:
            _save_tracked_streaming_windows(state)


def _title_has_work_guard(title_lower):
    return any(word in title_lower for word in WORK_TITLE_GUARD)


def _is_safe_store_pwa_window(win, keywords):
    title_lower = win["title"].lower()
    if not keywords:
        return False
    # Nao fecha janela normal do navegador Microsoft Edge (que termina com "microsoft edge").
    if title_lower.endswith("microsoft edge"):
        return False
    if _title_has_work_guard(title_lower):
        return False
    return any(kw in title_lower for kw in keywords)


def _is_safe_tracked_chrome_streaming_window(win, keywords):
    title_lower = win["title"].lower()
    if _title_has_work_guard(title_lower):
        return False
    if any(kw in title_lower for kw in keywords):
        return True
    # Tolera titulo transitorio de carregamento inicial apenas em janela criada pela ponte.
    return title_lower in ("sem título - google chrome", "sem titulo - google chrome", "untitled - google chrome")


def _count_other_visible_windows_for_pid(pid, excluded_hwnds):
    count = 0

    def _cb(hwnd, _lparam):
        nonlocal count
        if int(hwnd) in excluded_hwnds:
            return True
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, GW_OWNER):
            return True
        wpid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if int(wpid.value) == pid and get_window_title(hwnd):
            count += 1
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return count


def close_other_streamings(target_service, target_surface):
    """Fecha outros streamings abertos com seguranca (educado primeiro; nunca fecha Chrome inteiro ou abas do usuario)."""
    if target_service not in STREAMING_SERVICES:
        return {"fechados": [], "avisos": []}

    other_services = [svc for svc in STREAMING_SERVICES if svc != target_service]
    with STREAMING_LOCK:
        tracked = _load_tracked_streaming_windows()

    chrome_wins = list_visible_windows_for_processes(get_browser_process_names())
    edge_wins = list_visible_windows_for_processes({"msedge.exe"})

    # Mapa de hwnds rastreados criados pela ponte por servico/superficie
    tracked_chrome_by_hwnd = {}
    tracked_store_by_hwnd = {}
    for svc, entries in tracked.items():
        for item in entries:
            h = item["hwnd"]
            if item.get("surface") == "chrome":
                tracked_chrome_by_hwnd[h] = svc
            elif item.get("surface") == "store":
                tracked_store_by_hwnd[h] = svc

    candidates = []  # lista de dicts: {hwnd, pid, process, service, surface, label, title}
    candidate_hwnds = set()
    avisos = []

    # 1) Apps Store (Prime Video / Crunchyroll em msedge.exe PWA):
    # fecha outros servicos E a superficie oposta do mesmo servico (ex: abrir Prime no Chrome enquanto Prime Store esta aberto).
    services_to_close_store = list(other_services)
    if target_surface == "chrome" and STREAMING_SERVICES[target_service]["store_keywords"]:
        services_to_close_store.append(target_service)

    for hwnd, win in edge_wins.items():
        for svc in services_to_close_store:
            info = STREAMING_SERVICES[svc]
            if _is_safe_store_pwa_window(win, info["store_keywords"]) or tracked_store_by_hwnd.get(hwnd) == svc:
                if not _title_has_work_guard(win["title"].lower()) and not win["title"].lower().endswith("microsoft edge"):
                    if hwnd not in candidate_hwnds:
                        candidate_hwnds.add(hwnd)
                        candidates.append({
                            "hwnd": hwnd,
                            "pid": win["pid"],
                            "process": win["process"],
                            "service": svc,
                            "surface": "store",
                            "label": f"{info['label']} (Store app)",
                            "title": win["title"],
                        })
                break

    # 2) Janelas de streaming do Chrome:
    # fecha SOMENTE janelas criadas pela ponte (rastreadas) com titulo validado de streaming;
    # janelas do Chrome nao rastreadas nunca sao fechadas no chute (retornam aviso claro).
    services_to_close_chrome = list(other_services)
    if target_surface == "store":
        services_to_close_chrome.append(target_service)

    for hwnd, win in chrome_wins.items():
        tracked_svc = tracked_chrome_by_hwnd.get(hwnd)
        if tracked_svc in services_to_close_chrome:
            info = STREAMING_SERVICES[tracked_svc]
            if _is_safe_tracked_chrome_streaming_window(win, info["chrome_keywords"]):
                if hwnd not in candidate_hwnds:
                    candidate_hwnds.add(hwnd)
                    candidates.append({
                        "hwnd": hwnd,
                        "pid": win["pid"],
                        "process": win["process"],
                        "service": tracked_svc,
                        "surface": "chrome",
                        "label": f"{info['label']} (Chrome)",
                        "title": win["title"],
                    })
            else:
                avisos.append(
                    f"janela do Chrome '{win['title'][:60]}' mudou para outro site e foi mantida aberta por seguranca"
                )
            continue

        # Detecta janela do Chrome NAO criada pela ponte cujo titulo menciona outro streaming -> avisa sem fechar!
        title_lower = win["title"].lower()
        for svc in other_services:
            info = STREAMING_SERVICES[svc]
            if any(kw in title_lower for kw in info["chrome_keywords"]) and not _title_has_work_guard(title_lower):
                avisos.append(
                    f"{info['label']} no Chrome ('{win['title'][:60]}') nao foi fechado porque essa janela nao foi aberta pela ponte e pode conter outras abas suas"
                )
                break

    if not candidates:
        return {"fechados": [], "avisos": avisos}

    # Passo 1: Fechamento educado via WM_CLOSE apenas nos HWNDs exatos selecionados
    for cand in candidates:
        user32.PostMessageW(cand["hwnd"], WM_CLOSE, 0, 0)

    deadline = time.monotonic() + STREAMING_CLOSE_GRACE_SECONDS
    while time.monotonic() < deadline:
        if all((not user32.IsWindow(c["hwnd"]) or not user32.IsWindowVisible(c["hwnd"])) for c in candidates):
            break
        time.sleep(0.2)

    fechados = []
    closed_hwnds = set()
    survivors = []

    for cand in candidates:
        if not user32.IsWindow(cand["hwnd"]) or not user32.IsWindowVisible(cand["hwnd"]):
            fechados.append(cand["label"])
            closed_hwnds.add(cand["hwnd"])
        else:
            survivors.append(cand)

    # Passo 2: Somente se um app conhecido da Store (Prime Video / Crunchyroll) nao fechou educadamente,
    # forca o encerramento apenas se o PID nao tiver nenhuma outra janela visivel (protege Edge/outras janelas).
    if survivors:
        survivor_hwnds = {c["hwnd"] for c in survivors}
        own_pids = {os.getpid(), os.getppid()}
        for cand in survivors:
            if cand["surface"] != "store" or cand["process"].lower() == "chrome.exe":
                avisos.append(
                    f"{cand['label']} continuou aberto apos pedido educado e nao foi forcado para proteger o Chrome"
                )
                continue
            pid = cand["pid"]
            if pid in own_pids or cand["process"].lower() in PROTECTED_PROCESSES:
                avisos.append(f"{cand['label']} nao pode ser encerrado forcado por protecao de processo")
                continue
            other_visible = _count_other_visible_windows_for_pid(pid, survivor_hwnds)
            if other_visible > 0:
                avisos.append(
                    f"{cand['label']} nao fechou educadamente e compartilha processo com outra janela aberta; mantido sem forcar"
                )
                continue
            ok, err = force_terminate_pid(pid)
            if ok:
                time.sleep(0.35)
                if not user32.IsWindow(cand["hwnd"]) or not user32.IsWindowVisible(cand["hwnd"]):
                    fechados.append(f"{cand['label']} (forcado)")
                    closed_hwnds.add(cand["hwnd"])
                else:
                    avisos.append(f"{cand['label']} permaneceu aberto mesmo apos tentativa de encerramento")
            else:
                avisos.append(f"nao foi possivel encerrar {cand['label']} (WinError {err})")

    _unregister_streaming_hwnds(closed_hwnds)
    return {"fechados": fechados, "avisos": avisos}


def _format_streaming_message(service_label, base_msg, placed, fechados, warnings):
    if placed and placed.get("window_found") and placed.get("on_secondary_monitor") and placed.get("fullscreen"):
        parte_abrir = (
            f"Abri {service_label} no monitor {placed['monitor']} ({placed['monitor_resolution']}) em tela cheia"
        )
    elif placed and placed.get("window_found") and placed.get("monitor"):
        parte_abrir = f"Abri {service_label} no monitor {placed['monitor']}"
    else:
        parte_abrir = f"{base_msg}"

    parte_fechados = (
        f"Fechados: {', '.join(fechados)}" if fechados else "Nenhum outro streaming estava aberto"
    )
    msg = f"{parte_abrir} | {parte_fechados}"
    if warnings:
        msg += f" | Aviso: {'; '.join(warnings)}"
    return msg


def close_all_streamings():
    try:
        if "AMBIENT_DISPLAY" in globals():
            AMBIENT_DISPLAY.notify_activity_hide("streaming aberto")
    except Exception:
        pass
    """Fecha com seguranca todos os streamings abertos (YouTube da ponte, Prime Video e Crunchyroll)."""
    fechados = []
    avisos = []
    # Reutiliza close_other_streamings fechando todos os 3 servicos de streaming
    # fechando primeiro Store apps (Prime/Crunchy) e janelas rastreadas do Chrome (YouTube/Prime/Crunchy).
    with STREAMING_LOCK:
        tracked = _load_tracked_streaming_windows()
    chrome_wins = list_visible_windows_for_processes(get_browser_process_names())
    edge_wins = list_visible_windows_for_processes({"msedge.exe"})

    tracked_chrome_by_hwnd = {}
    tracked_store_by_hwnd = {}
    for svc, entries in tracked.items():
        for item in entries:
            h = item["hwnd"]
            if item.get("surface") == "chrome":
                tracked_chrome_by_hwnd[h] = svc
            elif item.get("surface") == "store":
                tracked_store_by_hwnd[h] = svc

    candidates = []
    candidate_hwnds = set()

    for hwnd, win in edge_wins.items():
        for svc, info in STREAMING_SERVICES.items():
            if _is_safe_store_pwa_window(win, info["store_keywords"]) or tracked_store_by_hwnd.get(hwnd) == svc:
                if not _title_has_work_guard(win["title"].lower()) and not win["title"].lower().endswith("microsoft edge"):
                    if hwnd not in candidate_hwnds:
                        candidate_hwnds.add(hwnd)
                        candidates.append({
                            "hwnd": hwnd, "pid": win["pid"], "process": win["process"],
                            "service": svc, "surface": "store", "label": f"{info['label']} (Store app)",
                        })
                break

    for hwnd, win in chrome_wins.items():
        tracked_svc = tracked_chrome_by_hwnd.get(hwnd)
        if tracked_svc in STREAMING_SERVICES:
            info = STREAMING_SERVICES[tracked_svc]
            if _is_safe_tracked_chrome_streaming_window(win, info["chrome_keywords"]):
                if hwnd not in candidate_hwnds:
                    candidate_hwnds.add(hwnd)
                    candidates.append({
                        "hwnd": hwnd, "pid": win["pid"], "process": win["process"],
                        "service": tracked_svc, "surface": "chrome", "label": f"{info['label']} (Chrome)",
                    })

    if not candidates:
        return {"fechados": [], "avisos": []}

    for cand in candidates:
        user32.PostMessageW(cand["hwnd"], WM_CLOSE, 0, 0)

    deadline = time.monotonic() + STREAMING_CLOSE_GRACE_SECONDS
    while time.monotonic() < deadline:
        if all((not user32.IsWindow(c["hwnd"]) or not user32.IsWindowVisible(c["hwnd"])) for c in candidates):
            break
        time.sleep(0.2)

    closed_hwnds = set()
    survivors = []
    for cand in candidates:
        if not user32.IsWindow(cand["hwnd"]) or not user32.IsWindowVisible(cand["hwnd"]):
            fechados.append(cand["label"])
            closed_hwnds.add(cand["hwnd"])
        else:
            survivors.append(cand)

    if survivors:
        survivor_hwnds = {c["hwnd"] for c in survivors}
        own_pids = {os.getpid(), os.getppid()}
        for cand in survivors:
            if cand["surface"] != "store" or cand["process"].lower() == "chrome.exe":
                avisos.append(f"{cand['label']} continuou aberto e nao foi forcado para proteger o Chrome")
                continue
            pid = cand["pid"]
            if pid in own_pids or cand["process"].lower() in PROTECTED_PROCESSES:
                continue
            if _count_other_visible_windows_for_pid(pid, survivor_hwnds) == 0:
                ok, _ = force_terminate_pid(pid)
                if ok:
                    time.sleep(0.35)
                    if not user32.IsWindow(cand["hwnd"]) or not user32.IsWindowVisible(cand["hwnd"]):
                        fechados.append(f"{cand['label']} (forcado)")
                        closed_hwnds.add(cand["hwnd"])

    _unregister_streaming_hwnds(closed_hwnds)
    return {"fechados": fechados, "avisos": avisos}


def capture_undo_snapshot():
    """Salva cena, brilho, volume e streaming ativos antes de trocar de cena."""
    global LAST_SCENE_UNDO
    vol = None
    try:
        vol = win_audio.get_audio_state()["percent"]
    except Exception:
        pass
    br = win_system.get_internal_brightness().get("value")
    active_stream = get_active_streaming_info()
    with SCENE_LOCK:
        LAST_SCENE_UNDO = {
            "scene": ACTIVE_SCENE,
            "volume": vol,
            "brightness": br,
            "streaming": active_stream.get("service") if active_stream else None,
            "keep_awake": win_system.is_keep_awake_active(),
        }


def get_active_streaming_info():
    """Informa qual streaming conhecido esta aberto no momento e em qual monitor."""
    with STREAMING_LOCK:
        tracked = _load_tracked_streaming_windows()
    edge_wins = list_visible_windows_for_processes({"msedge.exe"})
    for hwnd, win in edge_wins.items():
        for svc, info in STREAMING_SERVICES.items():
            if _is_safe_store_pwa_window(win, info["store_keywords"]):
                mon = get_window_monitor(hwnd)
                return {
                    "service": svc,
                    "label": info["label"],
                    "surface": "Store app",
                    "monitor": mon["device"] if mon else "desconhecido",
                    "fullscreen": is_window_fullscreen(hwnd),
                }
    chrome_wins = list_visible_windows_for_processes(get_browser_process_names())
    for svc, entries in tracked.items():
        for item in entries:
            if item.get("surface") == "chrome" and item["hwnd"] in chrome_wins:
                hwnd = item["hwnd"]
                mon = get_window_monitor(hwnd)
                return {
                    "service": svc,
                    "label": STREAMING_SERVICES[svc]["label"],
                    "surface": "Chrome",
                    "monitor": mon["device"] if mon else "desconhecido",
                    "fullscreen": is_window_fullscreen(hwnd),
                }
    return None


def get_sleep_timer_public_state():
    with SCENE_LOCK:
        if not SLEEP_TIMER_STATE["active"] or SLEEP_TIMER_STATE["ends_at"] is None:
            return {"active": False, "remaining_seconds": 0, "minutes": 0, "action": "suspender"}
        rem = max(0, int(SLEEP_TIMER_STATE["ends_at"] - time.time()))
        return {
            "active": True,
            "remaining_seconds": rem,
            "minutes": SLEEP_TIMER_STATE["minutes"],
            "action": SLEEP_TIMER_STATE["action"],
        }


def cancel_sleep_timer():
    with SCENE_LOCK:
        was_active = SLEEP_TIMER_STATE["active"]
        ev = SLEEP_TIMER_STATE["stop_event"]
        if ev:
            ev.set()
        SLEEP_TIMER_STATE["active"] = False
        SLEEP_TIMER_STATE["ends_at"] = None
        SLEEP_TIMER_STATE["stop_event"] = None
        SLEEP_TIMER_STATE["thread"] = None
        global ACTIVE_SCENE
        if ACTIVE_SCENE == "modo_dormir":
            ACTIVE_SCENE = "normal"
    # Cancela eventual shutdown pendente caso o timer ja estivesse nos segundos finais
    try:
        subprocess.Popen(["shutdown.exe", "/a"], shell=False, stdin=subprocess.DEVNULL)
    except Exception:
        pass
    return was_active


def _sleep_timer_worker(duration_seconds, final_action, stop_event):
    if duration_seconds > 60:
        if stop_event.wait(duration_seconds - 60):
            return
        ALERT_MANAGER.emit(
            "modo_dormir_iminente",
            f"Modo dormir vai executar ({final_action}) em 1 minuto",
        )
        if stop_event.wait(60):
            return
    else:
        ALERT_MANAGER.emit(
            "modo_dormir_iminente",
            f"Modo dormir vai executar ({final_action}) em {int(duration_seconds)}s",
        )
        if stop_event.wait(duration_seconds):
            return
    # Fim do timer: abaixa volume aos poucos, pausa midia, restaura brilho, limpa keep-awake e suspende/desliga
    win_audio.fade_volume_down(target_percent=0, steps=8, step_delay=0.4, cancel_event=stop_event)
    if stop_event.is_set():
        return
    win_system.pause_all_playing_media()
    try:
        MIRROR_MANAGER.stop(reason="modo_dormir")
    except Exception:
        pass
    win_system.restore_internal_brightness()
    win_system.set_keep_awake(False)
    with SCENE_LOCK:
        SLEEP_TIMER_STATE["active"] = False
        SLEEP_TIMER_STATE["ends_at"] = None
        global ACTIVE_SCENE
        ACTIVE_SCENE = "normal"
    if stop_event.is_set():
        return
    win_system.record_history("modo_dormir_fim", True, f"timer concluido: executando {final_action}")
    if final_action == "desligar":
        subprocess.Popen(["shutdown.exe", "/s", "/t", "15"], shell=False, stdin=subprocess.DEVNULL)
    else:
        win_system.suspend_windows()


def start_sleep_timer(minutes, final_action):
    cancel_sleep_timer()
    stop_event = threading.Event()
    duration_seconds = int(minutes) * 60
    ends_at = time.time() + duration_seconds
    t = threading.Thread(
        target=_sleep_timer_worker,
        args=(duration_seconds, final_action, stop_event),
        name="sleep-timer",
        daemon=True,
    )
    with SCENE_LOCK:
        SLEEP_TIMER_STATE["active"] = True
        SLEEP_TIMER_STATE["ends_at"] = ends_at
        SLEEP_TIMER_STATE["minutes"] = int(minutes)
        SLEEP_TIMER_STATE["action"] = final_action
        SLEEP_TIMER_STATE["stop_event"] = stop_event
        SLEEP_TIMER_STATE["thread"] = t
        global ACTIVE_SCENE
        ACTIVE_SCENE = "modo_dormir"
    t.start()
    return get_sleep_timer_public_state()


def get_foreground_app_summary():
    """Retorna somente processo em foco e monitor — sem titulo/conteudo sensivel de janela."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return {"process": "", "monitor": ""}
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    snap = snapshot_processes()
    proc = ""
    for pname, pids in snap.items():
        if int(pid.value) in pids:
            proc = pname
            break
    mon = get_window_monitor(hwnd)
    return {"process": proc, "monitor": mon["device"] if mon else ""}


def build_live_state():
    """Monta o payload protegido de GET /estado sem screenshots, sem arquivos e sem conteudo de janela."""
    try:
        audio = win_audio.get_audio_state()
    except Exception:
        audio = {"percent": None, "muted": None}
    br = win_system.get_internal_brightness()
    monitors_compact = [
        {
            "device": m["device"],
            "primary": m["primary"],
            "resolution": m["resolution"],
            "scale_pct": m["scale_pct"],
        }
        for m in get_monitors()
    ]
    with SCENE_LOCK:
        active_scene = ACTIVE_SCENE
        undo_info = dict(LAST_SCENE_UNDO) if LAST_SCENE_UNDO else None
    return {
        "ok": True,
        "cena_ativa": active_scene,
        "keep_awake": win_system.is_keep_awake_active(),
        "sleep_timer": get_sleep_timer_public_state(),
        "app_em_foco": get_foreground_app_summary(),
        "streaming_aberto": get_active_streaming_info(),
        "ultimo_streaming": LAST_STREAMING_SERVICE,
        "volume": audio,
        "midia": win_system.get_media_session(),
        "cpu_percent": win_system.get_cpu_percent(),
        "cpu_temp_c": win_system.get_cpu_temp_c(),
        "ram": win_system.get_ram_info(),
        "gpu": win_system.get_gpu_info(),
        "bateria": win_system.get_battery_info(),
        "brilho_interno": {
            "supported": bool(br.get("supported", False)),
            "percent": br.get("value"),
            "saved_percent": win_system.get_saved_brightness(),
        },
        "monitores": monitors_compact,
        "mouse_cursor": win_system.get_cursor_size(),
        "pode_desfazer": bool(undo_info),
        "cena_anterior": undo_info.get("scene") if undo_info else None,
        "presenca": get_presence_public_state(),
        "saude_resumo": _get_health_compact(),
        "audio_resumo": _get_audio_compact(),
        "baterias_baixas": _get_low_battery_alerts(),
        "convidados_ativos": GUEST_MANAGER.active_count(),
        "discord": bridge_features.get_discord_status(snapshot_processes(), COMMANDS),
        "downloads_ativos": DOWNLOAD_MANAGER.active_count(),
        "gravacao_ativa": CAPTURE_MANAGER.get_recording_status(),
        "espelho": MIRROR_MANAGER.get_compact_state(),
        "replay": REPLAY_MANAGER.get_status(),
        "phone_cam": {"ativo": PHONE_CAM_MANAGER.get_status(PORT).get("ativo", False)},
        "ps5": PS5_MANAGER.get_compact_state(),
        "ps5_monitor_hint": PS5_MANAGER.is_monitor_hint_active(),
        "aviso_monitor_ps5": ps5_bridge.PS5_MONITOR_HINT_MSG if PS5_MANAGER.is_monitor_hint_active() else "",
        "foco": FOCUS_MANAGER.get_compact_state(),
        "tela_viva": TELA_VIVA_STORE.get_compact_state(AMBIENT_DISPLAY.get_runtime_status()),
        "avisos_novos": ALERT_MANAGER.get_unread_count(),
        "ultimo_despertar": WAKE_MONITOR.get_latest_summary(),
        "rotina_iminente": ROUTINE_MANAGER.get_imminent_routine(),
        "sunshine_instalado": is_sunshine_installed(),
        "sunshine_rodando": is_sunshine_running(),
        "online_desde": SERVER_STARTED_AT,
        "uptime_segundos": int(time.monotonic() - SERVER_STARTED_MONO),
        "versao": APP_VERSION,
        "nome_notebook": onboarding.get_notebook_name(CONFIG),
        "onboarding_concluido": onboarding.is_onboarding_completed(CONFIG),
        "apps_habilitados": onboarding.get_enabled_apps(CONFIG),
        "servicos_cinema": onboarding.get_enabled_cinema_services(CONFIG),
        "atualizacao_disponivel": bool(BRIDGE_UPDATER.get_cached_summary().get("disponivel", False)),
        "atualizacao": BRIDGE_UPDATER.get_cached_summary(),
    }


SERVER_STARTED_AT = time.strftime("%Y-%m-%d %H:%M:%S")
SERVER_STARTED_MONO = time.monotonic()

PRESENCE_LOCK = threading.Lock()
PRESENCE_STATE = {
    "enabled": False,
    "tolerance_minutes": 5,
    "peer_hint": "MeuCelular",
    "status": "desativado",
    "away_since": None,
    "locked_for_away": False,
    "last_check": None,
    "last_detail": "Monitoramento desligado por padrao",
    "stop_event": None,
    "thread": None,
}
SENSITIVE_HISTORY_COMMANDS = frozenset({
    "enviar_texto", "digitar_texto", "clipboard_ler", "clipboard_escrever",
    "tela_viva_configurar", "tela_viva_item_salvar", "tela_viva_item_excluir",
    "convidado_criar", "convidado_revogar",
    "pareamento_criar", "pareamento_cancelar", "onboarding_salvar",
    "espelho_iniciar", "espelho_parar", "espelho_pausar", "espelho_retomar",
    "espelho_configurar", "espelho_ticket", "espelho_audio_alternar", "espelho_mover", "espelho_clicar",
    "espelho_arrastar", "espelho_rolar", "espelho_digitar", "espelho_tecla",
    "clipboard_imagem_limpar", "upload_pasta_marcada_definir", "upload_abrir_seguro", "desfazer_upload",
    "aba_viajante_enviar", "aba_viajante_ler", "resumir_tela_local",
    "phone_cam_iniciar", "phone_cam_parar", "replay_iniciar", "replay_salvar", "replay_parar",
    "gatilho_salvar", "ps5_configurar", "ps5_credencial_salvar", "ps5_credencial_remover", "ps5_acordar",
})


def is_sunshine_installed():
    return Path(r"C:\Program Files\Sunshine\sunshine.exe").exists() or bool(
        win_system.shutil.which("sunshine")
    )


def is_sunshine_running():
    snap = snapshot_processes()
    return bool(snap.get("sunshine.exe"))


def _get_health_full():
    gpu = win_system.get_gpu_info()
    cpu_pct = win_system.get_cpu_percent()
    cpu_temp = win_system.get_cpu_temp_c()
    ram = win_system.get_ram_info()
    bat = win_system.get_battery_health_info()
    disk = win_system.get_disk_health_info()
    with SCENE_LOCK:
        sc = ACTIVE_SCENE
    game_dir = bridge_features.detect_running_steam_game()
    in_game = (sc in ("modo_jogo", "modo_jogo_celular")) or bool(game_dir)
    HEALTH_TRACKER.record_sample(
        gpu_temp_c=gpu.get("temp_c") if isinstance(gpu, dict) and gpu.get("available") else None,
        cpu_temp_c=cpu_temp,
        in_game=in_game,
        game_name=game_dir or "",
    )
    rstats = win_system.get_bridge_restart_stats(7)
    return etapa4_features.build_health_report(
        battery=bat,
        disk=disk,
        gpu=gpu,
        cpu_percent=cpu_pct,
        cpu_temp_c=cpu_temp,
        ram=ram,
        peaks=HEALTH_TRACKER.snapshot(),
        online_desde=SERVER_STARTED_AT,
        uptime_segundos=int(time.monotonic() - SERVER_STARTED_MONO),
        reinicios_7d=rstats["reinicios_7d"],
        quedas_7d=rstats["quedas_7d"],
        ultimo_backup=win_system.get_backup_summary(),
    )


def _get_health_compact():
    rep = _get_health_full()
    return {
        "status_geral": rep["status_geral"],
        "resumo": rep["resumo"],
        "motivo_curto": rep["dicas"][0]["texto"] if rep["dicas"] and rep["status_geral"] != "tudo_certo" else "",
    }


def _presence_watcher_loop(stop_event):
    while not stop_event.is_set():
        st_cur = PRESENCE_TRACKER.get_public_state()
        if not st_cur["enabled"]:
            return
        with PRESENCE_LOCK:
            peer_hint = PRESENCE_STATE["peer_hint"]
        info = win_system.check_phone_home_presence(peer_hint=peer_hint)
        idle_s = win_system.get_idle_seconds()
        acts = PRESENCE_TRACKER.process_probe(info, idle_seconds=idle_s)
        if acts.get("arrived"):
            win_system.record_history("presenca_chegada", True, acts["arrived"])
        if acts.get("warn"):
            ALERT_MANAGER.emit("presenca_bloqueio_iminente", acts["warn"])
        if acts.get("lock"):
            _restore_brightness_if_dimmed()
            win_system.set_keep_awake(False)
            try:
                subprocess.Popen(
                    ["rundll32.exe", "user32.dll,LockWorkStation"],
                    shell=False,
                    stdin=subprocess.DEVNULL,
                )
                win_system.record_history(
                    "presenca_bloqueio", True, "celular ausente de forma confirmada; notebook bloqueado"
                )
            except Exception as exc:
                win_system.record_history("presenca_bloqueio", False, str(exc))
        if stop_event.wait(30.0):
            break


def get_presence_public_state():
    return PRESENCE_TRACKER.get_public_state()


def configure_presence(enabled, tolerance_minutes=None, peer_hint="MeuCelular"):
    ok, msg, st = PRESENCE_TRACKER.configure(enabled, tolerance_minutes=tolerance_minutes, peer_hint=peer_hint)
    if not ok:
        return False, msg, st
    with PRESENCE_LOCK:
        old_ev = PRESENCE_STATE["stop_event"]
        if old_ev:
            old_ev.set()
        PRESENCE_STATE["enabled"] = bool(enabled)
        PRESENCE_STATE["tolerance_minutes"] = int(st["tolerance_minutes"])
        PRESENCE_STATE["peer_hint"] = str(peer_hint or PRESENCE_STATE["peer_hint"] or "MeuCelular")
        if enabled:
            ev = threading.Event()
            PRESENCE_STATE["stop_event"] = ev
            t = threading.Thread(target=_presence_watcher_loop, args=(ev,), name="presence-watch", daemon=True)
            PRESENCE_STATE["thread"] = t
            t.start()
        else:
            PRESENCE_STATE["stop_event"] = None
            PRESENCE_STATE["thread"] = None
    return True, msg, st


def _friendly_app_name_for_hwnd(hwnd):
    try:
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        snap = snapshot_processes()
        for pname, pids in snap.items():
            if int(pid.value) in pids:
                return APP_FRIENDLY_NAMES.get(pname, pname.replace(".exe", ""))
    except Exception:
        pass
    return "Aplicativo pessoal"


def safe_history_summary(cmd_name, payload_res):
    if cmd_name == "audio_perfil_eq":
        return f"perfil EQ: {payload_res.get('perfil', '?')}" if payload_res.get("ok") else "falha ao trocar EQ"
    if cmd_name == "audio_eq_restaurar":
        return "backup original do EQ restaurado" if payload_res.get("ok") else "falha ao restaurar EQ"
    if cmd_name == "audio_contexto_configurar":
        return "som por contexto atualizado" if payload_res.get("ok") else "falha no som por contexto"
    if cmd_name == "audio_saida_definir":
        return f"saida: {payload_res.get('categoria', 'ok')}" if payload_res.get("ok") else "falha ao trocar saida"
    if cmd_name == "audio_app_volume":
        return f"volume app: {payload_res.get('app', '?')}" if payload_res.get("ok") else "falha no volume por app"
    if cmd_name == "microfone_mudo":
        if payload_res.get("ok") and payload_res.get("state_confirmed"):
            return "microfone mutado" if payload_res.get("mutado") else "microfone aberto"
        return "microfone indisponivel"
    if cmd_name == "convidado_criar":
        return f"convidado criado ({payload_res.get('minutos', '?')} min)" if payload_res.get("ok") else "falha ao criar convidado"
    if cmd_name == "convidado_revogar":
        return "convidado revogado" if payload_res.get("ok") else "falha ao revogar convidado"
    if cmd_name == "onboarding_salvar":
        return "configuracao inicial salva" if payload_res.get("ok") else "falha na configuracao inicial"
    if cmd_name == "pareamento_criar":
        return "codigo de conexao temporario gerado" if payload_res.get("ok") else "falha ao gerar codigo de conexao"
    if cmd_name == "pareamento_cancelar":
        return "codigo de conexao cancelado"
    if cmd_name == "rede_privada_configurar":
        return "rede privada ativada" if payload_res.get("ok") else "rede privada pendente"
    if cmd_name == "atualizar_ponte":
        return f"atualizacao v{payload_res.get('nova_versao', '?')}" if payload_res.get("ok") else "atualizacao nao aplicada"
    if cmd_name == "diagnostico_resolver":
        return "ajuste do diagnostico aplicado" if payload_res.get("ok") else "ajuste nao aplicado"
    if cmd_name == "espelho_iniciar":
        return "espelho iniciado" if payload_res.get("ok") else "espelho nao iniciado"
    if cmd_name == "espelho_parar":
        return "espelho encerrado"
    if cmd_name == "espelho_audio_alternar":
        return "audio do espelho atualizado"
    if cmd_name == "clipboard_imagem_limpar":
        return "clipboard limpo"
    if cmd_name == "aba_viajante_enviar":
        return "aba enviada ao PC" if payload_res.get("ok") else "aba recusada"
    if cmd_name == "aba_viajante_ler":
        return "aba ativa lida" if payload_res.get("ok") else "aba ativa indisponivel"
    if cmd_name == "resumir_tela_local":
        return "resumo local gerado" if payload_res.get("ok") else "resumo nao gerado"
    if cmd_name in ("phone_cam_iniciar", "phone_cam_parar"):
        return "camera/mic remoto atualizado"
    if cmd_name in ("replay_iniciar", "replay_salvar", "replay_parar"):
        return "buffer/clipe atualizado"
    if cmd_name in ("ps5_credencial_salvar", "ps5_credencial_remover", "ps5_configurar"):
        return "ajuste local do PS5"
    if cmd_name == "modo_ps5":
        return "modo PS5 ativado"
    if cmd_name == "modo_voltar_pc":
        return "voltou ao modo PC"
    if cmd_name.startswith("espelho_"):
        return "acao do espelho"
    if cmd_name in ("tela_viva_configurar", "tela_viva_item_salvar", "tela_viva_item_excluir"):
        return "tela viva atualizada" if payload_res.get("ok") else "falha ao atualizar tela viva"
    if cmd_name == "capturar_tela":
        if payload_res.get("needs_confirmation"):
            return "aguardando confirmacao de privacidade"
        if not payload_res.get("ok"):
            return "falha ao capturar tela"
        cap = payload_res.get("captura") or {}
        dest = payload_res.get("destino") or cap.get("destino") or "capturas"
        return f"capturar_tela [{dest}] ({cap.get('monitor_label') or 'ok'})"
    if cmd_name == "gravacao_iniciar":
        if payload_res.get("needs_confirmation"):
            return "aguardando confirmacao de privacidade"
        cap = payload_res.get("gravacao") or {}
        return f"{cmd_name} ({cap.get('monitor_label') or 'ok'})"
    if cmd_name == "download_iniciar":
        if payload_res.get("requires_override_confirm"):
            return "download bloqueado (extensao)"
        dl = payload_res.get("download") or {}
        return f"download ({dl.get('host') or 'ok'})"
    if cmd_name in SENSITIVE_HISTORY_COMMANDS:
        chars = payload_res.get("chars")
        return f"texto processado ({chars} chars)" if chars is not None else "texto processado"
    if cmd_name == "abrir_video_do_celular":
        if payload_res.get("ok"):
            modo = payload_res.get("modo_abertura") or "ok"
            svc = payload_res.get("servico") or "streaming"
            return f"{modo} ({svc})"
        return "recusado"
    if cmd_name in ("enviar_link", "abrir_video"):
        return f"link processado ({payload_res.get('streaming_aberto') or payload_res.get('monitor_solicitado') or 'ok'})"
    return payload_res.get("message") or payload_res.get("error") or ("ok" if payload_res.get("ok") else "erro")


def _restore_brightness_if_dimmed():
    saved = win_system.get_saved_brightness()
    cur = win_system.get_internal_brightness().get("value")
    if saved is not None and (cur is None or cur < saved):
        return win_system.restore_internal_brightness()
    return None


def toggle_fullscreen_foreground():
    hwnd = user32.GetForegroundWindow()
    class_buf = ctypes.create_unicode_buffer(128)
    fg_class = ""
    if hwnd:
        user32.GetClassNameW(hwnd, class_buf, 128)
        fg_class = class_buf.value

    # Se o foco caiu na area de trabalho ou barra de tarefas, traz o streaming ativo para frente.
    if (not hwnd or not user32.IsWindowVisible(hwnd) or fg_class in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW")):
        fallback_hwnd = None
        for svc_key in reversed(list(ACTIVE_STREAMING_WINDOWS.keys())):
            for cand in ACTIVE_STREAMING_WINDOWS.get(svc_key, []):
                ch = cand.get("hwnd")
                if ch and user32.IsWindow(ch) and user32.IsWindowVisible(ch):
                    fallback_hwnd = ch
                    break
            if fallback_hwnd:
                break
        if fallback_hwnd:
            focus_window_safely(fallback_hwnd)
            hwnd = fallback_hwnd

    if not hwnd or not user32.IsWindowVisible(hwnd):
        return 400, {"ok": False, "error": "nenhuma janela visivel em foco para alternar tela cheia"}

    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    snap = snapshot_processes()
    proc_name = "desconhecido"
    for pname, pids in snap.items():
        if int(pid.value) in pids:
            proc_name = pname
            break

    title = get_window_title(hwnd)
    was_fs = is_window_fullscreen(hwnd)
    mon = get_window_monitor(hwnd)

    is_yt = proc_name in STREAMING_BROWSERS and _is_youtube_window_title(title)
    if is_yt:
        if not was_fs:
            if _is_youtube_video_window_title(title):
                now_fs, method_used = _send_youtube_fullscreen_key_attempts(hwnd)
                changed = now_fs != was_fs
                msg = (
                    "YouTube entrou em tela cheia pelo atalho F."
                    if changed
                    else "Enviei a tecla F ao YouTube, mas o player nao entrou em tela cheia (confira se ha um video aberto)."
                )
            else:
                method_used = "F11"
                send_virtual_key(VK_F11)
                changed = _poll_fullscreen_state(hwnd, True, 0.8)
                now_fs = is_window_fullscreen(hwnd)
                msg = (
                    "Janela do YouTube em tela cheia (F11). Ao abrir um video, toque de novo para tela cheia do player."
                    if changed
                    else "Enviei F11 ao YouTube, mas a janela nao mudou de estado."
                )
        else:
            # Saindo da tela cheia do YouTube: F primeiro (nao pausa o video), depois Esc, depois F11 se for tela cheia do navegador.
            method_used = "F"
            send_virtual_key(VK_F)
            if _poll_fullscreen_state(hwnd, False, 0.6):
                now_fs = False
            else:
                method_used = "Esc"
                send_virtual_key(VK_ESCAPE)
                if _poll_fullscreen_state(hwnd, False, 0.5):
                    now_fs = False
                else:
                    method_used = "F11"
                    send_virtual_key(VK_F11)
                    now_fs = not _poll_fullscreen_state(hwnd, False, 0.6)
            changed = now_fs != was_fs
            msg = (
                f"Saiu da tela cheia do YouTube ({method_used})."
                if changed
                else "Tentei sair da tela cheia do YouTube, mas a janela continuou em tela cheia."
            )
    else:
        # Em Prime Video / Crunchyroll (apps Edge PWA) e outros navegadores, F11 alterna tela cheia;
        # se F11 nao alterar o estado, tenta F como fallback seguro.
        method_used = "F11"
        send_virtual_key(VK_F11)
        now_fs = was_fs
        deadline = time.monotonic() + 0.8
        while time.monotonic() < deadline:
            now_fs = is_window_fullscreen(hwnd)
            if now_fs != was_fs:
                break
            time.sleep(0.1)

        if now_fs == was_fs and proc_name in STREAMING_BROWSERS:
            method_used = "F"
            send_virtual_key(VK_F)
            deadline = time.monotonic() + 0.7
            while time.monotonic() < deadline:
                now_fs = is_window_fullscreen(hwnd)
                if now_fs != was_fs:
                    break
                time.sleep(0.1)

        changed = now_fs != was_fs
        estado = "em tela cheia" if now_fs else "fora da tela cheia"
        msg = (
            f"tela cheia alternada ({method_used}) em {proc_name}: agora {estado}"
            if changed
            else f"enviei {method_used} para {proc_name}, mas o estado visual continuou {estado}"
        )

    return 200, {
        "ok": True,
        "command": "tela_cheia_alternar",
        "process": proc_name,
        "window_title": title,
        "monitor": mon["device"] if mon else "desconhecido",
        "method": method_used,
        "was_fullscreen": was_fs,
        "is_fullscreen": now_fs,
        "changed": changed,
        "message": msg,
    }


def open_configured_path(name, raw_target):
    if not isinstance(raw_target, str) or not raw_target.strip():
        return False, "target vazio no config.json", ""
    target = os.path.expandvars(raw_target.strip())
    if not os.path.isabs(target) or not os.path.lexists(target):
        return False, "executavel nao encontrado", target
    try:
        os.startfile(target)  # Windows only
    except Exception as exc:
        return False, str(exc), target
    return True, f"abri {target}", target


def snapshot_processes():
    """Retorna {nome_minusculo: set(pids)} de processos ativos no Windows."""
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE or not snap:
        raise OSError(f"CreateToolhelp32Snapshot falhou (WinError {ctypes.get_last_error()})")
    proc_map = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                exe = entry.szExeFile.lower()
                proc_map.setdefault(exe, set()).add(int(entry.th32ProcessID))
                if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snap)
    return proc_map


def send_wm_close_to_pids(target_pids):
    """Envia WM_CLOSE para todas as janelas pertencentes aos PIDs alvo."""
    if not target_pids:
        return 0
    sent_count = 0

    def _callback(hwnd, _lparam):
        nonlocal sent_count
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in target_pids:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            sent_count += 1
        return True

    user32.EnumWindows(WNDENUMPROC(_callback), 0)
    return sent_count


def force_terminate_pid(pid):
    handle = kernel32.OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, False, pid)
    if not handle:
        return False, ctypes.get_last_error()
    try:
        ok = bool(kernel32.TerminateProcess(handle, 1))
        if not ok:
            return False, ctypes.get_last_error()
        kernel32.WaitForSingleObject(handle, 1500)
        return True, 0
    finally:
        kernel32.CloseHandle(handle)


def find_running_work_apps_for(process_names):
    """Retorna nomes amigaveis dos apps da lista que estao abertos agora (sem vazar titulos)."""
    if not process_names:
        return []
    own_pids = {os.getpid(), os.getppid()}
    snap = snapshot_processes()
    label_by_proc = {}
    for item in CLOSABLE_APPS:
        if isinstance(item, dict):
            p = str(item.get("process", "")).strip().lower()
            lbl = str(item.get("label", p)).strip() or p
            if p and p not in PROTECTED_PROCESSES:
                label_by_proc[p] = lbl
    found = []
    seen = set()
    for entry in process_names:
        low = str(entry or "").strip().lower()
        if low in PROTECTED_PROCESSES or low not in label_by_proc or low in seen:
            continue
        if snap.get(low, set()) - own_pids:
            seen.add(low)
            found.append(label_by_proc[low])
    return found


def close_allowed_apps(only_processes=None):
    """Fecha apenas apps da lista fechada closable_apps (ou subconjunto): educadamente primeiro, forcando apos espera."""
    own_pids = {os.getpid(), os.getppid()}
    only_set = None
    if only_processes is not None:
        only_set = {str(p).strip().lower() for p in only_processes if str(p).strip()}
    valid_entries = []
    erros = []

    for item in CLOSABLE_APPS:
        if not isinstance(item, dict):
            continue
        proc_name = str(item.get("process", "")).strip()
        label = str(item.get("label", proc_name)).strip() or proc_name
        proc_lower = proc_name.lower()
        if not proc_lower:
            continue
        if only_set is not None and proc_lower not in only_set:
            continue
        if proc_lower in PROTECTED_PROCESSES:
            erros.append(f"{label} ({proc_name}) ignorado por protecao de seguranca")
            continue
        valid_entries.append((label, proc_name, proc_lower))

    initial_snap = snapshot_processes()
    nao_abertos = []
    ativos = []  # lista de (label, proc_name, proc_lower, pids)

    for label, proc_name, proc_lower in valid_entries:
        pids = initial_snap.get(proc_lower, set()) - own_pids
        if not pids:
            nao_abertos.append(f"{label} ({proc_name})")
        else:
            ativos.append((label, proc_name, proc_lower, pids))

    fechados_educadamente = []
    fechados_forcadamente = []

    if ativos:
        all_target_pids = set()
        for _, _, _, pids in ativos:
            all_target_pids.update(pids)

        # 1) Pedido educado de fechamento das janelas (WM_CLOSE)
        send_wm_close_to_pids(all_target_pids)

        # Aguarda encerramento educado ate o limite configurado
        deadline = time.monotonic() + max(1.0, CLOSE_GRACE_SECONDS)
        remaining_by_proc = {}
        while True:
            cur_snap = snapshot_processes()
            remaining_by_proc = {}
            any_alive = False
            for _, _, proc_lower, _ in ativos:
                alive_pids = cur_snap.get(proc_lower, set()) - own_pids
                if alive_pids:
                    remaining_by_proc[proc_lower] = alive_pids
                    any_alive = True
            if not any_alive or time.monotonic() >= deadline:
                break
            time.sleep(0.25)

        # 2) Classifica quem fechou educadamente e forca apenas quem continuou aberto
        forced_candidates = []
        for label, proc_name, proc_lower, _ in ativos:
            alive_pids = remaining_by_proc.get(proc_lower, set())
            if not alive_pids:
                fechados_educadamente.append(f"{label} ({proc_name})")
            else:
                forced_candidates.append((label, proc_name, proc_lower, alive_pids))

        if forced_candidates:
            for label, proc_name, proc_lower, alive_pids in forced_candidates:
                # Reconfirma que cada PID ainda pertence ao mesmo processo permitido
                fresh_snap = snapshot_processes()
                confirmed_pids = (fresh_snap.get(proc_lower, set()) & alive_pids) - own_pids
                for pid in confirmed_pids:
                    ok, err = force_terminate_pid(pid)
                    if not ok and err not in (0, 87):  # 87 = ja encerrou
                        erros.append(f"falha ao encerrar {label} (PID {pid}, WinError {err})")

            time.sleep(0.4)
            after_snap = snapshot_processes()
            for label, proc_name, proc_lower, _ in forced_candidates:
                still_alive = after_snap.get(proc_lower, set()) - own_pids
                if not still_alive:
                    fechados_forcadamente.append(f"{label} ({proc_name})")
                else:
                    erros.append(f"{label} ({proc_name}) continuou aberto ({len(still_alive)} processo(s))")

    return {
        "fechados": fechados_educadamente + fechados_forcadamente,
        "fechados_educadamente": fechados_educadamente,
        "fechados_forcadamente": fechados_forcadamente,
        "nao_abertos": nao_abertos,
        "erros": erros,
    }


# --- APPS ABERTOS (GET /apps) E FECHAMENTO SEGURO POR ID TEMPORARIO ---

APPS_LOCK = threading.Lock()
OPEN_WINDOW_TOKENS = {}  # temp_id -> {hwnd, hwnd_pid, real_pid, process, nome, titulo, created_at}
OPEN_WINDOW_TOKEN_TTL = 300.0

# Processos que NUNCA podem ser fechados pela pagina Apps (sistema, ponte, Tailscale, Antigravity, Sunshine, Acer).
PROTECTED_APP_WINDOW_PROCESSES = frozenset({
    "system",
    "registry",
    "memory compression",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "winlogon.exe",
    "services.exe",
    "lsass.exe",
    "lsaiso.exe",
    "svchost.exe",
    "dwm.exe",
    "explorer.exe",
    "sihost.exe",
    "taskhostw.exe",
    "runtimebroker.exe",
    "fontdrvhost.exe",
    "conhost.exe",
    "audiodg.exe",
    "spoolsv.exe",
    "searchindexer.exe",
    "searchhost.exe",
    "textinputhost.exe",
    "securityhealthservice.exe",
    "securityhealthsystray.exe",
    "msmpeng.exe",
    "ctfmon.exe",
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    "systemsettings.exe",
    "lockapp.exe",
    "taskmgr.exe",
    "applicationframehost.exe",
    # A propria ponte e Python
    "python.exe",
    "pythonw.exe",
    "python3.exe",
    "python3.14.exe",
    "py.exe",
    "uv.exe",
    # Tailscale
    "tailscale.exe",
    "tailscaled.exe",
    "tailscale-ipn.exe",
    # Antigravity
    "agy.exe",
    "antigravity.exe",
    # Sunshine e servicos Acer
    "sunshine.exe",
    "acercentralservice.exe",
    "aceragentservice.exe",
    "acersystemcentralservice.exe",
    "acerhardwareservice.exe",
})

# Apps que podem conter trabalho nao salvo — o painel pede confirmacao antes de fechar.
POSSIBLE_WORK_PROCESSES = frozenset({
    "code.exe",
    "winword.exe",
    "excel.exe",
    "powerpnt.exe",
    "olk.exe",
    "outlook.exe",
    "notepad.exe",
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "windowsterminal.exe",
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
    "ms-teams.exe",
    "figma.exe",
    "obsidian.exe",
    "notion.exe",
    "devenv.exe",
    "idea64.exe",
    "pycharm64.exe",
    "photoshop.exe",
    "acrobat.exe",
    "soffice.bin",
    "onenote.exe",
})

# Apps onde nao forcamos TerminateProcess se WM_CLOSE ficar pendente (evita perder trabalho ou fechar outras abas).
NO_FORCE_KILL_APP_PROCESSES = frozenset({
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "code.exe",
    "winword.exe",
    "excel.exe",
    "powerpnt.exe",
    "olk.exe",
    "outlook.exe",
    "notepad.exe",
    "devenv.exe",
    "windowsterminal.exe",
})

SHELL_SKIP_CLASSES = frozenset({
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "ForegroundStaging",
    "Windows.UI.Core.CoreWindow",
    "EdgeUiInputTopWndClass",
    "ApplicationManager_DesktopShellWindow",
})

APP_FRIENDLY_NAMES = {
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "code.exe": "Visual Studio Code",
    "discord.exe": "Discord",
    "steam.exe": "Steam",
    "steamwebhelper.exe": "Steam",
    "spotify.exe": "Spotify",
    "nitrosense.exe": "NitroSense",
    "notepad.exe": "Bloco de Notas",
    "calculatorapp.exe": "Calculadora",
    "mspaint.exe": "Paint",
    "winword.exe": "Microsoft Word",
    "excel.exe": "Microsoft Excel",
    "powerpnt.exe": "Microsoft PowerPoint",
    "olk.exe": "Microsoft Outlook",
    "outlook.exe": "Microsoft Outlook",
    "ms-teams.exe": "Microsoft Teams",
    "windowsterminal.exe": "Terminal do Windows",
    "powershell.exe": "PowerShell",
    "explorer.exe": "Explorador de Arquivos",
    "antigravity.exe": "Antigravity",
    "agy.exe": "Antigravity",
    "tailscale-ipn.exe": "Tailscale",
    "sunshine.exe": "Sunshine",
    "systemsettings.exe": "Configuracoes",
    "taskmgr.exe": "Gerenciador de Tarefas",
}


def _snapshot_process_details():
    """Retorna ({pid: exe_lower}, {pid: parent_pid})."""
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE or not snap:
        raise OSError(f"CreateToolhelp32Snapshot falhou (WinError {ctypes.get_last_error()})")
    pid_to_exe = {}
    pid_to_ppid = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                pid = int(entry.th32ProcessID)
                pid_to_exe[pid] = entry.szExeFile.lower()
                pid_to_ppid[pid] = int(entry.th32ParentProcessID)
                if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snap)
    return pid_to_exe, pid_to_ppid


def _get_bridge_ancestor_pids(pid_to_ppid):
    """Retorna o PID da propria ponte e todos os seus ancestrais para protecao absoluta."""
    protected = {os.getpid()}
    cur = os.getpid()
    for _ in range(16):
        ppid = pid_to_ppid.get(cur)
        if not ppid or ppid in protected:
            break
        protected.add(ppid)
        cur = ppid
    return protected


def _get_window_class(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    n = user32.GetClassNameW(hwnd, buf, 128)
    return buf.value if n > 0 else ""


def _is_window_cloaked(hwnd):
    cloaked = wintypes.DWORD(0)
    hr = dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
    )
    return hr == 0 and bool(cloaked.value)


def _resolve_uwp_child_pid(hwnd, host_pid):
    """Para janelas ApplicationFrameHost.exe, descobre o PID real do app UWP filho."""
    found_pid = None

    def _child_cb(chwnd, _lparam):
        nonlocal found_pid
        cpid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(chwnd, ctypes.byref(cpid))
        if int(cpid.value) and int(cpid.value) != host_pid:
            found_pid = int(cpid.value)
            return False
        return True

    user32.EnumChildWindows(hwnd, WNDENUMPROC(_child_cb), 0)
    return found_pid


def _summarize_title(raw_title, max_len=85):
    clean = " ".join(str(raw_title or "").split())
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 3].rstrip() + "..."


def _friendly_app_name(proc_lower, title):
    tl = (title or "").lower()
    if proc_lower == "msedge.exe":
        if "prime video" in tl:
            return "Prime Video"
        if "crunchyroll" in tl:
            return "Crunchyroll"
    if proc_lower in APP_FRIENDLY_NAMES:
        return APP_FRIENDLY_NAMES[proc_lower]
    stem = proc_lower[:-4] if proc_lower.endswith(".exe") else proc_lower
    return stem.replace("_", " ").replace("-", " ").title() or proc_lower


def _is_window_protected(real_pid, proc_lower, title, bridge_pids):
    if real_pid in bridge_pids:
        return True, "Processo da ponte"
    if proc_lower in PROTECTED_APP_WINDOW_PROCESSES:
        if proc_lower in ("agy.exe", "antigravity.exe"):
            return True, "Antigravity"
        if "tailscale" in proc_lower:
            return True, "Tailscale"
        if "sunshine" in proc_lower:
            return True, "Sunshine"
        if "python" in proc_lower or proc_lower in ("py.exe", "uv.exe"):
            return True, "Python / Ponte"
        return True, "Sistema Windows"
    tl = (title or "").lower()
    if "antigravity" in tl or "chulapitopcbridge" in tl:
        return True, "Antigravity / Ponte"
    return False, ""


def _is_possible_work_app(proc_lower, title, hwnd):
    tl = (title or "").lower()
    if proc_lower == "msedge.exe" and ("prime video" in tl or "crunchyroll" in tl):
        return False
    tracked = _load_tracked_streaming_windows()
    tracked_hwnds = {int(v.get("hwnd", 0)) for v in tracked.values() if isinstance(v, dict)}
    if int(hwnd) in tracked_hwnds:
        return False
    return proc_lower in POSSIBLE_WORK_PROCESSES


def list_open_apps_for_api():
    """Enumera janelas abertas visiveis e gera IDs temporarios opacos somente para apps fechaveis."""
    pid_to_exe, pid_to_ppid = _snapshot_process_details()
    bridge_pids = _get_bridge_ancestor_pids(pid_to_ppid)
    now = time.monotonic()
    items = []
    new_tokens = {}

    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetWindow(hwnd, GW_OWNER):
            return True
        exstyle = user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
        if (exstyle & WS_EX_TOOLWINDOW) and not (exstyle & WS_EX_APPWINDOW):
            return True
        cls = _get_window_class(hwnd)
        if cls in SHELL_SKIP_CLASSES:
            return True
        if _is_window_cloaked(hwnd):
            return True
        title = get_window_title(hwnd).strip()
        if not title:
            return True
        minimized = bool(user32.IsIconic(hwnd))
        if not minimized:
            r = RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(r)):
                if (r.right - r.left) < 120 or (r.bottom - r.top) < 80:
                    return True

        pid_dw = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_dw))
        hwnd_pid = int(pid_dw.value)
        hwnd_proc = pid_to_exe.get(hwnd_pid, "")
        if not hwnd_proc:
            return True

        real_pid = hwnd_pid
        real_proc = hwnd_proc
        if hwnd_proc == "applicationframehost.exe":
            child_pid = _resolve_uwp_child_pid(hwnd, hwnd_pid)
            if not child_pid:
                return True
            real_pid = child_pid
            real_proc = pid_to_exe.get(child_pid, "applicationframehost.exe")

        mon = get_window_monitor(hwnd)
        mon_label = (
            ("Principal" if mon["primary"] else "2o monitor")
            if mon
            else "Desconhecido"
        )
        mon_dev = mon["device"] if mon else ""

        protected, reason = _is_window_protected(real_pid, real_proc, title, bridge_pids)
        nome = _friendly_app_name(real_proc, title)
        short_title = _summarize_title(title, 85)
        work_flag = False if protected else _is_possible_work_app(real_proc, title, hwnd)

        temp_id = None
        if not protected:
            temp_id = "w_" + secrets.token_urlsafe(9)
            new_tokens[temp_id] = {
                "hwnd": int(hwnd),
                "hwnd_pid": hwnd_pid,
                "real_pid": real_pid,
                "process": real_proc,
                "nome": nome,
                "titulo": short_title,
                "created_at": now,
            }

        items.append({
            "id": temp_id,
            "nome": nome,
            "processo": real_proc,
            "titulo": short_title,
            "monitor": mon_label,
            "monitor_device": mon_dev,
            "minimizado": minimized,
            "protegido": protected,
            "motivo_protecao": reason,
            "trabalho_possivel": work_flag,
        })
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)

    items.sort(key=lambda x: (1 if x["protegido"] else 0, x["nome"].lower(), x["titulo"].lower()))

    with APPS_LOCK:
        # Limpa tokens expirados e incorpora os novos (mantem tokens recentes validos durante a sessao)
        expired = [k for k, v in OPEN_WINDOW_TOKENS.items() if (now - v["created_at"]) > OPEN_WINDOW_TOKEN_TTL]
        for k in expired:
            OPEN_WINDOW_TOKENS.pop(k, None)
        OPEN_WINDOW_TOKENS.update(new_tokens)
        if len(OPEN_WINDOW_TOKENS) > 200:
            oldest = sorted(OPEN_WINDOW_TOKENS.items(), key=lambda kv: kv[1]["created_at"])[:-200]
            for k, _ in oldest:
                OPEN_WINDOW_TOKENS.pop(k, None)

    return {
        "ok": True,
        "apps": items,
        "total": len(items),
        "fechaveis": sum(1 for x in items if not x["protegido"]),
        "protegidos": sum(1 for x in items if x["protegido"]),
    }


def get_open_app_names_only(limit=12):
    """Retorna somente nomes amigaveis de apps visiveis, sem ler titulos de janela."""
    skip_procs = frozenset({
        "lockapp.exe",
        "logonui.exe",
        "textinputhost.exe",
        "shellexperiencehost.exe",
        "searchhost.exe",
        "startmenuexperiencehost.exe",
        "applicationframehost.exe",
        "python.exe",
        "pythonw.exe",
    })
    pid_to_exe, _ = _snapshot_process_details()
    names = []
    seen = set()

    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetWindow(hwnd, GW_OWNER):
            return True
        exstyle = user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
        if (exstyle & WS_EX_TOOLWINDOW) and not (exstyle & WS_EX_APPWINDOW):
            return True
        cls = _get_window_class(hwnd)
        if cls in SHELL_SKIP_CLASSES or _is_window_cloaked(hwnd):
            return True
        if not bool(user32.IsIconic(hwnd)):
            r = RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(r)):
                if (r.right - r.left) < 120 or (r.bottom - r.top) < 80:
                    return True
        pid_dw = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_dw))
        real_pid = int(pid_dw.value)
        real_proc = pid_to_exe.get(real_pid, "")
        if real_proc == "applicationframehost.exe":
            child_pid = _resolve_uwp_child_pid(hwnd, real_pid)
            if child_pid:
                real_proc = pid_to_exe.get(child_pid, "")
        if not real_proc or real_proc in skip_procs:
            return True
        friendly = _friendly_app_name(real_proc, "")
        low = friendly.lower()
        if friendly and low not in seen:
            seen.add(low)
            names.append(friendly)
        return True

    cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(cb_type(_cb), 0)
    names.sort(key=lambda s: s.lower())
    return names[:limit]


SAFE_REOPEN_BY_PROCESS = {
    "chrome.exe": "abrir_chrome",
    "code.exe": "abrir_vscode",
    "spotify.exe": "abrir_spotify",
    "discord.exe": "abrir_discord",
    "steam.exe": "abrir_steam",
    "nitrosense.exe": "abrir_nitrosense",
    "agy.exe": "abrir_antigravity",
}


def close_window_by_temp_id(temp_id):
    """Fecha janela pelo ID temporario gerado por GET /apps: educadamente primeiro, sem tocar em protegidos."""
    if not isinstance(temp_id, str) or not temp_id.strip():
        return 400, {"ok": False, "error": "id temporario obrigatorio", "command": "fechar_janela"}
    key = temp_id.strip()
    now = time.monotonic()

    with APPS_LOCK:
        entry = OPEN_WINDOW_TOKENS.get(key)
        if not entry or (now - entry["created_at"]) > OPEN_WINDOW_TOKEN_TTL:
            OPEN_WINDOW_TOKENS.pop(key, None)
            return 404, {
                "ok": False,
                "error": "identificador temporario expirado ou invalido; atualize a lista de apps abertos",
                "command": "fechar_janela",
            }

    hwnd = entry["hwnd"]
    if not user32.IsWindow(hwnd):
        with APPS_LOCK:
            OPEN_WINDOW_TOKENS.pop(key, None)
        return 200, {
            "ok": True,
            "command": "fechar_janela",
            "fechado": True,
            "metodo": "ja_fechado",
            "nome": entry["nome"],
            "message": f"{entry['nome']} ja estava fechado",
        }

    # Reconfirma PID/processo ao vivo para impedir reuso de HWND ou fechamento de protegido.
    pid_dw = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_dw))
    live_hwnd_pid = int(pid_dw.value)
    if live_hwnd_pid != entry["hwnd_pid"]:
        with APPS_LOCK:
            OPEN_WINDOW_TOKENS.pop(key, None)
        return 409, {
            "ok": False,
            "error": "a janela mudou desde a ultima leitura; atualize a lista de apps",
            "command": "fechar_janela",
        }

    pid_to_exe, pid_to_ppid = _snapshot_process_details()
    bridge_pids = _get_bridge_ancestor_pids(pid_to_ppid)
    live_real_pid = entry["real_pid"]
    live_proc = pid_to_exe.get(live_real_pid, entry["process"])
    live_title = get_window_title(hwnd) or entry["titulo"]
    protected, reason = _is_window_protected(live_real_pid, live_proc, live_title, bridge_pids)
    if protected:
        with APPS_LOCK:
            OPEN_WINDOW_TOKENS.pop(key, None)
        return 403, {
            "ok": False,
            "error": f"app protegido nao pode ser fechado ({reason})",
            "command": "fechar_janela",
        }

    # 1) Fechamento educado (WM_CLOSE)
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    deadline = time.monotonic() + min(5.0, max(2.5, CLOSE_GRACE_SECONDS))
    while time.monotonic() < deadline:
        if not user32.IsWindow(hwnd):
            break
        time.sleep(0.2)

    if not user32.IsWindow(hwnd):
        with APPS_LOCK:
            OPEN_WINDOW_TOKENS.pop(key, None)
        _unregister_streaming_hwnds({hwnd})
        reopen_cmd = SAFE_REOPEN_BY_PROCESS.get(str(live_proc or "").lower())
        if reopen_cmd not in COMMANDS:
            reopen_cmd = None
        return 200, {
            "ok": True,
            "command": "fechar_janela",
            "fechado": True,
            "metodo": "educado",
            "nome": entry["nome"],
            "titulo": entry["titulo"],
            "reopen_command": reopen_cmd,
            "message": f"Fechei {entry['nome']} ({entry['titulo']}) educadamente",
        }

    # 2) Se continuou aberto: so forca se for janela unica de app nao-trabalho/nao-navegador
    other_wins = _count_other_visible_windows_for_pid(live_real_pid, {hwnd})
    tl = live_title.lower()
    is_store_stream = live_proc == "msedge.exe" and ("prime video" in tl or "crunchyroll" in tl)
    can_force = (
        other_wins == 0
        and (is_store_stream or live_proc not in NO_FORCE_KILL_APP_PROCESSES)
        and live_real_pid not in bridge_pids
        and live_proc not in PROTECTED_APP_WINDOW_PROCESSES
    )
    if can_force:
        ok_kill, err_code = force_terminate_pid(live_real_pid)
        time.sleep(0.35)
        if not user32.IsWindow(hwnd):
            with APPS_LOCK:
                OPEN_WINDOW_TOKENS.pop(key, None)
            _unregister_streaming_hwnds({hwnd})
            reopen_cmd = SAFE_REOPEN_BY_PROCESS.get(str(live_proc or "").lower())
            if reopen_cmd not in COMMANDS:
                reopen_cmd = None
            return 200, {
                "ok": True,
                "command": "fechar_janela",
                "fechado": True,
                "metodo": "forcado",
                "nome": entry["nome"],
                "reopen_command": reopen_cmd,
                "titulo": entry["titulo"],
                "message": f"Fechei {entry['nome']} apos espera educada",
            }
        return 500, {
            "ok": False,
            "command": "fechar_janela",
            "fechado": False,
            "error": f"nao foi possivel encerrar {entry['nome']} (WinError {err_code})",
        }

    return 200, {
        "ok": True,
        "command": "fechar_janela",
        "fechado": False,
        "metodo": "educado_pendente",
        "nome": entry["nome"],
        "titulo": entry["titulo"],
        "message": (
            f"Pedido educado de fechamento enviado para {entry['nome']}, mas a janela continuou aberta "
            "(pode haver dialogo de salvar alteracoes ou outras janelas do mesmo app)."
        ),
    }


def open_store_app(aumid):
    if not isinstance(aumid, str) or not AUMID_PATTERN.match(aumid.strip()):
        return False, "aumid invalido no config.json"
    clean_aumid = aumid.strip()
    if not EXPLORER_PATH or not os.path.isabs(EXPLORER_PATH) or not os.path.lexists(EXPLORER_PATH):
        return False, f"explorer.exe nao encontrado em {EXPLORER_PATH}"
    try:
        subprocess.Popen(
            [EXPLORER_PATH, f"shell:AppsFolder\\{clean_aumid}"],
            shell=False,
            stdin=subprocess.DEVNULL,
        )
    except Exception as exc:
        return False, str(exc)
    return True, f"abri app da Microsoft Store ({clean_aumid})"


def open_named_command(cmd_name):
    spec = COMMANDS.get(cmd_name)
    if not isinstance(spec, dict):
        return False, f"comando {cmd_name} nao encontrado em config.json"
    if spec.get("action") == "open_path":
        ok, msg, _ = open_configured_path(cmd_name, spec.get("target", ""))
        return ok, msg
    if spec.get("action") == "open_store_app":
        return open_store_app(spec.get("aumid", ""))
    if spec.get("action") == "open_url":
        valid_url, err = validate_https_url(spec.get("url", ""))
        if err:
            return False, err
        return open_url_in_chrome(valid_url)
    return False, f"acao de {cmd_name} nao suportada em lote"


def _apply_youtube_timestamp(url, seconds):
    """Adiciona ou substitui o tempo em um link direto de video do YouTube."""
    return youtube_search.apply_youtube_timestamp(url, seconds)


def _format_video_position(seconds):
    if seconds is None:
        return "posicao nao informada"
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hora" if hours == 1 else f"{hours} horas")
    if minutes:
        parts.append(f"{minutes} minuto" if minutes == 1 else f"{minutes} minutos")
    if seconds or not parts:
        parts.append(f"{seconds} segundo" if seconds == 1 else f"{seconds} segundos")
    return " e ".join(parts)


def run_command(name, payload_data=None):
    global ACTIVE_SCENE, LAST_STREAMING_SERVICE, CONFIG, COMMANDS, BROWSER_PATH, CLOSABLE_APPS
    payload_data = payload_data or {}
    spec = COMMANDS.get(name)
    if not isinstance(spec, dict):
        return 404, {"ok": False, "error": "comando nao permitido", "command": name}

    action = spec.get("action")

    if action == "status":
        return 200, {"ok": True, "command": name, "message": "notebook ligado e ponte respondendo"}

    if action == "open_path":
        ok, msg, target = open_configured_path(name, spec.get("target", ""))
        if not ok:
            res = {"ok": False, "error": msg, "command": name}
            if target:
                res["target"] = target
            return 500, res
        return 200, {"ok": True, "command": name, "message": msg}

    if action == "open_store_app":
        aumid = spec.get("aumid", "")
        secondary_fs = bool(spec.get("secondary_fullscreen", False))
        streaming_svc = spec.get("streaming_service")
        proc_names = spec.get("window_processes", ["msedge.exe"])
        title_hints = spec.get("window_title_hints", [])

        close_info = {"fechados": [], "avisos": []}
        if streaming_svc:
            close_info = close_other_streamings(streaming_svc, target_surface="store")

        before_hwnds = (
            set(list_visible_windows_for_processes(proc_names).keys()) if secondary_fs else set()
        )
        ok, msg = open_store_app(aumid)
        if not ok:
            return 500, {"ok": False, "error": msg, "command": name}
        res = {"ok": True, "command": name, "aumid": str(aumid).strip(), "message": msg}
        all_warnings = list(close_info["avisos"])
        placed = None
        if secondary_fs:
            placed = place_streaming_window(
                proc_names, before_hwnds, title_hints=title_hints, allow_existing_match=True
            )
            all_warnings.extend(placed.get("warnings", []))
            res.update(placed)
            if streaming_svc and placed.get("window_hwnd"):
                register_streaming_window(streaming_svc, placed["window_hwnd"], surface="store")
        if streaming_svc:
            LAST_STREAMING_SERVICE = streaming_svc
            svc_label = STREAMING_SERVICES[streaming_svc]["label"]
            res["streaming_aberto"] = svc_label
            res["streamings_fechados"] = close_info["fechados"]
            res["warnings"] = all_warnings
            res["message"] = _format_streaming_message(
                svc_label, msg, placed, close_info["fechados"], all_warnings
            )
        elif placed and all_warnings:
            res["warnings"] = all_warnings
            res["message"] = f"{msg} | aviso: {'; '.join(all_warnings)}"
        return 200, res

    if action == "open_url":
        valid_url, err = validate_https_url(spec.get("url", ""))
        if err:
            return 500, {"ok": False, "error": f"url invalida no config.json: {err}", "command": name}
        secondary_fs = bool(spec.get("secondary_fullscreen", False))
        streaming_svc = spec.get("streaming_service") or detect_streaming_service_from_url(valid_url)

        close_info = {"fechados": [], "avisos": []}
        if streaming_svc:
            close_info = close_other_streamings(streaming_svc, target_surface="chrome")

        before_hwnds = (
            set(list_visible_windows_for_processes(get_browser_process_names()).keys()) if secondary_fs else set()
        )
        ok, msg = open_url_in_chrome(valid_url, new_window=secondary_fs)
        if not ok:
            return 500, {"ok": False, "error": msg, "command": name, "url": valid_url}
        res = {"ok": True, "command": name, "url": valid_url, "message": msg}
        all_warnings = list(close_info["avisos"])
        placed = None
        if secondary_fs:
            use_f11 = streaming_svc != "youtube"
            placed = place_streaming_window(
                get_browser_process_names(),
                before_hwnds,
                title_hints=spec.get("window_title_hints", []),
                allow_existing_match=False,
                use_f11=use_f11,
            )
            all_warnings.extend(placed.get("warnings", []))
            if streaming_svc == "youtube" and _is_youtube_video_url(valid_url) and placed.get("window_hwnd"):
                player_fs = request_video_player_fullscreen(placed["window_hwnd"])
                placed["fullscreen"] = bool(player_fs)
                res["player_fullscreen_requested"] = bool(player_fs)
                if not player_fs:
                    all_warnings.append("video aberto no 2o monitor, mas o player nao entrou em tela cheia pelo atalho F")
            res.update(placed)
            if streaming_svc and placed.get("window_hwnd"):
                register_streaming_window(streaming_svc, placed["window_hwnd"], surface="chrome")
        if streaming_svc:
            LAST_STREAMING_SERVICE = streaming_svc
            svc_label = STREAMING_SERVICES[streaming_svc]["label"]
            res["streaming_aberto"] = svc_label
            res["streamings_fechados"] = close_info["fechados"]
            res["warnings"] = all_warnings
            res["message"] = _format_streaming_message(
                svc_label, msg, placed, close_info["fechados"], all_warnings
            )
        elif placed and all_warnings:
            res["warnings"] = all_warnings
            res["message"] = f"{msg} | aviso: {'; '.join(all_warnings)}"
        return 200, res

    if action == "open_allowed_url":
        allowed_domains = spec.get("allowed_domains", [])
        valid_url, err = validate_https_url(payload_data.get("url"), allowed_domains=allowed_domains)
        if err:
            return 400, {"ok": False, "error": err, "command": name}
        secondary_fs = bool(spec.get("secondary_fullscreen", True))
        streaming_svc = detect_streaming_service_from_url(valid_url)

        close_info = {"fechados": [], "avisos": []}
        if streaming_svc:
            close_info = close_other_streamings(streaming_svc, target_surface="chrome")

        before_hwnds = (
            set(list_visible_windows_for_processes(get_browser_process_names()).keys()) if secondary_fs else set()
        )
        ok, msg = open_url_in_chrome(valid_url, new_window=secondary_fs)
        if not ok:
            return 500, {"ok": False, "error": msg, "command": name, "url": valid_url}
        res = {"ok": True, "command": name, "url": valid_url, "message": msg}
        all_warnings = list(close_info["avisos"])
        placed = None
        if secondary_fs:
            is_yt_video = streaming_svc == "youtube" and _is_youtube_video_url(valid_url)
            use_f11 = streaming_svc != "youtube"
            placed = place_streaming_window(
                get_browser_process_names(), before_hwnds, allow_existing_match=False, use_f11=use_f11
            )
            all_warnings.extend(placed.get("warnings", []))
            if is_yt_video and placed.get("window_hwnd"):
                player_fs = request_video_player_fullscreen(placed["window_hwnd"])
                placed["fullscreen"] = bool(player_fs)
                res["player_fullscreen_requested"] = bool(player_fs)
                if not player_fs:
                    all_warnings.append("video aberto no 2o monitor, mas o player nao entrou em tela cheia pelo atalho F")
            res.update(placed)
            if streaming_svc and placed.get("window_hwnd"):
                register_streaming_window(streaming_svc, placed["window_hwnd"], surface="chrome")
        if streaming_svc:
            LAST_STREAMING_SERVICE = streaming_svc
            svc_label = STREAMING_SERVICES[streaming_svc]["label"]
            res["streaming_aberto"] = svc_label
            res["streamings_fechados"] = close_info["fechados"]
            res["warnings"] = all_warnings
            res["message"] = _format_streaming_message(
                svc_label, msg, placed, close_info["fechados"], all_warnings
            )
        elif placed and all_warnings:
            res["warnings"] = all_warnings
            res["message"] = f"{msg} | aviso: {'; '.join(all_warnings)}"
        return 200, res

    if action == "abrir_video_do_celular":
        allowed_keys = {"command", "servico", "titulo", "canal", "posicao_segundos", "url"}
        extra = set(payload_data.keys()) - allowed_keys
        if extra:
            return 400, {
                "ok": False,
                "error": f"campos nao permitidos em {name}: {', '.join(sorted(extra))}",
                "command": name,
            }

        allowed_domains = spec.get(
            "allowed_domains",
            [
                "youtube.com",
                "www.youtube.com",
                "m.youtube.com",
                "youtu.be",
                "primevideo.com",
                "www.primevideo.com",
                "crunchyroll.com",
                "www.crunchyroll.com",
            ],
        )
        max_title = int(spec.get("max_title_chars", 200))
        max_channel = int(spec.get("max_channel_chars", 120))
        max_pos = int(spec.get("max_position_seconds", 86400))

        # 1) Validar servico (quando informado)
        raw_servico = payload_data.get("servico")
        servico = None
        if raw_servico is not None:
            if not isinstance(raw_servico, str) or raw_servico.strip().lower() not in STREAMING_SERVICES:
                return 400, {
                    "ok": False,
                    "error": "servico invalido: use youtube, prime_video ou crunchyroll",
                    "command": name,
                }
            servico = raw_servico.strip().lower()

        # 2) Validar titulo e canal (tipos, caracteres de controle e tamanho)
        raw_titulo = payload_data.get("titulo")
        titulo = ""
        if raw_titulo is not None:
            if not isinstance(raw_titulo, str):
                return 400, {"ok": False, "error": "campo titulo deve ser texto", "command": name}
            if any(ord(c) < 32 and c not in ("\t", " ") for c in raw_titulo):
                return 400, {"ok": False, "error": "campo titulo contem caracteres invalidos", "command": name}
            titulo = " ".join(raw_titulo.split())
            if len(titulo) > max_title:
                return 400, {
                    "ok": False,
                    "error": f"titulo excede o limite de {max_title} caracteres",
                    "command": name,
                }

        raw_canal = payload_data.get("canal")
        canal = ""
        if raw_canal is not None:
            if not isinstance(raw_canal, str):
                return 400, {"ok": False, "error": "campo canal deve ser texto", "command": name}
            if any(ord(c) < 32 and c not in ("\t", " ") for c in raw_canal):
                return 400, {"ok": False, "error": "campo canal contem caracteres invalidos", "command": name}
            canal = " ".join(raw_canal.split())
            if len(canal) > max_channel:
                return 400, {
                    "ok": False,
                    "error": f"canal excede o limite de {max_channel} caracteres",
                    "command": name,
                }

        # 3) Validar posicao_segundos (inteiro >= 0, nunca booleano)
        raw_pos = payload_data.get("posicao_segundos")
        posicao = None
        if raw_pos is not None:
            if not isinstance(raw_pos, int) or isinstance(raw_pos, bool) or raw_pos < 0 or raw_pos > max_pos:
                return 400, {
                    "ok": False,
                    "error": f"posicao_segundos deve ser inteiro entre 0 e {max_pos}",
                    "command": name,
                }
            posicao = raw_pos

        # 4) Validar url (se informada)
        raw_url = payload_data.get("url")
        valid_url = None
        if raw_url is not None and raw_url != "":
            if not isinstance(raw_url, str):
                return 400, {"ok": False, "error": "campo url deve ser texto https://", "command": name}
            valid_url, err = validate_https_url(raw_url, allowed_domains=allowed_domains)
            if err:
                return 400, {"ok": False, "error": err, "command": name}

        if not valid_url and not titulo:
            return 400, {
                "ok": False,
                "error": "informe uma url permitida ou o titulo do video",
                "command": name,
            }

        # 5) Resolver modo_abertura (link_exato, video resolvido ou busca de fallback)
        posicao_usada = None
        video_resolvido = None
        estado_busca = None
        if valid_url:
            detected_svc = detect_streaming_service_from_url(valid_url)
            if not detected_svc:
                return 400, {"ok": False, "error": "dominio da url nao corresponde a um streaming permitido", "command": name}
            if servico and servico != detected_svc:
                return 400, {
                    "ok": False,
                    "error": f"servico informado ({servico}) nao combina com o dominio da url ({detected_svc})",
                    "command": name,
                }
            target_svc = detected_svc
            modo_abertura = "link_exato"
            final_url = valid_url
            if posicao is not None:
                if target_svc == "youtube":
                    final_url, applied = _apply_youtube_timestamp(valid_url, posicao)
                    if applied:
                        posicao_usada = posicao
                        posicao_status = f"aplicada no link ({_format_video_position(posicao)})"
                    else:
                        posicao_status = "ignorada (link do YouTube sem rota de video direta para parametro de tempo)"
                else:
                    posicao_status = f"ignorada ({STREAMING_SERVICES[target_svc]['label']} nao suporta parametro de tempo por link)"
            else:
                posicao_usada = youtube_search.youtube_timestamp_seconds(valid_url) if target_svc == "youtube" else None
                posicao_status = (
                    f"mantida do link ({_format_video_position(posicao_usada)})"
                    if posicao_usada is not None
                    else "nao informada"
                )
        else:
            if not servico:
                return 400, {
                    "ok": False,
                    "error": "campo servico obrigatorio quando nao ha url (youtube, prime_video ou crunchyroll)",
                    "command": name,
                }
            target_svc = servico
            termo = f"{titulo} {canal}".strip() if canal else titulo
            if target_svc == "youtube":
                video_resolvido, estado_busca = youtube_search.resolve_youtube_video(titulo, canal)
                if video_resolvido:
                    final_url = youtube_search.build_video_url(video_resolvido["video_id"], posicao)
                    modo_abertura = "video_resolvido"
                    posicao_usada = posicao
                    posicao_status = (
                        f"aplicada no link ({_format_video_position(posicao)})"
                        if posicao is not None
                        else "nao informada"
                    )
                else:
                    modo_abertura = "busca_fallback"
                    final_url = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": termo})
                    posicao_status = (
                        f"nao aplicada na busca ({_format_video_position(posicao)})"
                        if posicao is not None
                        else "nao informada"
                    )
            elif target_svc == "prime_video":
                modo_abertura = "busca"
                final_url = "https://www.primevideo.com/search?" + urllib.parse.urlencode({"phrase": termo})
            else:
                modo_abertura = "busca"
                final_url = "https://www.crunchyroll.com/search?" + urllib.parse.urlencode({"q": termo})
            if target_svc != "youtube":
                if posicao is not None:
                    posicao_status = (
                        f"nao aplicada na busca ({_format_video_position(posicao)}; escolha o video)"
                    )
                else:
                    posicao_status = "nao informada"

        # 6) Fechar streamings anteriores (sem tocar em abas de trabalho) e abrir no 2o monitor em tela cheia
        close_info = close_all_streamings()
        before_hwnds = set(list_visible_windows_for_processes(get_browser_process_names()).keys())
        ok, msg = open_url_in_chrome(final_url, new_window=True)
        if not ok:
            return 500, {"ok": False, "error": msg, "command": name, "servico": target_svc}

        use_f11 = target_svc != "youtube"
        placed = place_streaming_window(
            get_browser_process_names(), before_hwnds, allow_existing_match=False, use_f11=use_f11
        )
        all_warnings = list(close_info["avisos"]) + list(placed.get("warnings", []))
        if placed.get("window_hwnd"):
            register_streaming_window(target_svc, placed["window_hwnd"], surface="chrome")
        player_fullscreen_requested = False
        if modo_abertura in ("link_exato", "video_resolvido") and target_svc == "youtube" and placed.get("window_hwnd"):
            player_fullscreen_requested = request_video_player_fullscreen(placed["window_hwnd"])
            placed["fullscreen"] = bool(player_fullscreen_requested)
            if not player_fullscreen_requested:
                all_warnings.append("nao foi possivel confirmar tela cheia do player do YouTube pelo atalho F")
        LAST_STREAMING_SERVICE = target_svc

        svc_label = STREAMING_SERVICES[target_svc]["label"]
        fechados = close_info["fechados"]
        monitor_txt = (
            "segundo monitor"
            if placed.get("on_secondary_monitor")
            else f"monitor {placed.get('monitor') or 'principal'}"
        )
        tela_txt = "em tela cheia" if placed.get("fullscreen") else "maximizado (tela cheia nao confirmada)"
        if modo_abertura in ("link_exato", "video_resolvido"):
            if posicao_usada is not None and posicao_usada > 0:
                mensagem = (
                    f"Video aberto no {monitor_txt} ({svc_label}), "
                    f"a partir de {_format_video_position(posicao_usada)}, {tela_txt}."
                )
            elif posicao_usada == 0:
                mensagem = f"Video aberto no {monitor_txt} ({svc_label}), do inicio, {tela_txt}."
            else:
                mensagem = f"Video aberto no {monitor_txt} ({svc_label}), {tela_txt}."
                if posicao is not None:
                    mensagem += (
                        f" O tempo informado nao foi aplicado porque o {svc_label} nao suporta tempo pelo link."
                    )
            if video_resolvido:
                titulo_canal = video_resolvido["title"] + (
                    f" — {video_resolvido['channel']}" if video_resolvido["channel"] else ""
                )
                if video_resolvido["uncertain"]:
                    mensagem += f" Havia resultados parecidos; abri o mais provavel: {titulo_canal}."
                else:
                    mensagem += f" Video: {titulo_canal}."
        elif modo_abertura == "busca_fallback":
            motivo = (
                "a consulta ao YouTube demorou ou falhou"
                if estado_busca == "indisponivel"
                else "nao encontrei o video exato"
            )
            mensagem = (
                f"Como {motivo}, abri a busca do {svc_label} no {monitor_txt}, "
                f"{tela_txt}, para voce escolher."
            )
        else:
            mensagem = f"Busca do {svc_label} aberta no {monitor_txt}, {tela_txt}, para voce escolher o video."
        if fechados:
            mensagem += f" Streaming anterior fechado: {', '.join(fechados)}."
        if all_warnings:
            mensagem += f" Aviso: {'; '.join(all_warnings)}."

        res = {
            "ok": True,
            "command": name,
            "modo_abertura": modo_abertura,
            "servico": target_svc,
            "streaming_aberto": svc_label,
            "titulo_recebido": titulo or None,
            "canal_recebido": canal or None,
            "titulo_aberto": video_resolvido["title"] if video_resolvido else None,
            "canal_aberto": video_resolvido["channel"] if video_resolvido else None,
            "posicao_recebida": posicao,
            "posicao_usada": posicao_usada,
            "posicao_status": posicao_status,
            "streamings_fechados": fechados,
            "player_fullscreen_requested": player_fullscreen_requested,
            "warnings": all_warnings,
            "message": mensagem,
        }
        res.update(placed)
        return 200, res

    if action == "toggle_fullscreen":
        return toggle_fullscreen_foreground()

    if action == "send_key":
        vk_code = spec.get("vk")
        try:
            send_virtual_key(vk_code)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        return 200, {"ok": True, "command": name, "message": f"tecla enviada ({name})"}

    if action == "send_key_combo":
        vk_codes = spec.get("vks")
        try:
            send_virtual_key_combo(vk_codes)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        return 200, {"ok": True, "command": name, "message": f"atalho enviado ({name})"}

    if action == "mouse_tamanho_definir":
        extra_keys = set(payload_data.keys()) - {"command", "tamanho"}
        if extra_keys:
            return 400, {
                "ok": False,
                "error": f"campos nao permitidos em {name}: {', '.join(sorted(extra_keys))}",
                "command": name,
            }
        tamanho = payload_data.get("tamanho")
        min_lvl = int(spec.get("min_level", win_system.CURSOR_MIN_LEVEL))
        max_lvl = int(spec.get("max_level", win_system.CURSOR_MAX_LEVEL))
        if (
            not isinstance(tamanho, int)
            or isinstance(tamanho, bool)
            or not (min_lvl <= tamanho <= max_lvl)
        ):
            return 400, {
                "ok": False,
                "error": f"tamanho deve ser numero inteiro entre {min_lvl} e {max_lvl}",
                "command": name,
            }
        try:
            res = win_system.set_cursor_size(tamanho)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        return 200, {
            "ok": True,
            "command": name,
            "tamanho": res["level"],
            "px": res["px"],
            "label": res["label"],
            "is_default": res["is_default"],
            "applied_immediately": res["applied_immediately"],
            "restarted_service": res["restarted_service"],
            "message": res["message"],
        }

    if action == "mouse_move_fixed":
        dx = spec.get("dx", 0)
        dy = spec.get("dy", 0)
        if (
            not isinstance(dx, int)
            or isinstance(dx, bool)
            or not isinstance(dy, int)
            or isinstance(dy, bool)
            or not (-MAX_MOUSE_DELTA_CAP <= dx <= MAX_MOUSE_DELTA_CAP)
            or not (-MAX_MOUSE_DELTA_CAP <= dy <= MAX_MOUSE_DELTA_CAP)
        ):
            return 500, {"ok": False, "error": "passo de mouse invalido no config.json", "command": name}
        try:
            send_mouse_move(dx, dy)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        return 200, {"ok": True, "command": name, "dx": dx, "dy": dy, "message": f"mouse movido ({dx}, {dy})"}

    if action == "mouse_move_relative":
        extra_keys = set(payload_data.keys()) - {"command", "dx", "dy"}
        if extra_keys:
            return 400, {
                "ok": False,
                "error": f"campos nao permitidos em {name}: {', '.join(sorted(extra_keys))}",
                "command": name,
            }
        if "dx" not in payload_data or "dy" not in payload_data:
            return 400, {"ok": False, "error": "campos dx e dy sao obrigatorios", "command": name}
        dx = payload_data.get("dx")
        dy = payload_data.get("dy")
        if (
            not isinstance(dx, int)
            or isinstance(dx, bool)
            or not isinstance(dy, int)
            or isinstance(dy, bool)
        ):
            return 400, {"ok": False, "error": "dx e dy devem ser numeros inteiros", "command": name}
        raw_limit = spec.get("max_delta", MAX_MOUSE_DELTA_CAP)
        limit = min(max(1, int(raw_limit)), MAX_MOUSE_DELTA_CAP)
        if not (-limit <= dx <= limit) or not (-limit <= dy <= limit):
            return 400, {
                "ok": False,
                "error": f"dx e dy fora do limite permitido (-{limit} a {limit})",
                "command": name,
            }
        try:
            send_mouse_move(dx, dy)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        return 200, {"ok": True, "command": name, "dx": dx, "dy": dy, "message": f"mouse movido ({dx}, {dy})"}

    if action == "mouse_click":
        button = spec.get("button", "")
        try:
            send_mouse_click(button)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        return 200, {"ok": True, "command": name, "message": f"clique {button} enviado"}

    if action == "mouse_scroll":
        delta = spec.get("delta", 0)
        try:
            send_mouse_scroll(delta)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        return 200, {"ok": True, "command": name, "delta": delta, "message": f"rolagem enviada ({name})"}

    if action == "pular_abertura":
        extra = set(payload_data.keys()) - {"command", "segundos"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        min_s = int(spec.get("min_seconds", 10))
        max_s = int(spec.get("max_seconds", 180))
        seg = payload_data.get("segundos", spec.get("default_seconds", 85))
        if not isinstance(seg, int) or isinstance(seg, bool) or not (min_s <= seg <= max_s):
            return 400, {"ok": False, "error": f"segundos deve ser inteiro entre {min_s} e {max_s}", "command": name}
        active_st = get_active_streaming_info()
        # No YouTube cada seta direita avanca 5s; no Prime Video e Crunchyroll cada seta direita avanca 10s.
        step_sec = 5 if (active_st and active_st.get("service") == "youtube") else 10
        presses = max(1, min(20, round(seg / step_sec)))
        try:
            for i in range(presses):
                send_virtual_key(0x27)  # VK_RIGHT
                if i < presses - 1:
                    time.sleep(0.06)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        return 200, {
            "ok": True,
            "command": name,
            "segundos": seg,
            "presses": presses,
            "step_seconds": step_sec,
            "message": f"pulei abertura (~{seg}s usando {presses}x seta direita)",
        }

    if action == "seek_seconds":
        direction = spec.get("direction", "forward")
        sec = int(spec.get("seconds", 10))
        vk = 0x27 if direction == "forward" else 0x25
        active_st = get_active_streaming_info()
        step_sec = 5 if (active_st and active_st.get("service") == "youtube") else 10
        presses = max(1, min(6, round(sec / step_sec)))
        try:
            for i in range(presses):
                send_virtual_key(vk)
                if i < presses - 1:
                    time.sleep(0.06)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        verbo = "avancei" if direction == "forward" else "voltei"
        return 200, {
            "ok": True,
            "command": name,
            "seconds": sec,
            "presses": presses,
            "message": f"{verbo} ~{sec}s ({presses}x seta)",
        }

    if action == "enviar_link":
        extra = set(payload_data.keys()) - {"command", "url", "monitor"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        valid_url, err = validate_https_url(payload_data.get("url"))
        if err:
            return 400, {"ok": False, "error": err, "command": name}
        mon_choice = str(payload_data.get("monitor", "principal")).strip().lower()
        if mon_choice not in ("principal", "secundario"):
            return 400, {"ok": False, "error": "monitor deve ser 'principal' ou 'secundario'", "command": name}

        # Se for link de streaming permitido, segue a regra fixa de streaming (2o monitor, tela cheia, fecha outros).
        streaming_svc = detect_streaming_service_from_url(valid_url)
        if streaming_svc:
            return run_command("abrir_video", {"command": "abrir_video", "url": valid_url})

        before_hwnds = set(list_visible_windows_for_processes(get_browser_process_names()).keys())
        ok, msg = open_url_in_chrome(valid_url, new_window=True)
        if not ok:
            return 500, {"ok": False, "error": msg, "command": name}

        monitors = get_monitors()
        target_mon = None
        if mon_choice == "secundario":
            target_mon = next((m for m in monitors if not m["primary"]), None)
        else:
            target_mon = next((m for m in monitors if m["primary"]), None)

        warnings = []
        win = wait_for_streaming_window(get_browser_process_names(), before_hwnds, timeout_seconds=7.0, allow_existing_match=False)
        placed_info = {}
        if win and target_mon:
            time.sleep(0.25)
            placed_info = move_window_to_monitor_maximized(win["hwnd"], target_mon)
        elif mon_choice == "secundario" and not target_mon:
            warnings.append("apenas 1 monitor ativo; link aberto no monitor principal")
        elif not win:
            warnings.append("janela do Chrome nao apareceu a tempo de reposicionar")

        res = {
            "ok": True,
            "command": name,
            "url": valid_url,
            "monitor_solicitado": mon_choice,
            "warnings": warnings,
            "message": (
                f"Link aberto no Chrome ({placed_info.get('monitor', mon_choice)})"
                + (f" | Aviso: {'; '.join(warnings)}" if warnings else "")
            ),
        }
        res.update(placed_info)
        return 200, res

    if action == "enviar_texto":
        extra = set(payload_data.keys()) - {"command", "texto", "colar"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        texto = payload_data.get("texto")
        if not isinstance(texto, str) or not texto:
            return 400, {"ok": False, "error": "campo texto obrigatorio", "command": name}
        if len(texto) > CONFIG_MAX_TEXT_CHARS:
            return 400, {
                "ok": False,
                "error": f"texto excede o limite de {CONFIG_MAX_TEXT_CHARS} caracteres",
                "command": name,
            }
        colar = payload_data.get("colar", False)
        if not isinstance(colar, bool):
            return 400, {"ok": False, "error": "campo colar deve ser booleano", "command": name}
        try:
            win_system.set_clipboard_text(texto)
            if colar:
                time.sleep(0.05)
                send_virtual_key_combo([0x11, 0x56])  # Ctrl + V
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        acao_txt = "copiado e colado no app em foco" if colar else "copiado para a area de transferencia"
        return 200, {
            "ok": True,
            "command": name,
            "chars": len(texto),
            "colado": colar,
            "message": f"Texto ({len(texto)} caracteres) {acao_txt}",
        }

    if action == "digitar_texto":
        extra = set(payload_data.keys()) - {"command", "texto", "enviar_enter"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        texto = payload_data.get("texto")
        if not isinstance(texto, str) or not texto:
            return 400, {"ok": False, "error": "campo texto obrigatorio", "command": name}
        if len(texto) > CONFIG_MAX_TEXT_CHARS:
            return 400, {
                "ok": False,
                "error": f"texto excede o limite de {CONFIG_MAX_TEXT_CHARS} caracteres",
                "command": name,
            }
        enviar_enter = payload_data.get("enviar_enter", False)
        if not isinstance(enviar_enter, bool):
            return 400, {"ok": False, "error": "campo enviar_enter deve ser booleano", "command": name}
        try:
            send_unicode_text(texto, press_enter=enviar_enter)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        return 200, {
            "ok": True,
            "command": name,
            "chars": len(texto),
            "enviar_enter": enviar_enter,
            "message": f"Texto ({len(texto)} caracteres) digitado no app em foco",
        }

    if action == "presenca_configurar":
        extra = set(payload_data.keys()) - {"command", "ativo", "tolerancia_minutos"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        ativo = payload_data.get("ativo")
        if not isinstance(ativo, bool):
            return 400, {"ok": False, "error": "campo ativo obrigatorio (booleano)", "command": name}
        tol = payload_data.get("tolerancia_minutos", None)
        ok_p, err_p, state = configure_presence(ativo, tol, peer_hint=spec.get("peer_hint", "MeuCelular"))
        if not ok_p:
            return 400, {"ok": False, "error": err_p, "command": name}
        probe = win_system.check_phone_home_presence(peer_hint=spec.get("peer_hint", "MeuCelular")) if ativo else None
        if probe is not None:
            PRESENCE_TRACKER.process_probe(probe, idle_seconds=win_system.get_idle_seconds())
            state = PRESENCE_TRACKER.get_public_state()
        msg = (
            f"Presenca ativada (tolerancia de {state['tolerance_minutes']} min; em duvida, nao bloqueia; nunca desbloqueia)"
            if ativo
            else "Bloqueio por presenca desativado"
        )
        if probe and probe.get("reason"):
            msg += f" | Leitura atual: {probe['reason']}"
        return 200, {"ok": True, "command": name, "presenca": state, "probe": probe, "message": msg}

    if action == "saude_verificar":
        extra = set(payload_data.keys()) - {"command"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        rep = _get_health_full()
        rep["command"] = name
        rep["message"] = rep["resumo"]
        return 200, rep

    if action == "convidado_criar":
        extra = set(payload_data.keys()) - {"command", "minutos", "rotulo"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return GUEST_MANAGER.create_session(
            minutos=payload_data.get("minutos", 60),
            rotulo=payload_data.get("rotulo", "Convidado"),
        )

    if action == "convidado_revogar":
        extra = set(payload_data.keys()) - {"command", "id", "todas"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return GUEST_MANAGER.revoke(
            session_id=payload_data.get("id"),
            todas=bool(payload_data.get("todas", False)),
        )

    if action == "audio_perfil_eq":
        extra = set(payload_data.keys()) - {"command", "perfil"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        perfil = payload_data.get("perfil")
        if not etapa_a_audio.validate_eq_slug(perfil):
            return 400, {"ok": False, "error": "perfil EQ invalido", "command": name}
        raw_eps = win_audio.list_render_endpoints()
        AUDIO_REGISTRY.sync_outputs(raw_eps)
        p40_id, p40_name = AUDIO_REGISTRY.get_p40i_a2dp_endpoint()
        peace_open = bool(snapshot_processes().get("peace.exe"))
        st_eq, res_eq = PEACE_MANAGER.apply_profile(
            perfil,
            endpoint_raw_id=p40_id,
            endpoint_name=p40_name,
            p40i_connected=bool(p40_id),
            peace_gui_open=peace_open,
        )
        res_eq["command"] = name
        return st_eq, res_eq

    if action == "audio_eq_restaurar":
        extra = set(payload_data.keys()) - {"command"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        st_r, res_r = PEACE_MANAGER.restore_original_backup()
        res_r["command"] = name
        return st_r, res_r

    if action == "audio_contexto_configurar":
        extra = set(payload_data.keys()) - {"command", "ativo", "mapa"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        st_c, res_c = PEACE_MANAGER.configure_context(
            payload_data.get("ativo"),
            mapa=payload_data.get("mapa"),
        )
        res_c["command"] = name
        return st_c, res_c

    if action == "audio_saida_definir":
        extra = set(payload_data.keys()) - {"command", "id", "categoria"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        AUDIO_REGISTRY.sync_outputs(win_audio.list_render_endpoints())
        st_o, rec_o, err_o = AUDIO_REGISTRY.resolve_output_target(
            device_id=payload_data.get("id"),
            categoria=payload_data.get("categoria"),
        )
        if st_o != 200 or not rec_o:
            return st_o, {"ok": False, "error": err_o, "command": name}
        ok_sw, msg_sw, confirmed = win_audio.set_default_render_endpoint(rec_o["raw_id"])
        if not ok_sw:
            return 500, {"ok": False, "error": f"nao consegui trocar a saida: {etapa_a_audio.strip_mac_and_pnp(msg_sw, 80)}", "command": name}
        return 200, {
            "ok": True,
            "command": name,
            "id": rec_o["id"],
            "nome": rec_o["name"],
            "categoria": rec_o["categoria"],
            "confirmed": confirmed,
            "message": f"Saída de áudio alterada para {rec_o['name']}.",
        }

    if action == "audio_app_volume":
        extra = set(payload_data.keys()) - {"command", "app", "id", "volume", "mudo"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        AUDIO_REGISTRY.sync_app_sessions(win_audio.list_app_audio_sessions())
        st_a, app_key, err_a = AUDIO_REGISTRY.resolve_app_target(
            app_group=payload_data.get("app"),
            app_id=payload_data.get("id"),
        )
        if st_a != 200 or not app_key:
            return st_a, {"ok": False, "error": err_a, "command": name}
        vol_val = payload_data.get("volume")
        mudo_val = payload_data.get("mudo")
        ok_v, err_v = etapa_a_audio.validate_app_volume_fields(volume=vol_val, mudo=mudo_val)
        if not ok_v:
            return 400, {"ok": False, "error": err_v, "command": name}
        ok_s, msg_s, confirmed_s = win_audio.set_app_group_audio(app_key, volume=vol_val, muted=mudo_val)
        if not ok_s:
            return 404, {"ok": False, "error": msg_s, "command": name}
        lbl = etapa_a_audio.APP_GROUP_LABELS.get(app_key, app_key.title())
        return 200, {
            "ok": True,
            "command": name,
            "app": app_key,
            "nome": lbl,
            "volume": confirmed_s["volume"],
            "mudo": confirmed_s["mudo"],
            "message": f"{lbl}: volume {confirmed_s['volume']}%{' (mudo)' if confirmed_s['mudo'] else ''}.",
        }

    if action == "microfone_mudo":
        extra = set(payload_data.keys()) - {"command", "mutado"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        mut_arg = payload_data.get("mutado", None)
        if mut_arg is not None and not isinstance(mut_arg, bool):
            return 400, {"ok": False, "error": "campo mutado deve ser booleano", "command": name}
        ok_m, m_state, m_msg = win_audio.set_mic_mute_state(muted=mut_arg)
        clean_devs = [
            {"nome": etapa_a_audio.strip_mac_and_pnp(d.get("nome", ""), 80), "mutado": bool(d.get("mutado", False))}
            for d in m_state.get("dispositivos", [])
        ]
        m_state["dispositivos"] = clean_devs
        m_state["command"] = name
        m_state["ok"] = bool(ok_m)
        m_state["message"] = etapa_a_audio.strip_mac_and_pnp(m_msg, 140)
        return (200 if ok_m else 409), m_state

    if action == "modo_jogo_celular":
        if not is_sunshine_installed():
            return 200, {
                "ok": True,
                "command": name,
                "sunshine_installed": False,
                "sunshine_running": False,
                "status": "aguardando_instalacao",
                "message": (
                    "Aguardando instalacao: o Sunshine ainda nao foi instalado neste notebook. "
                    "Autorize a instalacao para habilitar streaming de jogos da Steam para o Moonlight no celular."
                ),
            }
        capture_undo_snapshot()
        br_res = _restore_brightness_if_dimmed()
        win_system.set_keep_awake(True)
        close_stream = close_all_streamings()
        abertos = []
        avisos = list(close_stream.get("avisos", []))
        for cmd_name in ("abrir_steam", "abrir_discord"):
            ok, msg = open_named_command(cmd_name)
            if ok:
                abertos.append(cmd_name)
            else:
                avisos.append(f"{cmd_name}: {msg}")

        running = is_sunshine_running()
        if not running:
            avisos.append("SunshineService nao estava em execucao; inicie o servico SunshineService no Windows")

        with SCENE_LOCK:
            ACTIVE_SCENE = "modo_jogo_celular"
        AMBIENT_DISPLAY.notify_activity_hide("modo_jogo_celular ativo")

        partes = [
            "Modo jogo celular pronto para conectar pelo Moonlight"
            if running
            else "Modo jogo celular preparado (Sunshine parado)",
            f"Abertos: {', '.join(abertos) or 'nenhum'}",
        ]
        if close_stream["fechados"]:
            partes.append(f"Streamings fechados: {', '.join(close_stream['fechados'])}")
        if br_res and br_res.get("ok"):
            partes.append(br_res["message"])
        partes.append("Pareamento local: https://localhost:47990")
        if avisos:
            partes.append(f"Avisos: {'; '.join(avisos)}")
        return 200, {
            "ok": True,
            "command": name,
            "scene": "modo_jogo_celular",
            "sunshine_installed": True,
            "sunshine_running": running,
            "status": "pronto" if running else "servico_parado",
            "pairing_url": "https://localhost:47990",
            "streamings_fechados": close_stream["fechados"],
            "abertos": abertos,
            "keep_awake": True,
            "warnings": avisos,
            "message": " | ".join(partes),
        }

    if action == "backup_criar":
        info = win_system.create_safe_backup("manual")
        return 200, {
            "ok": True,
            "command": name,
            "backup": info,
            "message": f"Backup criado em backups\\{info['name']} (token.txt nao incluido)",
        }

    if action == "onboarding_salvar":
        with CONFIG_LOCK:
            st_o, res_o, updated_cfg = onboarding.apply_onboarding_config(
                CONFIG_PATH,
                CONFIG,
                payload_data if isinstance(payload_data, dict) else {},
                validate_https_url_fn=validate_https_url,
            )
            if st_o == 200 and updated_cfg is not None:
                CONFIG = updated_cfg
                COMMANDS = CONFIG.setdefault("commands", {})
                for _bk, _bv in onboarding.BUILTIN_SYSTEM_COMMANDS.items():
                    COMMANDS.setdefault(_bk, dict(_bv))
                BROWSER_PATH = os.path.expandvars(
                    str(CONFIG.get("browser_path", r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe")).strip()
                )
                CLOSABLE_APPS = CONFIG.get("closable_apps", CLOSABLE_APPS)
        return st_o, res_o

    if action == "pareamento_criar":
        ts_info = onboarding.probe_tailscale_status(port=PORT)
        pair = PAIRING_MANAGER.create_phone_pairing(ts_info, ttl_sec=180)
        return 200, {
            "ok": True,
            "command": name,
            "code": pair["code"],
            "fragment": pair["fragment"],
            "path": pair["path"],
            "qr_url": pair["qr_url"],
            "expires_in_sec": pair["expires_in_sec"],
            "tailscale_pronto": pair["tailscale_pronto"],
            "message": (
                "QR Code temporário pronto! Aponte a câmera do celular."
                if pair["tailscale_pronto"]
                else "Código temporário pronto. Ative o Tailscale para abrir pelo QR Code fora do computador."
            ),
        }

    if action == "pareamento_cancelar":
        c_res = PAIRING_MANAGER.cancel_phone_pairing()
        return 200, {"ok": True, "command": name, **c_res, "message": "Código de conexão cancelado."}

    if action == "rede_privada_configurar":
        return onboarding.configure_private_network(port=PORT)

    if action == "atualizar_ponte":
        try:
            MIRROR_MANAGER.stop(reason="atualizacao")
            REPLAY_MANAGER.stop(reason="atualizacao")
            PHONE_CAM_MANAGER.stop(reason="atualizacao")
        except Exception:
            pass
        return BRIDGE_UPDATER.apply_update()

    if action == "espelho_iniciar":
        return MIRROR_MANAGER.start(payload_data if isinstance(payload_data, dict) else {})
    if action == "espelho_parar":
        return MIRROR_MANAGER.stop(reason="manual")
    if action == "espelho_pausar":
        return MIRROR_MANAGER.set_paused(True)
    if action == "espelho_retomar":
        return MIRROR_MANAGER.set_paused(False)
    if action == "espelho_configurar":
        return MIRROR_MANAGER.configure(payload_data if isinstance(payload_data, dict) else {})
    if action == "espelho_ticket":
        return MIRROR_MANAGER.issue_fresh_ticket()
    if action == "espelho_audio_alternar":
        return MIRROR_MANAGER.toggle_audio(payload_data if isinstance(payload_data, dict) else {})
    if action in ("espelho_mover", "espelho_clicar", "espelho_arrastar", "espelho_rolar", "espelho_digitar", "espelho_tecla"):
        _m_map = {
            "espelho_mover": "move",
            "espelho_clicar": "click",
            "espelho_arrastar": "drag",
            "espelho_rolar": "scroll",
            "espelho_digitar": "text",
            "espelho_tecla": "key",
        }
        return MIRROR_MANAGER.handle_input(_m_map[action], payload_data if isinstance(payload_data, dict) else {})

    # --- v2.2.0 Stage 1: Clipboard Imagem, Upload Destinos, Layouts, Monitor DDC ---
    if action == "clipboard_imagem_limpar":
        return clipboard_image.clear_clipboard()
    if action == "upload_pasta_marcada_definir":
        raw_p = str((payload_data or {}).get("caminho", "")).strip()
        st_u, res_u = UPLOAD_MANAGER.set_marked_dir(raw_p)
        if st_u == 200:
            with CONFIG_LOCK:
                CONFIG["marked_upload_dir"] = res_u.pop("pasta_marcada_abs", "")
                onboarding.atomic_write_json(CONFIG_PATH, CONFIG)
        return st_u, res_u
    if action == "upload_abrir_seguro":
        return UPLOAD_MANAGER.open_uploaded_safe((payload_data or {}).get("id", ""))
    if action == "desfazer_upload":
        return UPLOAD_MANAGER.undo_upload((payload_data or {}).get("upload_id", (payload_data or {}).get("id", "")))
    if action == "layout_salvar":
        return LAYOUT_MANAGER.save_layout((payload_data or {}).get("nome", ""), (payload_data or {}).get("id"))
    if action == "layout_restaurar":
        fb = (payload_data or {}).get("fallback_principal", True)
        return LAYOUT_MANAGER.restore_layout((payload_data or {}).get("id", ""), fallback_primary=bool(fb))
    if action == "layout_excluir":
        return LAYOUT_MANAGER.delete_layout((payload_data or {}).get("id", ""))
    if action == "monitor_externo_brilho":
        return EXT_MON_DDC.set_brightness((payload_data or {}).get("valor"))
    if action == "monitor_externo_contraste":
        return EXT_MON_DDC.set_contrast((payload_data or {}).get("valor"))
    if action == "monitor_externo_energia":
        return EXT_MON_DDC.set_power((payload_data or {}).get("acao", ""))
    if action == "monitor_externo_restaurar":
        return EXT_MON_DDC.restore_saved()

    # --- v2.2.0 Stage 2: Replay, PhoneCam, Steam, Aba Viajante, OCR/IA, Saude, Chegada, Gatilhos ---
    if action == "replay_iniciar":
        return REPLAY_MANAGER.start(payload_data if isinstance(payload_data, dict) else {})
    if action == "replay_salvar":
        return REPLAY_MANAGER.save_clip(payload_data if isinstance(payload_data, dict) else {})
    if action == "replay_parar":
        return REPLAY_MANAGER.stop(reason="manual")
    if action == "phone_cam_iniciar":
        return PHONE_CAM_MANAGER.start(payload_data if isinstance(payload_data, dict) else {}, port=PORT)
    if action == "phone_cam_parar":
        return PHONE_CAM_MANAGER.stop(reason="manual")
    if action == "steam_instalar":
        return bridge_features.steam_open_uri_action("install", (payload_data or {}).get("appid", ""))
    if action == "steam_validar":
        return bridge_features.steam_open_uri_action("validate", (payload_data or {}).get("appid", ""))
    if action == "steam_jogar":
        return bridge_features.steam_open_uri_action("run", (payload_data or {}).get("appid", ""))
    if action == "fechar_jogo_steam":
        ginfo = bridge_features.detect_running_steam_game()
        if not ginfo:
            return 200, {"ok": True, "fechado": False, "message": "Nenhum jogo da Steam aberto agora."}
        return 200, {"ok": True, "fechado": False, "jogo": str(ginfo), "message": f"Solicite o fechamento de {ginfo} pela janela ou use Apps e janelas."}
    if action == "aba_viajante_enviar":
        url_in = str((payload_data or {}).get("url", "")).strip()
        ok_u, err_u, clean_u = travel_tab.validate_travel_url(url_in)
        if not ok_u:
            return 400, {"ok": False, "error": err_u}
        mon_req = str((payload_data or {}).get("monitor", "principal")).strip().lower()
        open_url_in_chrome_window(clean_u, target_monitor=mon_req)
        return 200, {"ok": True, "message": "Aba aberta no Chrome do notebook."}
    if action == "aba_viajante_ler":
        def _find_chrome_hwnd():
            fg = user32.GetForegroundWindow()
            if fg and get_window_process_name(fg).lower() == "chrome.exe":
                return int(fg)
            found = []
            def _cb(h, _lp):
                if user32.IsWindowVisible(h) and not user32.IsIconic(h) and get_window_process_name(h).lower() == "chrome.exe":
                    found.append(int(h))
                    return False
                return True
            user32.EnumWindows(WNDENUMPROC(_cb), 0)
            return found[0] if found else None
        return travel_tab.read_active_chrome_tab_win32(
            _find_chrome_hwnd,
            get_window_title,
            sensitive_check_fn=lambda t: bool(screen_capture.detect_sensitive_title(t)) if hasattr(screen_capture, "detect_sensitive_title") else False,
        )
    if action == "resumir_tela_local":
        d = payload_data if isinstance(payload_data, dict) else {}
        if not d.get("confirmado"):
            return 409, {"ok": False, "needs_confirmation": True, "message": "Confirme para ler o texto da tela localmente."}
        mon_k = str(d.get("monitor", "principal")).strip().lower()
        mons = get_monitors()
        target_m = next((m for m in mons if ((not m.get("primary")) if mon_k == "secundario" else m.get("primary"))), mons[0] if mons else None)
        if not target_m:
            return 404, {"ok": False, "error": "Monitor nao encontrado."}
        rect_m = (int(target_m["left"]), int(target_m["top"]), int(target_m["width"]), int(target_m["height"]))
        if hasattr(screen_capture, "_capture_rect_dib") and hasattr(screen_capture, "_encode_png_from_bgr24"):
            ok_c, bgr_w, bgr_h, bgr_data = screen_capture._capture_rect_dib(*rect_m)
            if not ok_c:
                return 500, {"ok": False, "error": "Nao foi possivel capturar o monitor agora."}
            png_bytes = screen_capture._encode_png_from_bgr24(bgr_w, bgr_h, bgr_data)
        else:
            return 501, {"ok": False, "error": "Captura indisponivel neste ambiente."}
        ok_o, ocr_txt, err_o = screen_summary.extract_ocr_from_png_win32(png_bytes)
        if not ok_o:
            return 500, {"ok": False, "error": err_o}
        if not d.get("usar_llm_local", True):
            return 200, {"ok": True, "mode": "ocr_only", "local_llm_available": False, "ocr_text": ocr_txt, "summary": None, "message": "Texto extraído via OCR nativo do Windows."}
        return 200, screen_summary.summarize_text_local(ocr_txt, action=str(d.get("acao", "resumo")), preferred_provider=d.get("provedor"), preferred_model=d.get("modelo"))
    if action == "saude_limites_configurar":
        ok_t, msg_t, cur_t = ALERT_MANAGER.set_thresholds(payload_data if isinstance(payload_data, dict) else {})
        return (200 if ok_t else 400), {"ok": ok_t, "limiares": cur_t, "message": msg_t if ok_t else None, "error": None if ok_t else msg_t}
    if action == "presenca_dispensar_sugestao":
        ok_s, msg_s = PRESENCE_TRACKER.dismiss_suggestion()
        return 200, {"ok": ok_s, "message": msg_s}
    if action == "gatilho_salvar":
        return TRIGGER_MANAGER.save_trigger(payload_data if isinstance(payload_data, dict) else {})
    if action == "gatilho_executar":
        return TRIGGER_MANAGER.execute_trigger((payload_data or {}).get("id", ""))
    if action == "gatilho_excluir":
        return TRIGGER_MANAGER.delete_trigger((payload_data or {}).get("id", ""))

    # --- v2.2.0 Stage 3: PS5, DualSense, Modo PS5 / Voltar ao PC ---
    if action == "ps5_atualizar":
        st_p = PS5_MANAGER.get_full_status(force=True)
        return 200, {**st_p, "message": f"Status do PS5 atualizado: {st_p['estado']}."}
    if action == "ps5_configurar":
        return PS5_MANAGER.configure(payload_data if isinstance(payload_data, dict) else {})
    if action == "ps5_credencial_salvar":
        return PS5_MANAGER.save_local_credential(payload_data if isinstance(payload_data, dict) else {})
    if action == "ps5_credencial_remover":
        return PS5_MANAGER.remove_local_credential()
    if action == "ps5_acordar":
        return PS5_MANAGER.wake()
    if action == "ps5_repouso":
        return 200, {
            "ok": True,
            "suportado_diretamente": False,
            "message": "O PS5 não aceita comando local direto de repouso pela rede. Use o DualSense (botão PS → Energia → Modo de repouso) ou o app PS Remote Play.",
        }
    if action == "ps5_abrir_jogo":
        return 200, {
            "ok": True,
            "suportado_diretamente": False,
            "ps_app_android_intent": ps5_bridge.PS_APP_ANDROID_INTENT,
            "message": "Para abrir um jogo à distância, use o PlayStation App oficial ou o PS Remote Play.",
        }
    if action == "ps5_tracker_salvar":
        return PS5_MANAGER.save_tracker(payload_data if isinstance(payload_data, dict) else {})
    if action == "ps5_tracker_excluir":
        return PS5_MANAGER.delete_tracker_item((payload_data or {}).get("id", ""))
    if action == "ps5_midia_importar":
        return PS5_MANAGER.import_usb_media()
    if action == "ps5_limpar_aviso_monitor":
        PS5_MANAGER.set_monitor_hint(False)
        return 200, {"ok": True, "ps5_monitor_hint": False, "message": "Aviso do 2º monitor limpo."}
    if action == "modo_ps5":
        prev_br = win_system.get_internal_brightness().get("value")
        try:
            prev_vol = win_audio.get_audio_state().get("percent")
        except Exception:
            prev_vol = None
        prev_eq = PEACE_MANAGER.get_public_state().get("perfil_ativo")
        with SCENE_LOCK:
            prev_scene = ACTIVE_SCENE
        PS5_MANAGER.set_restore_snapshot({
            "scene": prev_scene,
            "brightness": prev_br,
            "volume": prev_vol,
            "eq_perfil": prev_eq,
        })
        capture_undo_snapshot("modo_ps5")
        win_system.apply_min_internal_brightness()
        win_system.pause_spotify_if_playing()
        try:
            AUDIO_REGISTRY.sync_outputs(win_audio.list_render_endpoints())
            p40_id, _ = AUDIO_REGISTRY.get_p40i_a2dp_endpoint()
            if p40_id:
                PEACE_MANAGER.apply_profile("jogo", active_output_id=p40_id, is_p40i_connected=True, peace_running=bool(snapshot_processes().get("peace.exe")))
        except Exception:
            pass
        ALERT_MANAGER.set_scene_silenced(True, reason="modo_ps5")
        PS5_MANAGER.set_monitor_hint(True)
        AMBIENT_DISPLAY.notify_activity_hide("modo_ps5 ativo")
        with SCENE_LOCK:
            ACTIVE_SCENE = "modo_ps5"
        return 200, {
            "ok": True,
            "cena_ativa": "modo_ps5",
            "ps5_monitor_hint": True,
            "instrucao_hdmi": ps5_bridge.PS5_HDMI_SWITCH_ENTER_MSG,
            "message": ps5_bridge.PS5_HDMI_SWITCH_ENTER_MSG,
        }
    if action == "modo_voltar_pc":
        snap_ps5 = PS5_MANAGER.pop_restore_snapshot() or {}
        if isinstance(snap_ps5.get("brightness"), int):
            win_system.set_internal_brightness(snap_ps5["brightness"])
        else:
            win_system.restore_internal_brightness()
        if isinstance(snap_ps5.get("volume"), int):
            try:
                win_audio.set_volume_percent(snap_ps5["volume"])
            except Exception:
                pass
        prev_eq = snap_ps5.get("eq_perfil")
        if prev_eq and prev_eq != "jogo":
            try:
                AUDIO_REGISTRY.sync_outputs(win_audio.list_render_endpoints())
                p40_id, _ = AUDIO_REGISTRY.get_p40i_a2dp_endpoint()
                if p40_id:
                    PEACE_MANAGER.apply_profile(prev_eq, active_output_id=p40_id, is_p40i_connected=True, peace_running=bool(snapshot_processes().get("peace.exe")))
            except Exception:
                pass
        ALERT_MANAGER.set_scene_silenced(False)
        with SCENE_LOCK:
            ACTIVE_SCENE = "normal"
        return 200, {
            "ok": True,
            "cena_ativa": "normal",
            "ps5_monitor_hint": False,
            "instrucao_hdmi": ps5_bridge.PS5_HDMI_SWITCH_EXIT_MSG,
            "message": ps5_bridge.PS5_HDMI_SWITCH_EXIT_MSG,
        }

    if action == "diagnostico_resolver":
        acao = str((payload_data or {}).get("acao") or "").strip()
        if acao == "instalar_inicializacao":
            try:
                installer._default_register_autostart(BASE, DATA_DIR)
                return 200, {
                    "ok": True,
                    "command": name,
                    "message": "Inicialização automática ativada! A ponte vai subir sozinha ao ligar o notebook.",
                }
            except Exception:
                return 500, {
                    "ok": False,
                    "command": name,
                    "error": "Não foi possível ativar a inicialização automática agora.",
                }
        if acao == "ativar_tailscale_serve":
            return onboarding.configure_private_network(port=PORT)
        return 400, {"ok": False, "command": name, "error": "Ação de diagnóstico não permitida."}

    if action == "desfazer_ultimo_modo":
        with SCENE_LOCK:
            snap = dict(LAST_SCENE_UNDO) if LAST_SCENE_UNDO else None
        if not snap:
            return 200, {
                "ok": True,
                "command": name,
                "restored": False,
                "message": "Nenhum modo anterior registrado para desfazer nesta sessao",
            }
        cancel_sleep_timer()
        win_system.set_keep_awake(bool(snap.get("keep_awake", False)))
        detalhes = []
        prev_br = snap.get("brightness")
        if isinstance(prev_br, int):
            ok_br, actual_br, _ = win_system.set_internal_brightness(prev_br)
            if ok_br:
                detalhes.append(f"brilho {actual_br}%")
        prev_vol = snap.get("volume")
        if isinstance(prev_vol, int):
            try:
                win_audio.set_volume_percent(prev_vol)
                detalhes.append(f"volume {prev_vol}%")
            except Exception:
                pass
        prev_stream = snap.get("streaming")
        cur_stream = get_active_streaming_info()
        if prev_stream and (not cur_stream or cur_stream.get("service") != prev_stream):
            cmd_map = {
                "youtube": "abrir_youtube",
                "prime_video": "abrir_prime_video_app",
                "crunchyroll": "abrir_crunchyroll",
            }
            if prev_stream in cmd_map:
                run_command(cmd_map[prev_stream], {"command": cmd_map[prev_stream]})
                detalhes.append(f"reaberto {STREAMING_SERVICES[prev_stream]['label']}")
        with SCENE_LOCK:
            ACTIVE_SCENE = snap.get("scene") or "normal"
            LAST_SCENE_UNDO = None
        return 200, {
            "ok": True,
            "command": name,
            "restored": True,
            "scene": ACTIVE_SCENE,
            "restored_snapshot": snap,
            "message": f"Desfeito: voltei para '{ACTIVE_SCENE}'" + (f" ({', '.join(detalhes)})" if detalhes else ""),
        }

    if action == "volume_definir":
        extra = set(payload_data.keys()) - {"command", "volume"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        vol = payload_data.get("volume")
        if not isinstance(vol, int) or isinstance(vol, bool) or not (0 <= vol <= 100):
            return 400, {"ok": False, "error": "volume deve ser um numero inteiro entre 0 e 100", "command": name}
        try:
            state = win_audio.set_volume_percent(vol)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        return 200, {
            "ok": True,
            "command": name,
            "volume": state["percent"],
            "muted": state["muted"],
            "message": f"volume definido para {state['percent']}%",
        }

    if action == "brilho_minimo":
        res = win_system.apply_min_internal_brightness()
        res["command"] = name
        return (200 if res["ok"] else 500), res

    if action == "brilho_restaurar":
        res = win_system.restore_internal_brightness()
        res["command"] = name
        return (200 if res["ok"] else 500), res

    if action == "modo_cinema":
        extra = set(payload_data.keys()) - {"command", "streaming"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        chosen = payload_data.get("streaming")
        if chosen is None or (isinstance(chosen, str) and not chosen.strip()):
            chosen = LAST_STREAMING_SERVICE or spec.get("default_streaming", "youtube")
        if not isinstance(chosen, str) or chosen.strip().lower() not in STREAMING_SERVICES:
            return 400, {
                "ok": False,
                "error": "streaming invalido: use youtube, prime_video ou crunchyroll",
                "command": name,
            }
        chosen = chosen.strip().lower()
        capture_undo_snapshot()

        cmd_map = {
            "youtube": "abrir_youtube",
            "prime_video": "abrir_prime_video_app",
            "crunchyroll": "abrir_crunchyroll",
        }
        st_open, open_res = run_command(cmd_map[chosen], {"command": cmd_map[chosen]})
        sp_status = win_system.pause_spotify_if_playing()
        br_res = win_system.apply_min_internal_brightness()
        win_system.set_keep_awake(True)
        with SCENE_LOCK:
            ACTIVE_SCENE = "modo_cinema"
        AMBIENT_DISPLAY.notify_activity_hide("modo_cinema ativo")
        eq_ctx = _apply_context_eq_if_enabled("modo_cinema")

        avisos = list(open_res.get("warnings", []))
        if not br_res.get("ok"):
            avisos.append(br_res.get("error", "nao foi possivel reduzir brilho interno"))
        partes = [
            f"Modo cinema ativo ({STREAMING_SERVICES[chosen]['label']})",
            open_res.get("message", ""),
            f"Spotify: {sp_status}",
            br_res.get("message", "brilho nao alterado"),
            "notebook mantido acordado temporariamente",
        ]
        if eq_ctx and eq_ctx.get("aplicado_no_peace"):
            partes.append(f"EQ P40i: {eq_ctx.get('label')}")
        return (200 if st_open == 200 else st_open), {
            "ok": st_open == 200,
            "command": name,
            "scene": "modo_cinema",
            "streaming": chosen,
            "spotify_pause": sp_status,
            "brightness": br_res,
            "keep_awake": True,
            "eq_aplicado": eq_ctx,
            "streaming_result": open_res,
            "warnings": avisos,
            "message": " | ".join(p for p in partes if p),
        }

    if action == "sair_modo_cinema":
        capture_undo_snapshot()
        br_res = win_system.restore_internal_brightness()
        win_system.set_keep_awake(False)
        with SCENE_LOCK:
            ACTIVE_SCENE = "normal"
        return (200 if br_res.get("ok") else 500), {
            "ok": bool(br_res.get("ok")),
            "command": name,
            "scene": "normal",
            "keep_awake": False,
            "brightness": br_res,
            "message": f"Sai do modo cinema | {br_res.get('message', br_res.get('error', ''))}",
        }

    if action == "modo_dormir":
        extra = set(payload_data.keys()) - {"command", "minutos", "acao_final"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        minutos = payload_data.get("minutos", spec.get("default_minutes", 30))
        if not isinstance(minutos, int) or isinstance(minutos, bool) or not (1 <= minutos <= 180):
            return 400, {"ok": False, "error": "minutos deve ser inteiro entre 1 e 180", "command": name}
        acao_final = str(payload_data.get("acao_final", spec.get("default_action", "suspender"))).strip().lower()
        allowed_actions = spec.get("allowed_actions", ["suspender", "desligar"])
        if acao_final not in allowed_actions:
            return 400, {
                "ok": False,
                "error": f"acao_final invalida: use {', '.join(allowed_actions)}",
                "command": name,
            }
        capture_undo_snapshot()
        timer_state = start_sleep_timer(minutos, acao_final)
        return 200, {
            "ok": True,
            "command": name,
            "scene": "modo_dormir",
            "sleep_timer": timer_state,
            "message": f"Modo dormir ativado: {minutos} min (ao final: {acao_final})",
        }

    if action == "cancelar_modo_dormir":
        was_active = cancel_sleep_timer()
        return 200, {
            "ok": True,
            "command": name,
            "was_active": was_active,
            "message": "Timer do modo dormir cancelado" if was_active else "Nenhum timer do modo dormir estava ativo",
        }

    if action == "run":
        raw_argv = spec.get("argv", [])
        if not isinstance(raw_argv, list) or not raw_argv:
            return 500, {"ok": False, "error": "argv vazio no config.json", "command": name}
        if spec.get("restore_brightness"):
            _restore_brightness_if_dimmed()
            win_system.set_keep_awake(False)
        argv = [os.path.expandvars(str(part)) for part in raw_argv]
        try:
            subprocess.Popen(argv, shell=False, stdin=subprocess.DEVNULL)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc), "command": name}
        return 200, {"ok": True, "command": name, "message": "comando executado"}

    if action == "fechar_janela":
        extra = set(payload_data.keys()) - {"command", "id"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return close_window_by_temp_id(payload_data.get("id"))

    if action == "historico_limpar":
        extra = set(payload_data.keys()) - {"command"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        res = win_system.clear_history()
        if not res.get("ok"):
            return 500, {"ok": False, "error": res.get("error", "falha ao limpar historico"), "command": name}
        return 200, {
            "ok": True,
            "command": name,
            "cleared_count": res.get("cleared_count", 0),
            "message": "Historico limpo com sucesso. Suas configuracoes e backups continuam intactos.",
        }

    if action == "abrir_jogo_steam":
        extra = set(payload_data.keys()) - {"command", "id", "confirmado"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        confirmado = payload_data.get("confirmado", False)
        if not isinstance(confirmado, bool):
            return 400, {"ok": False, "error": "confirmado deve ser booleano", "command": name}
        game, err = bridge_features.validate_installed_steam_game(payload_data.get("id"))
        if err or not game:
            return 400, {"ok": False, "error": err or "jogo invalido", "command": name}

        profile = GAME_PROFILES.get_profile(game["id"])
        fechar_lista = list(profile.get("fechar_apps") or []) if profile else []
        if fechar_lista and not confirmado:
            abertos_trabalho = find_running_work_apps_for(fechar_lista)
            if abertos_trabalho:
                return 409, {
                    "ok": False,
                    "needs_confirmation": True,
                    "apps_para_fechar": abertos_trabalho,
                    "jogo": game,
                    "perfil": profile,
                    "command": name,
                    "message": f"O perfil de {game['nome']} vai fechar: {', '.join(abertos_trabalho)}. Confirme para continuar.",
                }

        capture_undo_snapshot()
        AMBIENT_DISPLAY.notify_activity_hide(f"abrindo jogo {game['nome']}")
        win_system.set_keep_awake(False)
        br_res = None
        if profile and isinstance(profile.get("brilho"), int):
            br_res = win_system.set_internal_brightness(max(etapa3_features.MIN_SAFE_BRIGHTNESS, profile["brilho"]))
        else:
            br_res = _restore_brightness_if_dimmed()

        closed_info = {"fechados": [], "erros": []}
        if fechar_lista:
            closed_info = close_allowed_apps(only_processes=fechar_lista)

        close_stream = close_all_streamings()
        avisos = list(close_stream.get("avisos", [])) + list(closed_info.get("erros", []))
        abertos = []
        aux_cmds = []
        if profile is None or profile.get("discord", True):
            aux_cmds.append("abrir_discord")
        aux_cmds.append("abrir_spotify")
        for aux_cmd in aux_cmds:
            ok_a, msg_a = open_named_command(aux_cmd)
            if ok_a:
                abertos.append(aux_cmd)
            else:
                avisos.append(f"{aux_cmd}: {msg_a}")

        if profile and isinstance(profile.get("volume"), int):
            try:
                win_audio.set_volume_percent(profile["volume"])
            except Exception as exc:
                avisos.append(f"volume: {exc}")

        # Snapshot de janelas antes de lancar o jogo para detectar se abriu fora do monitor principal
        before_wins = {w["titulo"] for w in list_open_apps_for_api().get("apps", [])}
        try:
            subprocess.Popen(
                [str(bridge_features.STEAM_EXE), "-applaunch", game["appid"]],
                shell=False,
                stdin=subprocess.DEVNULL,
            )
        except Exception as exc:
            return 500, {"ok": False, "error": f"falha ao iniciar Steam: {exc}", "command": name}

        # Se uma janela do jogo aparecer rapido no 2o monitor, move para o monitor principal
        monitors = get_monitors()
        primary_mon = next((m for m in monitors if m["primary"]), None)
        moved_primary = False
        if primary_mon:
            ignore_procs = {"steam.exe", "steamwebhelper.exe", "discord.exe", "spotify.exe", "chrome.exe", "msedge.exe"}
            game_words = [w for w in re.split(r"[^a-z0-9]+", game["nome"].lower()) if len(w) >= 3]
            deadline = time.monotonic() + 3.5
            while time.monotonic() < deadline:
                time.sleep(0.5)
                pid_to_exe, _ = _snapshot_process_details()
                found_hwnd = None

                def _find_game_cb(hwnd, _lp):
                    nonlocal found_hwnd
                    if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                        return True
                    t = get_window_title(hwnd).strip()
                    if not t or t in before_wins:
                        return True
                    pdw = wintypes.DWORD(0)
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pdw))
                    pr = pid_to_exe.get(int(pdw.value), "")
                    if pr in ignore_procs or pr in PROTECTED_APP_WINDOW_PROCESSES:
                        return True
                    if any(w in t.lower() for w in game_words):
                        found_hwnd = int(hwnd)
                        return False
                    return True

                user32.EnumWindows(WNDENUMPROC(_find_game_cb), 0)
                if found_hwnd:
                    cur_mon = get_window_monitor(found_hwnd)
                    if cur_mon and not cur_mon["primary"]:
                        move_window_to_monitor_maximized(found_hwnd, primary_mon)
                        moved_primary = True
                    break

        target_scene = profile.get("cena", "modo_jogo") if profile else "modo_jogo"
        if target_scene == "modo_jogo_celular":
            win_system.set_keep_awake(True)
        with SCENE_LOCK:
            ACTIVE_SCENE = target_scene

        partes = [f"Iniciando {game['nome']} pela Steam (monitor principal)"]
        if profile:
            partes.append("perfil personalizado aplicado")
        if moved_primary:
            partes.append("janela movida para o monitor principal")
        if close_stream["fechados"]:
            partes.append(f"streamings fechados: {', '.join(close_stream['fechados'])}")
        if closed_info["fechados"]:
            partes.append(f"apps fechados: {', '.join(closed_info['fechados'])}")
        if abertos:
            partes.append(f"abertos: {', '.join(abertos)}")
        if br_res and br_res.get("ok"):
            partes.append(br_res.get("message") or "brilho ajustado")
        if avisos:
            partes.append(f"avisos: {'; '.join(avisos)}")
        return 200, {
            "ok": True,
            "command": name,
            "scene": target_scene,
            "jogo": game,
            "perfil_usado": profile,
            "streamings_fechados": close_stream["fechados"],
            "apps_fechados": closed_info["fechados"],
            "abertos": abertos,
            "warnings": avisos,
            "message": " | ".join(partes),
        }

    if action == "jogo_perfil_salvar":
        extra = set(payload_data.keys()) - {"command", "id", "volume", "discord", "brilho", "cena", "fechar_apps"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return GAME_PROFILES.save_profile(
            payload_data.get("id"),
            volume=payload_data.get("volume"),
            discord=payload_data.get("discord", True),
            brilho=payload_data.get("brilho"),
            cena=payload_data.get("cena", "modo_jogo"),
            fechar_apps=payload_data.get("fechar_apps", []),
        )

    if action == "jogo_perfil_excluir":
        extra = set(payload_data.keys()) - {"command", "id"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return GAME_PROFILES.delete_profile(payload_data.get("id"))

    if action == "tela_viva_ligar":
        extra = set(payload_data.keys()) - {"command"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return AMBIENT_DISPLAY.show_now()

    if action == "tela_viva_desligar":
        extra = set(payload_data.keys()) - {"command"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return AMBIENT_DISPLAY.hide_now()

    if action == "tela_viva_configurar":
        extra = set(payload_data.keys()) - {"command", "ativo_ocioso", "minutos_ocioso", "canvas_ics_url", "remover_canvas_ics"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        ok_tv, msg_tv = TELA_VIVA_STORE.update_config(
            ativo_ocioso=payload_data.get("ativo_ocioso"),
            minutos_ocioso=payload_data.get("minutos_ocioso"),
            canvas_ics_url=payload_data.get("canvas_ics_url"),
            remover_canvas_ics=payload_data.get("remover_canvas_ics", False),
        )
        res = TELA_VIVA_STORE.get_public_payload(AMBIENT_DISPLAY.get_runtime_status())
        res["ok"] = ok_tv
        res["message" if ok_tv else "error"] = msg_tv
        return (200 if ok_tv else 400), res

    if action == "tela_viva_item_salvar":
        extra = set(payload_data.keys()) - {"command", "tipo", "titulo", "prazo", "detalhe"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return TELA_VIVA_STORE.save_item(
            payload_data.get("tipo", "tarefa"),
            payload_data.get("titulo"),
            prazo=payload_data.get("prazo", ""),
            detalhe=payload_data.get("detalhe", ""),
        )

    if action == "tela_viva_item_excluir":
        extra = set(payload_data.keys()) - {"command", "tipo", "id"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return TELA_VIVA_STORE.delete_item(payload_data.get("tipo", "tarefa"), payload_data.get("id"))

    if action == "modo_foco_iniciar":
        extra = set(payload_data.keys()) - {"command", "minutos", "volume_spotify", "fechar_distracoes", "abrir_canvas", "confirmado"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return FOCUS_MANAGER.start(
            minutos=payload_data.get("minutos", 45),
            volume_spotify=payload_data.get("volume_spotify", 20),
            fechar_distracoes=payload_data.get("fechar_distracoes", []),
            abrir_canvas=payload_data.get("abrir_canvas", True),
            confirmado=payload_data.get("confirmado", False),
            find_work_apps_fn=find_running_work_apps_for,
        )

    if action == "modo_foco_pausar":
        extra = set(payload_data.keys()) - {"command"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return FOCUS_MANAGER.pause()

    if action == "modo_foco_retomar":
        extra = set(payload_data.keys()) - {"command"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return FOCUS_MANAGER.resume()

    if action == "modo_foco_encerrar":
        extra = set(payload_data.keys()) - {"command"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return FOCUS_MANAGER.stop(completed=False)

    if action == "discord_control":
        extra = set(payload_data.keys()) - {"command"}
        if extra:
            return 400, {
                "ok": False,
                "error": f"campos nao permitidos em {name}: {', '.join(sorted(extra))}",
                "command": name,
            }
        vk_codes = spec.get("vks")
        shortcut_label = str(spec.get("shortcut_label", "")).strip()
        control = str(spec.get("control", "")).strip()
        if not isinstance(vk_codes, list) or not vk_codes:
            return 501, {
                "ok": False,
                "disponivel": False,
                "command": name,
                "short_reason": bridge_features.DISCORD_SHORT_REASON,
                "error": bridge_features.DISCORD_UNAVAILABLE_REASON,
            }
        if not snapshot_processes().get("discord.exe"):
            return 409, {
                "ok": False,
                "disponivel": True,
                "discord_running": False,
                "command": name,
                "error": "Discord nao esta aberto no notebook. Abra o Discord e entre em uma call antes de usar o controle.",
            }
        fg_before = user32.GetForegroundWindow()
        try:
            send_virtual_key_combo(vk_codes, hold_seconds=0.06)
        except Exception as exc:
            return 500, {"ok": False, "command": name, "error": str(exc)}
        fg_after = user32.GetForegroundWindow()
        focus_preserved = fg_before == fg_after
        if control == "mute":
            msg = (
                f"Atalho global de mudo ({shortcut_label}) enviado ao Discord sem tirar o foco da sua tela. "
                "Como o painel nao le o estado do Discord, confira o microfone se precisar."
            )
        elif control == "deafen":
            msg = (
                f"Atalho global de ensurdecer ({shortcut_label}) enviado ao Discord sem tirar o foco da sua tela. "
                "Como o painel nao le o estado do Discord, confira o audio se precisar."
            )
        elif control == "disconnect":
            msg = f"Atalho global para sair da call ({shortcut_label}) enviado ao Discord sem tirar o foco da sua tela."
        else:
            msg = f"Atalho global ({shortcut_label}) enviado ao Discord."
        return 200, {
            "ok": True,
            "command": name,
            "control": control,
            "disponivel": True,
            "discord_running": True,
            "state_confirmed": False,
            "focus_preserved": focus_preserved,
            "shortcut_label": shortcut_label,
            "message": msg,
        }

    if action == "avisos_configurar":
        extra = set(payload_data.keys()) - {"command", "tipos", "silencio_ativo", "silencio_inicio", "silencio_fim"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        ok_cfg, msg_cfg, cur_cfg = ALERT_MANAGER.set_config(
            payload_data.get("tipos"),
            silencio_ativo=payload_data.get("silencio_ativo"),
            silencio_inicio=payload_data.get("silencio_inicio"),
            silencio_fim=payload_data.get("silencio_fim"),
        )
        return (200 if ok_cfg else 400), {
            "ok": ok_cfg,
            "command": name,
            "config": cur_cfg,
            "quiet_hours": ALERT_MANAGER.get_quiet_hours(),
            "message" if ok_cfg else "error": msg_cfg,
        }

    if action == "clipboard_ler":
        extra = set(payload_data.keys()) - {"command"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        try:
            res = win_system.get_clipboard_text(CONFIG_MAX_TEXT_CHARS)
            res["command"] = name
            return 200, res
        except Exception as exc:
            return 500, {"ok": False, "command": name, "error": str(exc)}

    if action == "download_iniciar":
        extra = set(payload_data.keys()) - {"command", "url", "max_mb", "confirmar_bloqueado"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        confirmar = payload_data.get("confirmar_bloqueado", False)
        return DOWNLOAD_MANAGER.start_download(
            payload_data.get("url"),
            max_mb=payload_data.get("max_mb"),
            confirmar_bloqueado=confirmar,
        )

    if action == "download_pausar":
        extra = set(payload_data.keys()) - {"command", "id"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return DOWNLOAD_MANAGER.pause(payload_data.get("id"))

    if action == "download_retomar":
        extra = set(payload_data.keys()) - {"command", "id"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return DOWNLOAD_MANAGER.resume(payload_data.get("id"))

    if action == "download_cancelar":
        extra = set(payload_data.keys()) - {"command", "id"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return DOWNLOAD_MANAGER.cancel(payload_data.get("id"))

    if action == "download_remover":
        extra = set(payload_data.keys()) - {"command", "id"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return DOWNLOAD_MANAGER.remove(payload_data.get("id"))

    if action == "capturar_tela":
        extra = set(payload_data.keys()) - {"command", "monitor", "confirmado", "destino", "nota_texto"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return CAPTURE_MANAGER.capture_screenshot(
            get_monitors(),
            target=payload_data.get("monitor", "principal"),
            confirmado=payload_data.get("confirmado", False),
            destino=payload_data.get("destino", "capturas"),
            nota_texto=payload_data.get("nota_texto"),
            friendly_name_fn=_friendly_app_name_for_hwnd,
        )

    if action == "gravacao_iniciar":
        extra = set(payload_data.keys()) - {"command", "monitor", "duracao", "confirmado"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        default_sec = int(spec.get("default_seconds", screen_capture.DEFAULT_REC_SECONDS))
        return CAPTURE_MANAGER.start_recording(
            get_monitors(),
            target=payload_data.get("monitor", "principal"),
            duracao=payload_data.get("duracao", default_sec),
            confirmado=payload_data.get("confirmado", False),
            friendly_name_fn=_friendly_app_name_for_hwnd,
        )

    if action == "gravacao_parar":
        extra = set(payload_data.keys()) - {"command"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return CAPTURE_MANAGER.stop_recording()

    if action == "captura_excluir":
        extra = set(payload_data.keys()) - {"command", "id"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return CAPTURE_MANAGER.delete_capture(payload_data.get("id"))

    if action == "rotina_salvar":
        extra = set(payload_data.keys()) - {"command", "id", "nome", "dias", "horario", "cena", "ativa", "minutos_dormir"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return ROUTINE_MANAGER.save_routine(payload_data)

    if action == "rotina_alternar":
        extra = set(payload_data.keys()) - {"command", "id", "ativa"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return ROUTINE_MANAGER.toggle_routine(payload_data.get("id"), payload_data.get("ativa"))

    if action == "rotina_excluir":
        extra = set(payload_data.keys()) - {"command", "id"}
        if extra:
            return 400, {"ok": False, "error": f"campos nao permitidos: {', '.join(sorted(extra))}", "command": name}
        return ROUTINE_MANAGER.delete_routine(payload_data.get("id"))

    if action == "modo_estudo":
        capture_undo_snapshot()
        win_system.set_keep_awake(False)
        br_res = _restore_brightness_if_dimmed()
        close_stream = close_all_streamings()
        abertos = []
        erros = list(close_stream.get("avisos", []))
        canvas_url, err = validate_https_url(spec.get("canvas_url", "https://canvas.exemplo.edu.br"))
        chrome_profile = str(spec.get("chrome_profile", "Default")).strip() or "Default"
        canvas_status = "desconhecido"
        canvas_titulo = ""
        canvas_monitor = ""
        aviso_login = ""

        if err:
            erros.append(f"Canvas: {err}")
        else:
            before_hwnds = set(list_visible_windows_for_processes(get_browser_process_names()).keys())
            ok, msg = open_url_in_chrome(canvas_url, new_window=True, profile_directory=chrome_profile)
            if ok:
                abertos.append(f"Canvas ({canvas_url}, perfil {chrome_profile})")
                monitors = get_monitors()
                primary_mon = next((m for m in monitors if m["primary"]), None)
                win = wait_for_streaming_window(
                    get_browser_process_names(), before_hwnds, timeout_seconds=8.0, allow_existing_match=False
                )
                if win:
                    if primary_mon:
                        time.sleep(0.2)
                        placed = move_window_to_monitor_maximized(win["hwnd"], primary_mon)
                        canvas_monitor = placed.get("monitor", primary_mon["device"])
                    # Aguarda o titulo assentar apos possiveis redirecionamentos (sem digitar senha nem travar).
                    transitional_hints = (
                        "sem título",
                        "sem titulo",
                        "untitled",
                        "nova guia",
                        "new tab",
                        "carregando",
                        "loading",
                        "redirecionando",
                        "redirecting",
                        "canvas.exemplo.edu.br",
                        "sso.canvaslms.com",
                    )
                    poll_end = time.monotonic() + 6.5
                    last_t = ""
                    stable_since = time.monotonic()
                    while time.monotonic() < poll_end:
                        if not user32.IsWindow(win["hwnd"]):
                            break
                        cur_t = get_window_title(win["hwnd"]).strip()
                        if cur_t != last_t:
                            last_t = cur_t
                            stable_since = time.monotonic()
                        tl = cur_t.lower()
                        if cur_t and any(k in tl for k in ("painel de controle", "dashboard", "disciplinas")):
                            break
                        is_trans = (not cur_t) or any(h in tl for h in transitional_hints)
                        if not is_trans and (time.monotonic() - stable_since) >= 1.8:
                            break
                        time.sleep(0.3)

                    canvas_titulo = _summarize_title(last_t, 90)
                    tl = last_t.lower()
                    if any(k in tl for k in ("painel de controle", "dashboard", "disciplinas", "courses", "página inicial")):
                        canvas_status = "logado"
                    elif any(k in tl for k in ("microsoft", "entrar na sua conta", "sign in to your account", "escolha uma conta", "pick an account", "entrar -")):
                        canvas_status = "login_microsoft"
                        aviso_login = (
                            "Sessao do Canvas expirou e caiu na tela de login da Microsoft. "
                            "Faca login manualmente no Chrome marcando 'Manter conectado' (a ponte nao guarda nem digita senha)."
                        )
                    elif any(k in tl for k in ("log in to canvas", "login", "discovery", "aluno")):
                        canvas_status = "escolha_aluno_ou_login"
                        aviso_login = (
                            "Sessao do Canvas expirou e caiu na tela de escolha de perfil/login do Canvas ('Log in to Canvas'). "
                            "Entre novamente no Chrome pela sua conta institucional para renovar a sessao."
                        )
                    else:
                        canvas_status = "aberto"
                else:
                    erros.append("janela do Chrome para o Canvas nao apareceu a tempo de verificar monitor/login")
            else:
                erros.append(f"Canvas: {msg}")

        for cmd_name in spec.get("open_commands", []):
            ok, msg = open_named_command(cmd_name)
            if ok:
                abertos.append(cmd_name)
            else:
                erros.append(f"{cmd_name}: {msg}")

        study_vol = int(spec.get("study_volume_percent", 25))
        vol_msg = ""
        try:
            win_audio.set_volume_percent(study_vol)
            vol_msg = f"volume ajustado para {study_vol}%"
        except Exception as exc:
            erros.append(f"volume: {exc}")

        with SCENE_LOCK:
            ACTIVE_SCENE = "modo_estudo"

        partes = [f"Modo estudo: abertos [{', '.join(abertos) or 'nenhum'}]"]
        if canvas_monitor:
            partes.append(f"Canvas no monitor principal ({canvas_monitor})")
        if canvas_status == "logado":
            partes.append("Canvas logado no painel de disciplinas")
        elif aviso_login:
            partes.append(f"ATENCAO LOGIN: {aviso_login}")
        elif canvas_titulo:
            partes.append(f"pagina aberta: {canvas_titulo}")
        if close_stream["fechados"]:
            partes.append(f"streamings fechados: {', '.join(close_stream['fechados'])}")
        if vol_msg:
            partes.append(vol_msg)
        if br_res and br_res.get("ok"):
            partes.append(br_res["message"])
        if erros:
            partes.append(f"avisos: {'; '.join(erros)}")
        return 200, {
            "ok": True,
            "command": name,
            "scene": "modo_estudo",
            "canvas_url": canvas_url,
            "chrome_profile": chrome_profile,
            "canvas_status": canvas_status,
            "canvas_titulo": canvas_titulo,
            "canvas_monitor": canvas_monitor,
            "aviso_login": aviso_login,
            "streamings_fechados": close_stream["fechados"],
            "abertos": abertos,
            "volume_percent": study_vol,
            "erros": erros,
            "message": " | ".join(partes),
        }

    if action == "modo_jogo":
        capture_undo_snapshot()
        win_system.set_keep_awake(False)
        br_res = _restore_brightness_if_dimmed()
        close_stream = close_all_streamings()
        close_res = close_allowed_apps()
        abertos = []
        erros = list(close_stream.get("avisos", [])) + list(close_res["erros"])

        for cmd_name in spec.get("open_commands", []):
            ok, msg = open_named_command(cmd_name)
            if ok:
                abertos.append(cmd_name)
            else:
                erros.append(f"{cmd_name}: {msg}")

        with SCENE_LOCK:
            ACTIVE_SCENE = "modo_jogo"
        eq_ctx = _apply_context_eq_if_enabled("modo_jogo")

        aviso_nitrosense = (
            "NitroSense aberto. A troca automatica da ventoinha para Desempenho nao esta "
            "automatizada porque o NitroSense 5.0 nao tem CLI publica e o WMI Acer exige "
            "Administrador + codigos proprietarios; selecione o modo na janela do NitroSense."
        )

        all_closed = close_stream["fechados"] + close_res["fechados"]
        partes = [
            f"Fechados: {', '.join(all_closed) or 'nenhum'}",
            f"Nao estavam abertos: {', '.join(close_res['nao_abertos']) or 'nenhum'}",
            f"Abertos: {', '.join(abertos) or 'nenhum'}",
        ]
        if eq_ctx and eq_ctx.get("aplicado_no_peace"):
            partes.append(f"EQ P40i: {eq_ctx.get('label')}")
        if br_res and br_res.get("ok"):
            partes.append(br_res["message"])
        if erros:
            partes.append(f"Erros: {'; '.join(erros)}")

        return 200, {
            "ok": len(erros) == 0,
            "command": name,
            "scene": "modo_jogo",
            "streamings_fechados": close_stream["fechados"],
            "fechados": all_closed,
            "fechados_educadamente": close_res["fechados_educadamente"],
            "fechados_forcadamente": close_res["fechados_forcadamente"],
            "nao_abertos": close_res["nao_abertos"],
            "abertos": abertos,
            "aviso_nitrosense": aviso_nitrosense,
            "erros": erros,
            "message": " | ".join(partes),
        }

    return 400, {"ok": False, "error": "action desconhecida", "command": name}


class BridgeServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if sys.stderr is not None:
            try:
                sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))
            except Exception:
                pass

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, status, html_bytes):
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html_bytes)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(html_bytes)

    def send_static_file(self, file_path, content_type, cache_control, sw_scope=None):
        if not file_path.exists():
            self.send_json(404, {"ok": False, "error": "arquivo nao encontrado"})
            return
        body = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if sw_scope:
            self.send_header("Service-Worker-Allowed", sw_scope)
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        if not TOKEN:
            return False
        sent = self.headers.get("X-Chulapito-Token", "")
        return secrets.compare_digest(sent.encode("utf-8"), TOKEN.encode("utf-8"))

    def do_GET(self):
        if onboarding.is_funnel_request(self):
            self.send_json(403, {"ok": False, "error": "Conexao publica bloqueada. Use apenas a rede privada."})
            return
        path = urllib.parse.urlsplit(self.path).path
        if path == "/health":
            self.send_json(200, {"ok": True, "service": "chulapito-pc-bridge", "version": APP_VERSION})
            return
        if path in ("/painel", "/painel/"):
            qs_p = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if any(k in qs_p for k in ("token", "setup", "bootstrap", "parear", "code", "codigo")):
                self.send_json(400, {"ok": False, "error": "nao envie codigo ou chave pela query string; use o fragmento #"})
                return
            if not PANEL_PATH.exists():
                self.send_json(404, {"ok": False, "error": "painel.html nao encontrado"})
                return
            self.send_html(200, PANEL_PATH.read_bytes())
            return
        static_spec = STATIC_PWA_FILES.get(path)
        if static_spec:
            file_path, content_type, cache_control, sw_scope = static_spec
            self.send_static_file(file_path, content_type, cache_control, sw_scope)
            return
        if path == "/commands":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, {"ok": True, "commands": sorted(COMMANDS.keys())})
            return
        if path == "/estado":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, build_live_state())
            return
        if path == "/apps":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, list_open_apps_for_api())
            return
        if path == "/jogos":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            data_j = bridge_features.scan_installed_steam_games()
            perfis = GAME_PROFILES.list_profiles()
            for g in data_j.get("jogos", []):
                g["perfil"] = perfis.get(g.get("id"))
            data_j["perfis"] = perfis
            data_j["closable_apps"] = [
                {"label": str(it.get("label", it.get("process", ""))), "process": str(it.get("process", ""))}
                for it in CLOSABLE_APPS
                if isinstance(it, dict) and str(it.get("process", "")).strip().lower() not in PROTECTED_PROCESSES
            ]
            self.send_json(200, data_j)
            return
        if path == "/jogos/perfis":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, {
                "ok": True,
                "perfis": GAME_PROFILES.list_profiles(),
                "closable_apps": [
                    {"label": str(it.get("label", it.get("process", ""))), "process": str(it.get("process", ""))}
                    for it in CLOSABLE_APPS
                    if isinstance(it, dict) and str(it.get("process", "")).strip().lower() not in PROTECTED_PROCESSES
                ],
            })
            return
        if path == "/tela-viva":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, TELA_VIVA_STORE.get_public_payload(AMBIENT_DISPLAY.get_runtime_status()))
            return
        if path == "/foco":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, FOCUS_MANAGER.get_status())
            return
        if path == "/saude":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, _get_health_full())
            return
        if path == "/intencoes":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, etapa4_features.build_intent_catalog(COMMANDS))
            return
        if path == "/audio":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, _get_audio_full())
            return
        if path == "/baterias":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, _get_batteries_full())
            return
        if path in ("/convidado/sessoes", "/convidados"):
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, {
                "ok": True,
                "sessoes": GUEST_MANAGER.list_sessions(),
                "comandos_permitidos": sorted(etapa4_features.GUEST_ALLOWED_COMMANDS),
            })
            return
        if path in ("/convidado", "/convidado/", "/convidado/painel"):
            qs_g = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if "code" in qs_g or "codigo" in qs_g:
                self.send_json(400, {"ok": False, "error": "nao envie codigo pela URL; use #code= ou digite na tela"})
                return
            if not CONVIDADO_PATH.exists():
                self.send_json(404, {"ok": False, "error": "pagina convidado nao encontrada"})
                return
            body_g = CONVIDADO_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body_g)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body_g)
            return
        if path == "/convidado/estado":
            guest_code = self.headers.get("X-Chulapito-Guest", "")
            client_ip = self.client_address[0] if self.client_address else "local"
            gst, gsess, gerr = GUEST_MANAGER.authenticate(guest_code, client_ip=client_ip)
            if gst != 200 or not gsess:
                self.send_json(gst, {"ok": False, "error": gerr})
                return
            try:
                aud = win_audio.get_audio_state()
            except Exception:
                aud = {"percent": None, "muted": False}
            try:
                mid = win_system.get_media_session(force_refresh=False)
            except Exception:
                mid = {"active": False}
            self.send_json(200, {
                "ok": True,
                "rotulo": gsess["rotulo"],
                "expira_em": gsess["expira_em"],
                "expires_in_sec": gsess["expires_in_sec"],
                "volume": aud.get("percent"),
                "muted": bool(aud.get("muted", False)),
                "midia_basica": {
                    "active": bool(mid.get("active", False)),
                    "status": mid.get("status", ""),
                    "app": mid.get("app", ""),
                },
            })
            return
        if path.startswith("/steam-capa/"):
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            game_id = path[len("/steam-capa/"):]
            cover_path, ctype = bridge_features.resolve_steam_cover_path(game_id)
            if not cover_path or not ctype:
                self.send_json(404, {"ok": False, "error": "capa local nao encontrada"})
                return
            self.send_static_file(cover_path, ctype, "private, max-age=3600")
            return
        if path == "/avisos":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            inc_recent = qs.get("recentes", ["0"])[0] in ("1", "true", "sim")
            since_raw = qs.get("desde", [None])[0]
            since_id = None
            if since_raw is not None and since_raw != "":
                try:
                    since_id = max(0, int(since_raw))
                except ValueError:
                    self.send_json(400, {"ok": False, "error": "parametro desde deve ser inteiro"})
                    return
            self.send_json(200, ALERT_MANAGER.read_new_alerts(include_recent=inc_recent, since_id=since_id))
            return
        if path == "/clipboard":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            try:
                self.send_json(200, win_system.get_clipboard_text(CONFIG_MAX_TEXT_CHARS))
            except Exception as exc:
                self.send_json(500, {"ok": False, "error": str(exc)})
            return
        if path == "/downloads":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, DOWNLOAD_MANAGER.list_downloads())
            return
        if path == "/capturas":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, CAPTURE_MANAGER.list_captures())
            return
        if path.startswith("/captura/"):
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            cap_id = path[len("/captura/"):]
            fpath, ctype, fname = CAPTURE_MANAGER.resolve_capture_file(cap_id)
            if not fpath or not ctype:
                self.send_json(404, {"ok": False, "error": "captura nao encontrada"})
                return
            file_size = fpath.stat().st_size
            range_hdr = self.headers.get("Range")
            if range_hdr and range_hdr.startswith("bytes="):
                m_r = re.match(r"bytes=(\d*)-(\d*)", range_hdr.strip())
                if m_r:
                    start_s, end_s = m_r.group(1), m_r.group(2)
                    start_b = int(start_s) if start_s else 0
                    end_b = int(end_s) if end_s else file_size - 1
                    end_b = min(end_b, file_size - 1)
                    if 0 <= start_b <= end_b < file_size:
                        chunk_len = (end_b - start_b) + 1
                        with fpath.open("rb") as fh:
                            fh.seek(start_b)
                            body = fh.read(chunk_len)
                        self.send_response(206)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(body)))
                        self.send_header("Content-Range", f"bytes {start_b}-{end_b}/{file_size}")
                        self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Cache-Control", "no-store, private")
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.send_header("Content-Disposition", f'inline; filename="{fname}"')
                        self.end_headers()
                        self.wfile.write(body)
                        return
            body = fpath.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store, private")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Disposition", f'inline; filename="{fname}"')
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/despertares":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            flt = qs.get("filtro", ["todos"])[0]
            self.send_json(200, WAKE_MONITOR.list_wakes(filtro=flt))
            return
        if path == "/rotinas":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, ROUTINE_MANAGER.list_routines())
            return
        if path == "/historico":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, {"ok": True, "online_desde": SERVER_STARTED_AT, "items": win_system.get_history(80)})
            return
        if path == "/onboarding/detectar":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            mons = get_monitors()
            self.send_json(200, onboarding.build_onboarding_detection(CONFIG, monitors_count=len(mons), port=PORT))
            return
        if path == "/espelho/status":
            qs_m = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if any(k in qs_m for k in ("token", "ticket", "key", "auth", "code", "codigo", "session", "secret")):
                self.send_json(400, {"ok": False, "error": "nao envie chave ou ticket pela URL"})
                return
            if onboarding.is_funnel_request(self):
                self.send_json(403, {"ok": False, "error": "Conexao publica bloqueada. Use apenas a rede privada."})
                return
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(200, MIRROR_MANAGER.get_status())
            return
        if path == "/espelho/ws":
            qs_ws = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if any(k in qs_ws for k in ("token", "ticket", "key", "auth", "code", "codigo", "session", "secret")):
                self.send_json(400, {"ok": False, "error": "nao envie chave ou ticket pela URL; autentique no primeiro frame"})
                return
            if onboarding.is_funnel_request(self):
                self.send_json(403, {"ok": False, "error": "Conexao publica bloqueada. Use apenas a rede privada."})
                return
            origin = str(self.headers.get("Origin") or "").strip()
            host_hdr = str(self.headers.get("Host") or "").strip().lower()
            if origin:
                orig_host = urllib.parse.urlsplit(origin).netloc.lower()
                if not orig_host or orig_host != host_hdr:
                    self.send_json(403, {"ok": False, "error": "origem nao permitida"})
                    return
            upgrade = str(self.headers.get("Upgrade") or "").strip().lower()
            ws_key = str(self.headers.get("Sec-WebSocket-Key") or "").strip()
            if upgrade != "websocket" or not ws_key:
                self.send_json(400, {"ok": False, "error": "cabecalhos WebSocket invalidos"})
                return
            accept_val = mirror_stream.ws_compute_accept(ws_key)
            resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept_val}\r\n"
                "Cache-Control: no-store\r\n"
                "X-Content-Type-Options: nosniff\r\n\r\n"
            ).encode("ascii")
            self.protocol_version = "HTTP/1.1"
            self.close_connection = True
            self.connection.sendall(resp)
            fwd = str(self.headers.get("X-Forwarded-For") or self.headers.get("Tailscale-User-Login") or "")
            client_key = f"{self.client_address[0] if self.client_address else 'local'}|{fwd[:64]}"
            MIRROR_MANAGER.serve_websocket(self.connection, client_key=client_key)
            return
        if path == "/diagnostico":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            self.send_json(
                200,
                onboarding.build_diagnostics_report(
                    cfg=CONFIG,
                    token_path=TOKEN_PATH,
                    token_loaded=bool(TOKEN),
                    panel_path=PANEL_PATH,
                    port=PORT,
                    uptime_sec=int(time.monotonic() - SERVER_STARTED_MONO),
                    version=APP_VERSION,
                    mirror_diag_item=MIRROR_MANAGER.get_diagnostics_item(),
                ),
            )
            return
        if path == "/atualizacao":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            qs_u = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            force_chk = str(qs_u.get("forcar", ["0"])[0]).strip() in ("1", "true", "sim")
            self.send_json(200, BRIDGE_UPDATER.check_for_update(force=force_chk))
            return
        # --- v2.2.0 GET Routes ---
        if path in ("/clipboard/imagem", "/upload/destinos", "/layouts-janelas", "/monitor-externo/ddc", "/replay/status", "/phonecam/status", "/steam/downloads", "/aba-ativa", "/ia-local/status", "/gatilhos", "/ps5", "/ps5/midia"):
            qs_v = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if any(k in qs_v for k in ("token", "ticket", "key", "auth", "code", "codigo", "session", "secret")):
                self.send_json(400, {"ok": False, "error": "nao envie chave ou ticket pela URL"})
                return
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            if path == "/clipboard/imagem":
                meta_only = str(qs_v.get("meta", ["0"])[0]) in ("1", "true")
                conf_lg = str(qs_v.get("confirmar", ["0"])[0]) in ("1", "true")
                st_c, out_c, hdrs_c = clipboard_image.read_clipboard_image(confirm_large=conf_lg, meta_only=meta_only)
                if isinstance(out_c, bytes):
                    self.send_response(st_c)
                    for hk, hv in hdrs_c.items():
                        self.send_header(hk, hv)
                    self.send_header("Content-Length", str(len(out_c)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(out_c)
                else:
                    self.send_json(st_c, out_c)
                return
            if path == "/upload/destinos":
                self.send_json(200, UPLOAD_MANAGER.get_destinations_info())
                return
            if path == "/layouts-janelas":
                self.send_json(200, LAYOUT_MANAGER.list_layouts())
                return
            if path == "/monitor-externo/ddc":
                self.send_json(200, EXT_MON_DDC.get_status())
                return
            if path == "/replay/status":
                self.send_json(200, REPLAY_MANAGER.get_status())
                return
            if path == "/phonecam/status":
                self.send_json(200, PHONE_CAM_MANAGER.get_status(PORT))
                return
            if path == "/steam/downloads":
                steam_on = bool(snapshot_processes().get("steam.exe"))
                self.send_json(200, bridge_features.get_steam_downloads_status(steam_running=steam_on))
                return
            if path == "/aba-ativa":
                st_t, res_t = run_command("aba_viajante_ler", {})
                self.send_json(st_t, res_t)
                return
            if path == "/ia-local/status":
                self.send_json(200, screen_summary.probe_local_ai_status())
                return
            if path == "/gatilhos":
                self.send_json(200, TRIGGER_MANAGER.list_triggers())
                return
            if path == "/ps5":
                force_p = str(qs_v.get("forcar", ["0"])[0]) in ("1", "true")
                self.send_json(200, PS5_MANAGER.get_full_status(force=force_p))
                return
            if path == "/ps5/midia":
                self.send_json(200, PS5_MANAGER.list_media())
                return
        if path.startswith("/ps5/midia/"):
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            mid = path.split("/ps5/midia/", 1)[1].strip()
            fp = PS5_MANAGER.resolve_media_path(mid)
            if not fp:
                self.send_json(404, {"ok": False, "error": "midia nao encontrada"})
                return
            ct_map = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".mp4": "video/mp4", ".webm": "video/webm"}
            data_m = fp.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ct_map.get(fp.suffix.lower(), "application/octet-stream"))
            self.send_header("Content-Length", str(len(data_m)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data_m)
            return
        if path == "/phonecam/ws":
            qs_pc = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if any(k in qs_pc for k in ("token", "ticket", "key", "auth", "code", "codigo")):
                self.send_json(400, {"ok": False, "error": "nao envie chave ou ticket pela URL"})
                return
            origin = str(self.headers.get("Origin") or "").strip()
            host_hdr = str(self.headers.get("Host") or "").strip().lower()
            if origin and urllib.parse.urlsplit(origin).netloc.lower() != host_hdr:
                self.send_json(403, {"ok": False, "error": "origem nao permitida"})
                return
            ws_key = str(self.headers.get("Sec-WebSocket-Key") or "").strip()
            if str(self.headers.get("Upgrade") or "").strip().lower() != "websocket" or not ws_key:
                self.send_json(400, {"ok": False, "error": "cabecalhos WebSocket invalidos"})
                return
            accept_val = mirror_stream.ws_compute_accept(ws_key)
            resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept_val}\r\n"
                "Cache-Control: no-store\r\n\r\n"
            ).encode("ascii")
            self.protocol_version = "HTTP/1.1"
            self.close_connection = True
            self.connection.sendall(resp)
            PHONE_CAM_MANAGER.serve_websocket(self.connection)
            return
        if path in ("/phonecam/feed.mjpeg", "/phonecam/local-preview"):
            if not onboarding.is_strict_direct_localhost(self, PORT):
                self.send_json(403, {"ok": False, "error": "Acesso local exclusivo deste notebook."})
                return
            qs_f = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if not PHONE_CAM_MANAGER.validate_feed_key(str(qs_f.get("k", [""])[0])):
                self.send_json(410, {"ok": False, "error": "Sessao de camera encerrada ou chave invalida."})
                return
            if path == "/phonecam/local-preview":
                key_esc = urllib.parse.quote(str(qs_f.get("k", [""])[0]))
                html_b = f"<!DOCTYPE html><html><body style='margin:0;background:#000;display:flex;align-items:center;justify-content:center;height:100vh'><img src='/phonecam/feed.mjpeg?k={key_esc}' style='max-width:100%;max-height:100%'/></body></html>".encode("utf-8")
                self.send_html(200, html_b)
                return
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while PHONE_CAM_MANAGER.validate_feed_key(str(qs_f.get("k", [""])[0])):
                    jpg = PHONE_CAM_MANAGER.get_latest_jpeg(wait_timeout=1.0)
                    if jpg:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
                        self.wfile.flush()
                    time.sleep(0.03)
            except Exception:
                pass
            return
        self.send_json(404, {"ok": False, "error": "rota nao encontrada"})

    def do_POST(self):
        if onboarding.is_funnel_request(self):
            self.send_json(403, {"ok": False, "error": "Conexao publica bloqueada. Use apenas a rede privada."})
            return
        path = urllib.parse.urlsplit(self.path).path
        if path == "/clipboard/imagem":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError:
                self.send_json(400, {"ok": False, "error": "Content-Length invalido"})
                return
            if length <= 0 or length > clipboard_image.MAX_CLIPBOARD_PNG_BYTES:
                self.send_json(413 if length > clipboard_image.MAX_CLIPBOARD_PNG_BYTES else 400, {"ok": False, "error": "Tamanho de imagem invalido (max 10 MB)."})
                return
            raw_img = self.rfile.read(length)
            conf_lg = self.headers.get("X-Confirm-Large", "0") == "1"
            st_i, res_i = clipboard_image.write_clipboard_image(raw_img, confirm_large=conf_lg)
            self.send_json(st_i, res_i)
            return
        if path == "/setup/bootstrap":
            if not onboarding.is_strict_direct_localhost(self, PORT):
                self.send_json(403, {"ok": False, "error": "A configuracao automatica inicial funciona somente direto neste notebook."})
                return
            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError:
                self.send_json(400, {"ok": False, "error": "Content-Length invalido"})
                return
            if length <= 0 or length > 1024:
                self.send_json(400, {"ok": False, "error": "requisicao invalida"})
                return
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                self.send_json(400, {"ok": False, "error": "json invalido"})
                return
            code = data.get("code", "") if isinstance(data, dict) else ""
            client_ip = self.client_address[0] if self.client_address else "127.0.0.1"
            st, ok, msg = PAIRING_MANAGER.consume_localhost_bootstrap(code, client_ip=client_ip)
            if not ok:
                self.send_json(st, {"ok": False, "error": msg})
                return
            self.send_json(200, {"ok": True, "token": TOKEN, "onboarding_concluido": onboarding.is_onboarding_completed(CONFIG)})
            return
        if path == "/setup/parear":
            if onboarding.is_funnel_request(self):
                self.send_json(403, {"ok": False, "error": "Conexao publica bloqueada. Use apenas a rede privada."})
                return
            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError:
                self.send_json(400, {"ok": False, "error": "Content-Length invalido"})
                return
            if length <= 0 or length > 1024:
                self.send_json(400, {"ok": False, "error": "requisicao invalida"})
                return
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                self.send_json(400, {"ok": False, "error": "json invalido"})
                return
            code = data.get("code", "") if isinstance(data, dict) else ""
            fwd = str(self.headers.get("X-Forwarded-For") or self.headers.get("Tailscale-User-Login") or "")
            client_key = f"{self.client_address[0] if self.client_address else 'local'}|{fwd[:64]}"
            st, ok, msg = PAIRING_MANAGER.consume_phone_pairing(code, client_key=client_key)
            if not ok:
                self.send_json(st, {"ok": False, "error": msg})
                return
            self.send_json(200, {"ok": True, "token": TOKEN, "nome_notebook": onboarding.get_notebook_name(CONFIG)})
            return
        if path == "/convidado/command":
            guest_code = self.headers.get("X-Chulapito-Guest", "")
            client_ip = self.client_address[0] if self.client_address else "local"
            gst, gsess, gerr = GUEST_MANAGER.authenticate(guest_code, client_ip=client_ip)
            if gst != 200 or not gsess:
                self.send_json(gst, {"ok": False, "error": gerr})
                return
            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError:
                self.send_json(400, {"ok": False, "error": "Content-Length invalido"})
                return
            if length <= 0 or length > 2048:
                self.send_json(400, {"ok": False, "error": "corpo invalido"})
                return
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                self.send_json(400, {"ok": False, "error": "json invalido"})
                return
            if not isinstance(data, dict):
                self.send_json(400, {"ok": False, "error": "json invalido"})
                return
            cmd_name = data.get("command")
            if not isinstance(cmd_name, str) or not cmd_name.strip():
                self.send_json(400, {"ok": False, "error": "campo command obrigatorio"})
                return
            cmd_name = cmd_name.strip()
            if not GUEST_MANAGER.is_command_allowed(cmd_name):
                self.send_json(403, {"ok": False, "error": "comando nao permitido no modo convidado"})
                return
            status, payload = run_command(cmd_name, payload_data=data)
            win_system.record_history(
                f"convidado:{cmd_name}",
                status < 400 and payload.get("ok", False),
                f"uso de convidado: {cmd_name}",
            )
            self.send_json(status, payload)
            return
        if path == "/enviar-arquivo":
            if not self.authorized():
                self.send_json(401, {"ok": False, "error": "token invalido"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError:
                self.send_json(400, {"ok": False, "error": "Content-Length invalido"})
                return
            if length <= 0:
                self.send_json(400, {"ok": False, "error": "arquivo vazio"})
                return
            if length > CONFIG_MAX_UPLOAD_BYTES:
                mb = CONFIG_MAX_UPLOAD_BYTES // (1024 * 1024)
                self.send_json(413, {"ok": False, "error": f"arquivo excede o limite de {mb} MB"})
                return
            raw_bytes = self.rfile.read(length)
            raw_fname = self.headers.get("X-File-Name", "")
            dest_hdr = self.headers.get("X-Upload-Destination", "").strip().lower()
            if dest_hdr:
                conf_open = self.headers.get("X-Confirm-Open", "0") == "1"
                status, payload = UPLOAD_MANAGER.save_upload(raw_fname, raw_bytes, destination=dest_hdr, confirm_open=conf_open)
            else:
                status, payload = sanitize_and_save_upload(raw_fname, raw_bytes)
            self.send_json(status, payload)
            return
        if path != "/command":
            self.send_json(404, {"ok": False, "error": "rota nao encontrada"})
            return
        if not self.authorized():
            self.send_json(401, {"ok": False, "error": "token invalido"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            self.send_json(400, {"ok": False, "error": "Content-Length invalido"})
            return
        if length < 0:
            self.send_json(400, {"ok": False, "error": "Content-Length invalido"})
            return
        if length > MAX_BODY_BYTES:
            self.send_json(413, {"ok": False, "error": "payload muito grande"})
            return
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            self.send_json(400, {"ok": False, "error": "json invalido"})
            return
        if not isinstance(data, dict):
            self.send_json(400, {"ok": False, "error": "json deve ser um objeto"})
            return
        raw_name = data.get("command")
        if not isinstance(raw_name, str) or not raw_name.strip():
            self.send_json(400, {"ok": False, "error": "campo command obrigatorio"})
            return
        name = raw_name.strip()
        status, payload = run_command(name, payload_data=data)
        if name not in (
            "mouse_mover",
            "historico_limpar",
            "espelho_iniciar",
            "espelho_parar",
            "espelho_pausar",
            "espelho_retomar",
            "espelho_configurar",
            "espelho_ticket",
            "espelho_audio_alternar",
            "espelho_mover",
            "espelho_clicar",
            "espelho_arrastar",
            "espelho_rolar",
            "espelho_digitar",
            "espelho_tecla",
        ):
            win_system.record_history(name, status < 400 and payload.get("ok", False), safe_history_summary(name, payload))
        self.send_json(status, payload)


ALERT_MANAGER = bridge_features.AlertManager()
DOWNLOAD_MANAGER = download_manager.DownloadManager(
    DOWNLOADS_DIR,
    BLOCKED_FILE_EXTENSIONS,
    state_path=BASE / "downloads_state.json",
    alert_manager=ALERT_MANAGER,
)
CAPTURE_MANAGER = screen_capture.ScreenCaptureManager(
    DOWNLOADS_DIR / "Capturas",
    bridge_base_dir=BASE,
    state_path=BASE / "capturas_index.json",
)
def _get_active_scene_name():
    with SCENE_LOCK:
        return ACTIVE_SCENE

PS5_MANAGER = ps5_bridge.PS5Manager(
    data_dir=DATA_DIR,
    downloads_dir=DOWNLOADS_DIR,
    dualsense_fn=dualsense_hid.read_dualsense_batteries,
    restrict_acl_fn=onboarding.restrict_token_file_acl,
)
UPLOAD_MANAGER = upload_manager.UploadDestinationManager(
    downloads_dir=DOWNLOADS_DIR,
    blocked_exts=BLOCKED_FILE_EXTENSIONS,
    bridge_dirs=[BASE, DATA_DIR],
    marked_dir=CONFIG.get("marked_upload_dir", ""),
)
LAYOUT_MANAGER = window_layouts.WindowLayoutManager(
    store_path=DATA_DIR / "layouts_janelas.json",
    get_monitors_fn=get_monitors,
)
EXT_MON_DDC = monitor_ddc.ExternalMonitorController(get_monitors_fn=get_monitors)
REPLAY_MANAGER = replay_buffer.ReplayBufferManager(
    base_dir=BASE,
    capture_manager=CAPTURE_MANAGER,
    get_monitors_fn=get_monitors,
)
PHONE_CAM_MANAGER = phone_cam.PhoneCamManager()
TRIGGER_MANAGER = physical_triggers.PhysicalTriggerManager(
    store_path=DATA_DIR / "gatilhos_fisicos.json",
    run_command_fn=run_command,
)

MIRROR_MANAGER = mirror_stream.MirrorManager(
    base_dir=BASE,
    get_monitors_fn=get_monitors,
    get_active_scene_fn=_get_active_scene_name,
    is_sunshine_installed_fn=is_sunshine_installed,
    is_sunshine_running_fn=is_sunshine_running,
    get_recording_status_fn=CAPTURE_MANAGER.get_recording_status,
    send_unicode_text_fn=send_unicode_text,
    send_virtual_key_fn=send_virtual_key,
    send_virtual_key_combo_fn=send_virtual_key_combo,
    history_fn=win_system.record_history,
    max_text_chars=CONFIG_MAX_TEXT_CHARS,
    get_ps5_monitor_hint_fn=PS5_MANAGER.is_monitor_hint_active,
)
MIRROR_MANAGER.set_frame_tee(REPLAY_MANAGER.push_frame)
ROUTINE_MANAGER = bridge_features.RoutineManager(run_command, alert_manager=ALERT_MANAGER)
WAKE_MONITOR = wake_monitor.WakeMonitor(
    alert_manager=ALERT_MANAGER,
    get_open_app_names_fn=get_open_app_names_only,
)


TELA_VIVA_STORE = etapa3_features.TelaVivaStore(BASE / "tela_viva_config.json")
GAME_PROFILES = etapa3_features.GameProfileStore(
    BASE / "jogos_perfis.json",
    closable_apps_provider=lambda: CLOSABLE_APPS,
    protected_processes_provider=lambda: PROTECTED_PROCESSES,
    validate_installed_fn=lambda gid: bridge_features.validate_installed_steam_game(gid)[0],
)


def _ambient_should_hide(ambient_hwnd):
    if get_active_streaming_info() is not None:
        return "streaming aberto no segundo monitor"
    with SCENE_LOCK:
        sc = ACTIVE_SCENE
    if sc in ("modo_cinema", "modo_jogo", "modo_jogo_celular", "modo_ps5"):
        return f"cena {sc} ativa"
    game_dir = bridge_features.detect_running_steam_game()
    if game_dir:
        return "jogo da Steam em execucao"
    sec, _ = get_secondary_monitor()
    if sec:
        sec_dev = sec.get("device")
        found_user_win = False

        def _chk_sec_cb(hwnd, _lp):
            nonlocal found_user_win
            if ambient_hwnd and int(hwnd) == int(ambient_hwnd):
                return True
            ind_hwnd = MIRROR_MANAGER.get_indicator_hwnd()
            if ind_hwnd and int(hwnd) == int(ind_hwnd):
                return True
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            ex = user32.GetWindowLongW(hwnd, -20)
            if ex & 0x00000080:  # WS_EX_TOOLWINDOW
                return True
            t = get_window_title(hwnd).strip()
            if not t:
                return True
            m = get_window_monitor(hwnd)
            if m and m.get("device") == sec_dev:
                found_user_win = True
                return False
            return True

        try:
            user32.EnumWindows(WNDENUMPROC(_chk_sec_cb), 0)
        except Exception:
            pass
        if found_user_win:
            return "janela aberta no segundo monitor"
    return ""


def _ambient_dashboard_data():
    try:
        midia = win_system.get_media_session(force_refresh=False)
    except Exception:
        midia = {"active": False}
    try:
        cpu = win_system.get_cpu_percent()
    except Exception:
        cpu = 0
    try:
        ram = win_system.get_ram_info()
    except Exception:
        ram = {}
    try:
        gpu = win_system.get_gpu_info()
    except Exception:
        gpu = {}
    try:
        bat = win_system.get_battery_info()
    except Exception:
        bat = {}
    return {
        "midia": midia,
        "cpu_percent": cpu,
        "ram": ram,
        "gpu": gpu,
        "bateria": bat,
        "foco": FOCUS_MANAGER.get_compact_state(),
        "tarefas": TELA_VIVA_STORE.get_all_tasks_public(),
        "entregas": TELA_VIVA_STORE.get_public_payload().get("entregas", []),
    }


AMBIENT_DISPLAY = ambient_display.AmbientDisplayManager(
    TELA_VIVA_STORE,
    get_secondary_monitor_fn=lambda: get_secondary_monitor()[0],
    get_idle_seconds_fn=win_system.get_idle_seconds,
    should_hide_fn=_ambient_should_hide,
    get_dashboard_data_fn=_ambient_dashboard_data,
)


def _focus_start_env(close_list, abrir_canvas):
    global ACTIVE_SCENE
    with SCENE_LOCK:
        prev_scene = ACTIVE_SCENE
    capture_undo_snapshot()
    if close_list:
        close_allowed_apps(only_processes=close_list)
    close_all_streamings()
    _restore_brightness_if_dimmed()
    if abrir_canvas and "modo_estudo" in COMMANDS:
        spec_est = COMMANDS["modo_estudo"]
        canvas_url = str(spec_est.get("canvas_url", "https://canvas.exemplo.edu.br"))
        profile = str(spec_est.get("chrome_profile", "Default"))
        try:
            open_url_in_chrome(canvas_url, new_window=True, profile_directory=profile)
        except Exception:
            pass
    try:
        open_named_command("abrir_spotify")
    except Exception:
        pass
    with SCENE_LOCK:
        ACTIVE_SCENE = "modo_estudo"
    _apply_context_eq_if_enabled("modo_foco")
    return {"prev_scene": prev_scene}


def _focus_restore_scene(prev_scene):
    global ACTIVE_SCENE
    with SCENE_LOCK:
        ACTIVE_SCENE = prev_scene or "normal"


def _get_audio_full():
    saidas = AUDIO_REGISTRY.sync_outputs(win_audio.list_render_endpoints())
    apps = AUDIO_REGISTRY.sync_app_sessions(win_audio.list_app_audio_sessions())
    p40_id, _ = AUDIO_REGISTRY.get_p40i_a2dp_endpoint()
    mic = win_audio.get_mic_mute_state()
    mic["dispositivos"] = [
        {"nome": etapa_a_audio.strip_mac_and_pnp(d.get("nome", ""), 80), "mutado": bool(d.get("mutado", False))}
        for d in mic.get("dispositivos", [])
    ]
    peace_open = bool(snapshot_processes().get("peace.exe"))
    return {
        "ok": True,
        "saidas": saidas,
        "apps": apps,
        "microfone": mic,
        "eq": PEACE_MANAGER.get_public_state(p40i_connected=bool(p40_id), peace_gui_open=peace_open),
    }


def _get_audio_compact():
    try:
        saidas = AUDIO_REGISTRY.sync_outputs(win_audio.list_render_endpoints())
        p40_id, _ = AUDIO_REGISTRY.get_p40i_a2dp_endpoint()
        eq_st = PEACE_MANAGER.get_public_state(p40i_connected=bool(p40_id))
        active_out = next((s for s in saidas if s.get("ativo")), None)
        mic = win_audio.get_mic_mute_state()
        return {
            "saida_nome": active_out["nome"] if active_out else "",
            "saida_categoria": active_out["categoria"] if active_out else "",
            "perfil_ativo": eq_st["perfil_ativo"],
            "perfil_label": eq_st["perfil_label"],
            "p40i_conectado": bool(p40_id),
            "microfone": {
                "disponivel": bool(mic.get("disponivel", False)),
                "state_confirmed": bool(mic.get("state_confirmed", False)),
                "mutado": mic.get("mutado"),
            },
        }
    except Exception:
        return {}


def _get_batteries_full():
    return etapa_a_audio.build_batteries_report(
        notebook_bat=win_system.get_battery_info(),
        bt_devices=win_system.get_bluetooth_batteries(),
        xinput_controllers=win_system.get_xinput_batteries(),
        dualsense_controllers=dualsense_hid.read_dualsense_batteries(),
    )


def _get_low_battery_alerts():
    try:
        return _get_batteries_full().get("avisos_baixos", [])
    except Exception:
        return []


def _apply_context_eq_if_enabled(scene_name):
    slug = PEACE_MANAGER.get_profile_for_scene(scene_name)
    if not slug:
        return None
    AUDIO_REGISTRY.sync_outputs(win_audio.list_render_endpoints())
    p40_id, p40_name = AUDIO_REGISTRY.get_p40i_a2dp_endpoint()
    if not p40_id:
        return None
    peace_open = bool(snapshot_processes().get("peace.exe"))
    _, res = PEACE_MANAGER.apply_profile(
        slug,
        endpoint_raw_id=p40_id,
        endpoint_name=p40_name,
        p40i_connected=True,
        peace_gui_open=peace_open,
    )
    return res


AUDIO_REGISTRY = etapa_a_audio.AudioSessionRegistry()
PEACE_MANAGER = etapa_a_audio.PeaceEqualizerManager(
    config_dir=win_audio.find_equalizer_apo_config_dir(),
    backup_dir=BASE / "peace_backup_original",
    state_path=BASE / "audio_contexto.json",
)


FOCUS_MANAGER = etapa3_features.FocusSessionManager(
    BASE / "foco_state.json",
    closable_apps_provider=lambda: CLOSABLE_APPS,
    protected_processes_provider=lambda: PROTECTED_PROCESSES,
    get_audio_fn=win_audio.get_audio_state,
    set_volume_fn=win_audio.set_volume_percent,
    get_brightness_fn=win_system.get_internal_brightness,
    set_brightness_fn=win_system.set_internal_brightness,
    on_start_env_fn=_focus_start_env,
    on_restore_scene_fn=_focus_restore_scene,
    next_task_fn=TELA_VIVA_STORE.get_next_canvas_task,
    alert_manager=ALERT_MANAGER,
)
HEALTH_TRACKER = etapa4_features.HealthPeakTracker()
PRESENCE_TRACKER = etapa4_features.PresenceTracker(peer_hint="MeuCelular", tolerance_minutes=5)
GUEST_MANAGER = etapa4_features.GuestSessionManager(DATA_DIR / "convidado_sessoes.json")
PAIRING_MANAGER = onboarding.PairingManager(pending_file=DATA_DIR / ".bootstrap_pending")
_ACTIVE_HTTP_SERVER = None


def _schedule_self_restart():
    time.sleep(1.8)
    srv = _ACTIVE_HTTP_SERVER
    try:
        if srv is not None:
            srv.shutdown()
    except Exception:
        pass
    try:
        py_exe = sys.executable
        env = os.environ.copy()
        env["CHULAPITO_DATA_DIR"] = str(DATA_DIR)
        subprocess.Popen(
            [py_exe, str(Path(__file__).resolve())],
            cwd=str(BASE),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        pass


BRIDGE_UPDATER = updater.BridgeUpdater(
    BASE,
    current_version=APP_VERSION,
    data_dir=DATA_DIR,
    backups_dir=DATA_DIR / "backups",
    on_restart_fn=_schedule_self_restart,
)


def _run_self_check():
    if not PANEL_PATH.exists():
        return 1
    try:
        chk_srv = BridgeServer(("127.0.0.1", 0), Handler)
        cport = chk_srv.server_address[1]
        t = threading.Thread(target=chk_srv.serve_forever, daemon=True)
        t.start()
        try:
            import urllib.request as _ur
            with _ur.urlopen(f"http://127.0.0.1:{cport}/health", timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return 0 if (resp.status == 200 and data.get("ok") is True) else 1
        finally:
            chk_srv.shutdown()
            chk_srv.server_close()
    except Exception:
        return 1


def _bind_with_retry(host, port, retries=10, delay=0.5):
    last_exc = None
    for _ in range(retries):
        try:
            return BridgeServer((host, port), Handler)
        except OSError as exc:
            last_exc = exc
            time.sleep(delay)
    raise last_exc


if __name__ == "__main__":
    cli_args = set(sys.argv[1:])
    if "--init-only" in cli_args:
        raise SystemExit(0)
    if "--self-check" in cli_args:
        raise SystemExit(_run_self_check())

    win_system.record_history("ponte_iniciada", True, f"servidor v{APP_VERSION} iniciado em http://{HOST}:{PORT}")
    ALERT_MANAGER.emit("ponte_reiniciada", f"Ponte reiniciou e voltou ao ar ({SERVER_STARTED_AT})")
    ALERT_MANAGER.start()
    ROUTINE_MANAGER.start()
    WAKE_MONITOR.start()
    if os.environ.get("CHULAPITO_DISABLE_AMBIENT") != "1" and os.environ.get("CHULAPITO_DISABLE_WAKE_HOOKS") != "1":
        AMBIENT_DISPLAY.start()
    BRIDGE_UPDATER.start_background_check(delay_sec=10.0)
    server = _bind_with_retry(HOST, PORT)
    _ACTIVE_HTTP_SERVER = server
    if "--open-setup" in cli_args:
        try:
            import webbrowser
            boot = PAIRING_MANAGER.create_localhost_bootstrap(PORT, ttl_sec=300)
            threading.Timer(0.6, lambda: webbrowser.open(boot["url"])).start()
        except Exception:
            pass
    print(f"Chulapito PC Bridge v{APP_VERSION} rodando em http://{HOST}:{PORT}", flush=True)
    print("Comandos permitidos:", ", ".join(sorted(COMMANDS.keys())), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        PAIRING_MANAGER.cleanup_pending_file()
        MIRROR_MANAGER.shutdown()
        REPLAY_MANAGER.stop(reason="servidor_encerrado")
        PHONE_CAM_MANAGER.stop(reason="servidor_encerrado")
        AMBIENT_DISPLAY.stop()
        WAKE_MONITOR.stop()
        ALERT_MANAGER.stop()
        ROUTINE_MANAGER.stop()
        server.server_close()
