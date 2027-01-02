"""Recursos nativos do Windows para a ponte ChulapitoPCBridge (brilho interno, keep-awake, SMTC, telemetria, clipboard, backup, historico)."""

import ctypes
from ctypes import wintypes
import datetime
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
import winreg

BRIDGE_DIR = Path(__file__).resolve().parent
BASE = BRIDGE_DIR.parent
BACKUPS_DIR = BASE / "backups"
HISTORY_PATH = BASE / "historico.json"
RUNTIME_STATE_PATH = Path(os.environ.get("TEMP", str(BASE))) / "chulapito_runtime_state.json"
POWERSHELL_EXE = os.path.expandvars(r"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe")
TAILSCALE_EXE = os.path.expandvars(r"%PROGRAMFILES%\Tailscale\tailscale.exe")
NVIDIA_SMI = shutil.which("nvidia-smi") or os.path.expandvars(r"%SystemRoot%\System32\nvidia-smi.exe")

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
powrprof = ctypes.WinDLL("powrprof", use_last_error=True)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

kernel32.SetThreadExecutionState.argtypes = (wintypes.DWORD,)
kernel32.SetThreadExecutionState.restype = wintypes.DWORD
powrprof.SetSuspendState.argtypes = (wintypes.BOOLEAN, wintypes.BOOLEAN, wintypes.BOOLEAN)
powrprof.SetSuspendState.restype = wintypes.BOOLEAN


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


kernel32.GetSystemTimes.argtypes = (
    ctypes.POINTER(_FILETIME),
    ctypes.POINTER(_FILETIME),
    ctypes.POINTER(_FILETIME),
)
kernel32.GetSystemTimes.restype = wintypes.BOOL
kernel32.GetSystemPowerStatus.argtypes = (ctypes.POINTER(_SYSTEM_POWER_STATUS),)
kernel32.GetSystemPowerStatus.restype = wintypes.BOOL
kernel32.GlobalMemoryStatusEx.argtypes = (ctypes.POINTER(_MEMORYSTATUSEX),)
kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalFree.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalFree.restype = wintypes.HGLOBAL
user32.OpenClipboard.argtypes = (wintypes.HWND,)
user32.OpenClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = ()
user32.EmptyClipboard.restype = wintypes.BOOL
user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
user32.SetClipboardData.restype = wintypes.HANDLE
user32.CloseClipboard.argtypes = ()
user32.CloseClipboard.restype = wintypes.BOOL
user32.IsClipboardFormatAvailable.argtypes = (wintypes.UINT,)
user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = (wintypes.UINT,)
user32.GetClipboardData.restype = wintypes.HANDLE
user32.GetClipboardSequenceNumber.argtypes = ()
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
kernel32.GlobalSize.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalSize.restype = ctypes.c_size_t
user32.SystemParametersInfoW.argtypes = (wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT)
user32.SystemParametersInfoW.restype = wintypes.BOOL
user32.SendMessageTimeoutW.argtypes = (
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPCWSTR,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_size_t),
)
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t

CURSOR_MIN_LEVEL = 1
CURSOR_MAX_LEVEL = 15
SPI_SETCURSORS = 0x0057
SPI_SETCURSORSIZE = 0x2029
SPIF_UPDATEINIFILE = 0x01
SPIF_SENDCHANGE = 0x02
HWND_BROADCAST = 0xFFFF
WM_SETTINGCHANGE = 0x001A
SMTO_ABORTIFHUNG = 0x0002

_BRIGHTNESS_LOCK = threading.Lock()
_HISTORY_LOCK = threading.Lock()
_CPU_LOCK = threading.Lock()
_KEEP_AWAKE_LOCK = threading.Lock()
_KEEP_AWAKE_STOP = threading.Event()
_KEEP_AWAKE_THREAD = None
_KEEP_AWAKE_ACTIVE = False

# Cache leve para telemetria que usa subprocesso externo (WMI brilho, SMTC, GPU)
_CACHE_LOCK = threading.Lock()
_BRIGHTNESS_CACHE = {"value": None, "ts": 0.0, "supported": True, "error": None}
_MEDIA_CACHE = {"value": None, "ts": 0.0}
_GPU_CACHE = {"value": None, "ts": 0.0}
_CPU_TEMP_CACHE = {"value": None, "ts": 0.0}
_PREV_CPU_TIMES = None
_LAST_CPU_PCT = 0.0

MIN_SAFE_BRIGHTNESS = 5  # Nunca apaga a tela interna (evita suspender/desligar o notebook)
DEFAULT_RESTORE_BRIGHTNESS = 80
MAX_HISTORY_ITEMS = 120


def _run_ps_fixed(script_text, timeout=6):
    """Executa comando PowerShell fixo interno (sem entrada livre de usuario e sem shell=True)."""
    return subprocess.run(
        [POWERSHELL_EXE, "-NoProfile", "-NonInteractive", "-Command", script_text],
        capture_output=True,
        text=True,
        timeout=timeout,
        shell=False,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


# --- BRILHO DA TELA INTERNA (NUNCA ALTERA MONITOR EXTERNO) ---

def _load_runtime_state():
    if not RUNTIME_STATE_PATH.exists():
        return {}
    try:
        data = json.loads(RUNTIME_STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_runtime_state(updates):
    state = _load_runtime_state()
    state.update(updates)
    try:
        RUNTIME_STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def get_saved_brightness():
    val = _load_runtime_state().get("saved_brightness")
    if isinstance(val, int) and 5 <= val <= 100:
        return val
    return None


def save_brightness_for_restore(val):
    if isinstance(val, int) and 5 <= val <= 100:
        _save_runtime_state({"saved_brightness": val})


def get_internal_brightness(force_refresh=False):
    """Le brilho atual (0..100) somente da tela interna via WmiMonitorBrightness."""
    now = time.monotonic()
    with _CACHE_LOCK:
        if not force_refresh and _BRIGHTNESS_CACHE["value"] is not None and (now - _BRIGHTNESS_CACHE["ts"]) < 8.0:
            return dict(_BRIGHTNESS_CACHE)

    with _BRIGHTNESS_LOCK:
        try:
            r = _run_ps_fixed(
                "$b = Get-CimInstance -Namespace root\\wmi -ClassName WmiMonitorBrightness -ErrorAction Stop | Select-Object -First 1; "
                "Write-Output $b.CurrentBrightness",
                timeout=5,
            )
            if r.returncode != 0:
                err = (r.stderr or r.stdout or "WmiMonitorBrightness indisponivel").strip()
                res = {"value": None, "ts": time.monotonic(), "supported": False, "error": err}
            else:
                val = int(r.stdout.strip().splitlines()[-1])
                res = {"value": val, "ts": time.monotonic(), "supported": True, "error": None}
        except Exception as exc:
            res = {"value": None, "ts": time.monotonic(), "supported": False, "error": str(exc)}

    with _CACHE_LOCK:
        _BRIGHTNESS_CACHE.update(res)
    return dict(res)


def set_internal_brightness(percent):
    """Ajusta brilho apenas da tela interna via WmiMonitorBrightnessMethods (minimo seguro = 5%)."""
    if not isinstance(percent, int) or isinstance(percent, bool):
        return False, None, "brilho deve ser inteiro"
    clamped = max(MIN_SAFE_BRIGHTNESS, min(100, percent))
    with _BRIGHTNESS_LOCK:
        try:
            script = (
                "$bm = Get-CimInstance -Namespace root\\wmi -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | Select-Object -First 1; "
                f"Invoke-CimMethod -InputObject $bm -MethodName WmiSetBrightness -Arguments @{{ Brightness = [byte]{clamped}; Timeout = [uint32]1 }} -ErrorAction Stop | Out-Null; "
                "$b = Get-CimInstance -Namespace root\\wmi -ClassName WmiMonitorBrightness -ErrorAction Stop | Select-Object -First 1; "
                "Write-Output $b.CurrentBrightness"
            )
            r = _run_ps_fixed(script, timeout=6)
            if r.returncode != 0:
                err = (r.stderr or r.stdout or "falha em WmiSetBrightness").strip()
                with _CACHE_LOCK:
                    _BRIGHTNESS_CACHE.update({"supported": False, "error": err, "ts": time.monotonic()})
                return False, None, err
            actual = int(r.stdout.strip().splitlines()[-1])
            with _CACHE_LOCK:
                _BRIGHTNESS_CACHE.update({"value": actual, "supported": True, "error": None, "ts": time.monotonic()})
            return True, actual, None
        except Exception as exc:
            return False, None, str(exc)


def apply_min_internal_brightness():
    """Guarda brilho anterior (se > minimo) e reduz tela interna para o minimo seguro (5%, sem apagar)."""
    cur_info = get_internal_brightness(force_refresh=True)
    if not cur_info["supported"] or cur_info["value"] is None:
        return {
            "ok": False,
            "supported": False,
            "error": f"Windows nao permitiu controlar o brilho da tela interna: {cur_info.get('error')}",
        }
    prev = cur_info["value"]
    if prev > MIN_SAFE_BRIGHTNESS:
        save_brightness_for_restore(prev)
    ok, actual, err = set_internal_brightness(MIN_SAFE_BRIGHTNESS)
    if not ok:
        return {"ok": False, "supported": False, "error": f"Falha ao reduzir brilho da tela interna: {err}"}
    return {
        "ok": True,
        "supported": True,
        "previous_brightness": get_saved_brightness() or prev,
        "current_brightness": actual,
        "message": f"brilho da tela interna reduzido para {actual}% (anterior salvo: {get_saved_brightness() or prev}%)",
    }


def restore_internal_brightness():
    """Restaura o brilho salvo anteriormente para a tela interna (ou 80% se nao houver valor salvo)."""
    target = get_saved_brightness()
    used_default = False
    if target is None:
        target = DEFAULT_RESTORE_BRIGHTNESS
        used_default = True
    ok, actual, err = set_internal_brightness(target)
    if not ok:
        return {"ok": False, "supported": False, "error": f"Falha ao restaurar brilho da tela interna: {err}"}
    suffix = " (padrao, pois nao havia brilho anterior salvo)" if used_default else ""
    return {
        "ok": True,
        "supported": True,
        "current_brightness": actual,
        "restored_to": target,
        "message": f"brilho da tela interna restaurado para {actual}%{suffix}",
    }


# --- KEEP-AWAKE TEMPORARIO (SEM ALTERAR PLANO DE ENERGIA PERMANENTE) ---

def _keep_awake_loop():
    while not _KEEP_AWAKE_STOP.is_set():
        kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
        if _KEEP_AWAKE_STOP.wait(30.0):
            break
    kernel32.SetThreadExecutionState(ES_CONTINUOUS)


def set_keep_awake(enabled):
    global _KEEP_AWAKE_THREAD, _KEEP_AWAKE_ACTIVE
    with _KEEP_AWAKE_LOCK:
        if enabled:
            if _KEEP_AWAKE_ACTIVE and _KEEP_AWAKE_THREAD and _KEEP_AWAKE_THREAD.is_alive():
                return True
            _KEEP_AWAKE_STOP.clear()
            _KEEP_AWAKE_ACTIVE = True
            _KEEP_AWAKE_THREAD = threading.Thread(target=_keep_awake_loop, name="keep-awake", daemon=True)
            _KEEP_AWAKE_THREAD.start()
            return True
        else:
            _KEEP_AWAKE_ACTIVE = False
            _KEEP_AWAKE_STOP.set()
            kernel32.SetThreadExecutionState(ES_CONTINUOUS)
            return False


def is_keep_awake_active():
    return _KEEP_AWAKE_ACTIVE


# --- WINDOWS MEDIA SESSION (SMTC: SPOTIFY E MIDIA ATUAL) ---

_SMTC_PREAMBLE = (
    "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
    "$asTaskGen = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
    "function AwaitRT($t, $ty) { $m = $asTaskGen.MakeGenericMethod($ty); $nt = $m.Invoke($null, @($t)); $nt.Wait(2500) | Out-Null; return $nt.Result }; "
    "[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime] | Out-Null; "
    "$mgr = AwaitRT ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]); "
)


def get_media_session(force_refresh=False):
    """Le sessao de midia atual do Windows (Spotify ou navegador) via SMTC de forma segura."""
    now = time.monotonic()
    with _CACHE_LOCK:
        if not force_refresh and _MEDIA_CACHE["value"] is not None and (now - _MEDIA_CACHE["ts"]) < 6.0:
            return dict(_MEDIA_CACHE["value"])

    script = (
        _SMTC_PREAMBLE
        + "$cur = $mgr.GetCurrentSession(); "
        + "if (-not $cur) { Write-Output '{\"active\":false}'; exit 0 }; "
        + "$pb = $cur.GetPlaybackInfo(); "
        + "$pr = AwaitRT ($cur.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties]); "
        + "$obj = @{ active = $true; app = [string]$cur.SourceAppUserModelId; status = [string]$pb.PlaybackStatus; title = [string]$pr.Title; artist = [string]$pr.Artist }; "
        + "$obj | ConvertTo-Json -Compress"
    )
    try:
        r = _run_ps_fixed(script, timeout=6)
        if r.returncode == 0 and r.stdout.strip():
            parsed = json.loads(r.stdout.strip().splitlines()[-1])
            app_raw = str(parsed.get("app", ""))
            app_friendly = "Spotify" if "spotify" in app_raw.lower() else (
                "Chrome" if "chrome" in app_raw.lower() else (
                    "Edge / Store App" if "edge" in app_raw.lower() else app_raw
                )
            )
            val = {
                "available": True,
                "active": bool(parsed.get("active", False)),
                "app": app_friendly,
                "status": str(parsed.get("status", "")),
                "title": str(parsed.get("title", "")).strip(),
                "artist": str(parsed.get("artist", "")).strip(),
            }
        else:
            val = {"available": False, "active": False, "app": "", "status": "", "title": "", "artist": ""}
    except Exception:
        val = {"available": False, "active": False, "app": "", "status": "", "title": "", "artist": ""}

    with _CACHE_LOCK:
        _MEDIA_CACHE["value"] = val
        _MEDIA_CACHE["ts"] = time.monotonic()
    return dict(val)


def pause_spotify_if_playing():
    """Pausa exclusivamente a sessao do Spotify se ela estiver tocando (nao aperta Play se ja pausada)."""
    script = (
        _SMTC_PREAMBLE
        + "$sessions = $mgr.GetSessions(); "
        + "$sp = $sessions | Where-Object { $_.SourceAppUserModelId -match 'Spotify' } | Select-Object -First 1; "
        + "if (-not $sp) { Write-Output 'not_found'; exit 0 }; "
        + "$st = [string]$sp.GetPlaybackInfo().PlaybackStatus; "
        + "if ($st -ne 'Playing') { Write-Output ('already_' + $st.ToLower()); exit 0 }; "
        + "$ok = AwaitRT ($sp.TryPauseAsync()) ([bool]); "
        + "if ($ok) { Write-Output 'paused' } else { Write-Output 'failed' }"
    )
    try:
        r = _run_ps_fixed(script, timeout=6)
        out = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "error"
        return out
    except Exception:
        return "error"


def pause_all_playing_media():
    """Pausa qualquer sessao de midia (video ou musica) que esteja em estado Playing."""
    script = (
        _SMTC_PREAMBLE
        + "$sessions = $mgr.GetSessions(); "
        + "$paused = @(); "
        + "foreach ($s in $sessions) { "
        + "  if ([string]$s.GetPlaybackInfo().PlaybackStatus -eq 'Playing') { "
        + "    $ok = AwaitRT ($s.TryPauseAsync()) ([bool]); "
        + "    if ($ok) { $paused += [string]$s.SourceAppUserModelId } "
        + "  } "
        + "}; "
        + "Write-Output ($paused -join ',')"
    )
    try:
        r = _run_ps_fixed(script, timeout=6)
        items = [x.strip() for x in r.stdout.strip().split(",") if x.strip()]
        return items
    except Exception:
        return []


# --- TELEMETRIA (CPU, RAM, GPU, BATERIA) ---

def _ft_to_int(ft):
    return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)


def get_cpu_percent():
    global _PREV_CPU_TIMES, _LAST_CPU_PCT
    idle, kern, usr = _FILETIME(), _FILETIME(), _FILETIME()
    if not kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(usr)):
        return _LAST_CPU_PCT
    cur = (_ft_to_int(idle), _ft_to_int(kern), _ft_to_int(usr))
    with _CPU_LOCK:
        if _PREV_CPU_TIMES is None:
            _PREV_CPU_TIMES = cur
            time.sleep(0.08)
            idle2, kern2, usr2 = _FILETIME(), _FILETIME(), _FILETIME()
            if kernel32.GetSystemTimes(ctypes.byref(idle2), ctypes.byref(kern2), ctypes.byref(usr2)):
                cur = (_ft_to_int(idle2), _ft_to_int(kern2), _ft_to_int(usr2))
        prev = _PREV_CPU_TIMES
        _PREV_CPU_TIMES = cur
        d_idle = cur[0] - prev[0]
        d_total = (cur[1] - prev[1]) + (cur[2] - prev[2])
        if d_total > 0:
            _LAST_CPU_PCT = round(max(0.0, min(100.0, (1.0 - (d_idle / d_total)) * 100.0)), 1)
        return _LAST_CPU_PCT


def get_ram_info():
    mem = _MEMORYSTATUSEX()
    mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
        return {"percent": None, "used_gb": None, "total_gb": None}
    total_gb = round(mem.ullTotalPhys / (1024 ** 3), 1)
    used_gb = round((mem.ullTotalPhys - mem.ullAvailPhys) / (1024 ** 3), 1)
    return {"percent": int(mem.dwMemoryLoad), "used_gb": used_gb, "total_gb": total_gb}


def get_battery_info():
    sps = _SYSTEM_POWER_STATUS()
    if not kernel32.GetSystemPowerStatus(ctypes.byref(sps)):
        return {"percent": None, "ac_online": None, "charging_text": "desconhecido"}
    pct = int(sps.BatteryLifePercent & 0xFF)
    if pct > 100:
        pct = None
    ac_online = sps.ACLineStatus == 1
    return {
        "percent": pct,
        "ac_online": ac_online,
        "status": "Na tomada" if ac_online else "Na bateria",
    }


def get_gpu_info(force_refresh=False):
    now = time.monotonic()
    with _CACHE_LOCK:
        if not force_refresh and _GPU_CACHE["value"] is not None and (now - _GPU_CACHE["ts"]) < 6.0:
            return dict(_GPU_CACHE["value"])

    val = {"available": False, "name": "", "percent": None, "vram_used_mb": None, "vram_total_mb": None, "temp_c": None}
    if NVIDIA_SMI and Path(NVIDIA_SMI).exists():
        try:
            r = subprocess.run(
                [
                    NVIDIA_SMI,
                    "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=4,
                shell=False,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if r.returncode == 0 and r.stdout.strip():
                parts = [p.strip() for p in r.stdout.strip().splitlines()[0].split(",")]
                if len(parts) >= 5:
                    val = {
                        "available": True,
                        "name": parts[0],
                        "percent": int(float(parts[1])),
                        "vram_used_mb": int(float(parts[2])),
                        "vram_total_mb": int(float(parts[3])),
                        "temp_c": int(float(parts[4])),
                    }
        except Exception:
            pass

    with _CACHE_LOCK:
        _GPU_CACHE["value"] = val
        _GPU_CACHE["ts"] = time.monotonic()
    return dict(val)


def get_cpu_temp_c(force_refresh=False):
    """Le temperatura da zona termica ACPI/CPU em Celsius via Win32_PerfFormattedData_Counters_ThermalZoneInformation."""
    now = time.monotonic()
    with _CACHE_LOCK:
        if not force_refresh and _CPU_TEMP_CACHE["ts"] > 0 and (now - _CPU_TEMP_CACHE["ts"]) < 8.0:
            return _CPU_TEMP_CACHE["value"]

    val = None
    try:
        r = _run_ps_fixed(
            "$c = Get-CimInstance -ClassName Win32_PerfFormattedData_Counters_ThermalZoneInformation -ErrorAction Stop | Select-Object -First 1; "
            "if ($c -and $c.Temperature -gt 200) { Write-Output ($c.Temperature - 273) }",
            timeout=5,
        )
        if r.returncode == 0 and r.stdout.strip():
            temp = int(round(float(r.stdout.strip().splitlines()[-1])))
            if 15 <= temp <= 125:
                val = temp
    except Exception:
        pass

    with _CACHE_LOCK:
        _CPU_TEMP_CACHE["value"] = val
        _CPU_TEMP_CACHE["ts"] = time.monotonic()
    return val


# --- AREA DE TRANSFERENCIA (CLIPBOARD) ---

def set_clipboard_text(text):
    """Copia texto UTF-16 para a area de transferencia do Windows sem executar nada."""
    if not isinstance(text, str):
        raise ValueError("texto invalido")
    encoded = (text + "\x00").encode("utf-16-le")
    for _ in range(5):
        if user32.OpenClipboard(0):
            break
        time.sleep(0.05)
    else:
        raise OSError("nao foi possivel abrir a area de transferencia do Windows")

    hmem = None
    try:
        user32.EmptyClipboard()
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hmem:
            raise OSError("GlobalAlloc falhou")
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            raise OSError("GlobalLock falhou")
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            raise OSError("SetClipboardData falhou")
        hmem = None  # Windows assume posse do handle apos SetClipboardData
    finally:
        if hmem:
            kernel32.GlobalFree(hmem)
        user32.CloseClipboard()


def get_clipboard_text(max_chars=2000):
    """Le texto UTF-16 da area de transferencia do Windows com limite de tamanho e sem executar nada."""
    cap = max(1, min(int(max_chars), 2000))
    for _ in range(5):
        if user32.OpenClipboard(0):
            break
        time.sleep(0.05)
    else:
        raise OSError("nao foi possivel abrir a area de transferencia do Windows")

    try:
        seq = int(user32.GetClipboardSequenceNumber())
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return {
                "ok": True,
                "has_text": False,
                "texto": "",
                "chars": 0,
                "truncated": False,
                "max_chars": cap,
                "seq": seq,
                "reason": "area de transferencia vazia ou contem imagem/arquivo",
            }
        hdata = user32.GetClipboardData(CF_UNICODETEXT)
        if not hdata:
            return {
                "ok": True,
                "has_text": False,
                "texto": "",
                "chars": 0,
                "truncated": False,
                "max_chars": cap,
                "seq": seq,
                "reason": "sem texto disponivel",
            }
        byte_size = int(kernel32.GlobalSize(hdata) or 0)
        read_wchars = min(byte_size // 2, cap + 1) if byte_size else (cap + 1)
        ptr = kernel32.GlobalLock(hdata)
        if not ptr:
            raise OSError("GlobalLock falhou ao ler a area de transferencia")
        try:
            raw = ctypes.wstring_at(ptr, read_wchars).split("\x00", 1)[0]
        finally:
            kernel32.GlobalUnlock(hdata)
        # NUNCA chama GlobalFree no handle retornado por GetClipboardData (posse do Windows).
        truncated = len(raw) > cap or (byte_size > (cap + 1) * 2)
        text = raw[:cap]
        res = {
            "ok": True,
            "has_text": bool(text),
            "texto": text,
            "chars": len(text),
            "truncated": truncated,
            "max_chars": cap,
            "seq": seq,
        }
        if truncated:
            res["original_chars"] = max(len(raw), (byte_size // 2) - 1) if byte_size else len(raw)
        return res
    finally:
        user32.CloseClipboard()


# --- SUSPENSAO SEGURA ---

def suspend_windows():
    return bool(powrprof.SetSuspendState(False, False, False))


# --- PRESENCA NA REDE DE CASA (TAILSCALE PEER + SUBREDE LOCAL) ---

def get_home_wifi_network():
    try:
        r = _run_ps_fixed(
            "Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | "
            "Where-Object { $_.InterfaceAlias -match 'Wi-Fi|Ethernet' -and $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.IPAddress -notlike '100.*' } | "
            "Select-Object -First 1 | ForEach-Object { \"$($_.IPAddress)/$($_.PrefixLength)\" }",
            timeout=5,
        )
        cidr = r.stdout.strip().splitlines()[-1].strip() if r.stdout.strip() else ""
        if cidr and "/" in cidr:
            return ipaddress.ip_network(cidr, strict=False)
    except Exception:
        pass
    return None


def check_phone_home_presence(peer_hint="MeuCelular"):
    """Verifica se o celular esta na rede local de casa usando Tailscale CurAddr + sub-rede Wi-Fi local."""
    home_net = get_home_wifi_network()
    if not Path(TAILSCALE_EXE).exists():
        return {"reliable": False, "at_home": None, "reason": "tailscale.exe nao encontrado"}
    try:
        r = subprocess.run(
            [TAILSCALE_EXE, "status", "--json"],
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if r.returncode != 0:
            return {"reliable": False, "at_home": None, "reason": "falha ao ler tailscale status"}
        data = json.loads(r.stdout)
        peers = data.get("Peer", {}) or {}
        phone = None
        for p in peers.values():
            hname = str(p.get("HostName", ""))
            if peer_hint.lower() in hname.lower() or str(p.get("OS", "")).lower() in ("android", "ios"):
                phone = p
                if peer_hint.lower() in hname.lower():
                    break
        if not phone:
            return {"reliable": False, "at_home": None, "reason": f"celular ({peer_hint}) nao encontrado na tailnet"}

        online = bool(phone.get("Online", False))
        cur_addr = str(phone.get("CurAddr", "")).strip()
        host_name = str(phone.get("HostName", ""))
        peer_ip = cur_addr.rsplit(":", 1)[0].strip("[]") if ":" in cur_addr else ""

        if not online:
            return {
                "reliable": False,
                "at_home": None,
                "phone_name": host_name,
                "home_subnet": str(home_net) if home_net else "",
                "detected_ip": "",
                "reason": "Em dúvida porque o celular parece estar dormindo ou desconectado do Tailscale; não bloqueei.",
            }

        if not peer_ip:
            return {
                "reliable": False,
                "at_home": None,
                "phone_name": host_name,
                "home_subnet": str(home_net) if home_net else "",
                "detected_ip": "",
                "reason": "Em dúvida porque o celular está usando relay (sem IP direto agora; pode estar dormindo); não bloqueei.",
            }

        if not home_net:
            return {
                "reliable": False,
                "at_home": None,
                "phone_name": host_name,
                "home_subnet": "",
                "detected_ip": peer_ip,
                "reason": "Em dúvida porque não consegui ler a rede Wi-Fi de casa agora; não bloqueei.",
            }

        try:
            addr_obj = ipaddress.ip_address(peer_ip)
            # Evita comparar IPv4 com IPv6 ou classificar CGNAT/Tailscale/APIPA como fora de casa.
            if addr_obj.version != home_net.version or addr_obj.is_link_local or addr_obj in ipaddress.ip_network("100.64.0.0/10"):
                return {
                    "reliable": False,
                    "at_home": None,
                    "phone_name": host_name,
                    "home_subnet": str(home_net),
                    "detected_ip": peer_ip,
                    "reason": "Em dúvida por causa do tipo de conexão do celular (relay/IPv6); não bloqueei.",
                }
            if addr_obj in home_net:
                return {
                    "reliable": True,
                    "at_home": True,
                    "phone_name": host_name,
                    "home_subnet": str(home_net),
                    "detected_ip": peer_ip,
                    "reason": f"{host_name} conectado na rede local ({peer_ip}).",
                }
            # Se Tailscale reporta inativo com LastSeen antigo, nao confia em CurAddr velho.
            if phone.get("Active") is False:
                ls = str(phone.get("LastSeen", "")).strip()
                if not ls or ls.startswith("0001-"):
                    return {
                        "reliable": False,
                        "at_home": None,
                        "phone_name": host_name,
                        "home_subnet": str(home_net),
                        "detected_ip": peer_ip,
                        "reason": "Em dúvida porque o sinal do celular está antigo (pode estar dormindo); não bloqueei.",
                    }
            return {
                "reliable": True,
                "at_home": False,
                "phone_name": host_name,
                "home_subnet": str(home_net),
                "detected_ip": peer_ip,
                "reason": f"{host_name} fora da rede local (IP atual {peer_ip}).",
            }
        except ValueError:
            pass

        return {
            "reliable": False,
            "at_home": None,
            "phone_name": host_name,
            "home_subnet": str(home_net) if home_net else "",
            "detected_ip": peer_ip,
            "reason": "Em dúvida ao ler o endereço do celular; não bloqueei.",
        }
    except Exception as exc:
        return {"reliable": False, "at_home": None, "reason": str(exc)}


def get_idle_seconds():
    """Retorna segundos desde a ultima entrada de teclado/mouse via GetLastInputInfo (wrap-safe 32-bit)."""
    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        now_tick = int(kernel32.GetTickCount())
        elapsed_ms = (now_tick - int(lii.dwTime)) & 0xFFFFFFFF
        return elapsed_ms / 1000.0
    except Exception:
        return 0.0


def get_battery_health_info():
    """Le carga, tomada e capacidade cheia medida via CallNtPowerInformation(5), sem admin.
    Desgaste so e informado se o Windows liberar a capacidade de fabrica; nunca inventa numero.
    """
    info = get_battery_info()
    max_wh = None
    try:
        class _SYSTEM_BATTERY_STATE(ctypes.Structure):
            _fields_ = [
                ("AcOnLine", ctypes.c_ubyte),
                ("BatteryPresent", ctypes.c_ubyte),
                ("Charging", ctypes.c_ubyte),
                ("Discharging", ctypes.c_ubyte),
                ("Spare1", ctypes.c_ubyte * 3),
                ("Tag", ctypes.c_ubyte),
                ("MaxCapacity", wintypes.DWORD),
                ("RemainingCapacity", wintypes.DWORD),
                ("Rate", wintypes.DWORD),
                ("EstimatedTime", wintypes.DWORD),
                ("DefaultAlert1", wintypes.DWORD),
                ("DefaultAlert2", wintypes.DWORD),
            ]
        powrprof = ctypes.WinDLL("powrprof", use_last_error=True)
        powrprof.CallNtPowerInformation.argtypes = (
            wintypes.ULONG,
            ctypes.c_void_p,
            wintypes.ULONG,
            ctypes.c_void_p,
            wintypes.ULONG,
        )
        powrprof.CallNtPowerInformation.restype = ctypes.c_long
        st = _SYSTEM_BATTERY_STATE()
        rc = powrprof.CallNtPowerInformation(5, None, 0, ctypes.byref(st), ctypes.sizeof(st))
        if rc == 0 and st.BatteryPresent and st.MaxCapacity > 0:
            max_wh = round(st.MaxCapacity / 1000.0, 1)
    except Exception:
        max_wh = None
    out = dict(info)
    out.update({
        "capacidade_atual_wh": max_wh,
        "capacidade_desenho_wh": None,
        "desgaste_disponivel": False,
        "saude_percent": None,
        "desgaste_percent": None,
        "motivo_desgaste": (
            "O Windows não libera a capacidade original de fábrica sem permissão de administrador; "
            "mostrando apenas carga e capacidade cheia medida."
        ),
    })
    return out


def get_disk_health_info():
    """Espaco livre real no drive do sistema via shutil.disk_usage."""
    drive = os.environ.get("SystemDrive", "C:")
    if not drive.endswith("\\"):
        root = drive + "\\"
    else:
        root = drive
    try:
        du = shutil.disk_usage(root)
        total_gb = round(du.total / (1024 ** 3), 1)
        free_gb = round(du.free / (1024 ** 3), 1)
        used_pct = round(((du.total - du.free) / max(1, du.total)) * 100.0, 1)
        free_pct = round((du.free / max(1, du.total)) * 100.0, 1)
        return {
            "disponivel": True,
            "drive": drive.rstrip("\\"),
            "total_gb": total_gb,
            "livre_gb": free_gb,
            "usado_percent": used_pct,
            "livre_percent": free_pct,
        }
    except Exception:
        return {"disponivel": False, "drive": drive.rstrip("\\")}


def get_backup_summary():
    """Lista resumo do backup mais recente em backups/ sem ler nenhum token."""
    try:
        if not BACKUPS_DIR.exists():
            return {"existe": False, "total": 0}
        dirs = [p for p in BACKUPS_DIR.iterdir() if p.is_dir() and p.name.startswith("backup-")]
        if not dirs:
            return {"existe": False, "total": 0}
        dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        latest = dirs[0]
        dt = datetime.datetime.fromtimestamp(latest.stat().st_mtime)
        days = max(0, (datetime.datetime.now() - dt).days)
        return {
            "existe": True,
            "total": len(dirs),
            "nome": latest.name,
            "data_hora": dt.strftime("%d/%m/%Y %H:%M"),
            "dias_atras": days,
        }
    except Exception:
        return {"existe": False, "total": 0}


def get_bridge_restart_stats(days=7):
    """Conta reinicios da ponte nos ultimos N dias a partir do historico."""
    try:
        items = get_history(200)
        cutoff = (datetime.datetime.now() - datetime.timedelta(days=days)).strftime("%Y-%m-%d")
        restarts = [it for it in items if str(it.get("command", "")) == "ponte_iniciada" and str(it.get("date", "")) >= cutoff]
        return {"reinicios_7d": len(restarts), "quedas_7d": max(0, len(restarts) - 1) if len(restarts) > 1 else 0}
    except Exception:
        return {"reinicios_7d": 0, "quedas_7d": 0}


def get_bluetooth_batteries():
    """Le baterias Bluetooth reais via SetupAPI (DEVPKEY_Bluetooth_Battery) sem admin e sem retornar MAC/PnP."""
    try:
        setupapi = ctypes.WinDLL("setupapi", use_last_error=True)

        class _GUID_SA(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class _DEVPROPKEY(ctypes.Structure):
            _fields_ = [("fmtid", _GUID_SA), ("pid", wintypes.DWORD)]

        class _SP_DEVINFO_DATA(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("ClassGuid", _GUID_SA),
                ("DevInst", wintypes.DWORD),
                ("Reserved", ctypes.c_size_t),
            ]

        def _mk_guid(text):
            raw = text.strip("{}").replace("-", "")
            return _GUID_SA(
                int(raw[0:8], 16),
                int(raw[8:12], 16),
                int(raw[12:16], 16),
                (ctypes.c_ubyte * 8)(*[int(raw[16 + i * 2 : 18 + i * 2], 16) for i in range(8)]),
            )

        key_bat = _DEVPROPKEY(_mk_guid("{104EA319-6EE2-4701-BD47-8DDBF425BBE5}"), 2)
        key_friendly = _DEVPROPKEY(_mk_guid("{A45C254E-DF1C-4EFD-8020-67D146A850E0}"), 14)
        key_name = _DEVPROPKEY(_mk_guid("{B725F130-47EF-101A-A5F1-02608C9EEBAC}"), 10)

        setupapi.SetupDiGetClassDevsW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD)
        setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
        setupapi.SetupDiEnumDeviceInfo.argtypes = (ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_SP_DEVINFO_DATA))
        setupapi.SetupDiEnumDeviceInfo.restype = wintypes.BOOL
        setupapi.SetupDiGetDevicePropertyW.argtypes = (
            ctypes.c_void_p,
            ctypes.POINTER(_SP_DEVINFO_DATA),
            ctypes.POINTER(_DEVPROPKEY),
            ctypes.POINTER(wintypes.DWORD),
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            wintypes.DWORD,
        )
        setupapi.SetupDiGetDevicePropertyW.restype = wintypes.BOOL
        setupapi.SetupDiDestroyDeviceInfoList.argtypes = (ctypes.c_void_p,)
        setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

        def _get_str_prop(hinfo, did, pkey):
            ptype = wintypes.DWORD(0)
            req = wintypes.DWORD(0)
            buf = ctypes.create_unicode_buffer(256)
            ok = setupapi.SetupDiGetDevicePropertyW(
                hinfo, ctypes.byref(did), ctypes.byref(pkey),
                ctypes.byref(ptype), buf, ctypes.sizeof(buf), ctypes.byref(req), 0,
            )
            if ok and ptype.value == 18:  # DEVPROP_TYPE_STRING
                return buf.value.strip()
            return ""

        INVALID_HANDLE = ctypes.c_void_p(-1).value
        DIGCF_PRESENT_ALL = 0x02 | 0x04
        found = {}

        for enum_name in ("BTHENUM", "BTHLE", "BTHLEDevice"):
            hinfo = setupapi.SetupDiGetClassDevsW(None, enum_name, None, DIGCF_PRESENT_ALL)
            if not hinfo or hinfo == INVALID_HANDLE:
                continue
            try:
                idx = 0
                while True:
                    did = _SP_DEVINFO_DATA()
                    did.cbSize = ctypes.sizeof(_SP_DEVINFO_DATA)
                    if not setupapi.SetupDiEnumDeviceInfo(hinfo, idx, ctypes.byref(did)):
                        break
                    idx += 1
                    ptype = wintypes.DWORD(0)
                    req = wintypes.DWORD(0)
                    bval = ctypes.c_ubyte(0)
                    ok = setupapi.SetupDiGetDevicePropertyW(
                        hinfo, ctypes.byref(did), ctypes.byref(key_bat),
                        ctypes.byref(ptype), ctypes.byref(bval), ctypes.sizeof(bval), ctypes.byref(req), 0,
                    )
                    if not ok or ptype.value != 3:  # DEVPROP_TYPE_BYTE
                        continue
                    pct = int(bval.value)
                    if not (0 <= pct <= 100):
                        continue
                    raw_name = _get_str_prop(hinfo, did, key_friendly) or _get_str_prop(hinfo, did, key_name)
                    if not raw_name:
                        continue
                    clean = raw_name
                    for suf in (" Hands-Free AG", " Hands-Free", " Transporte de Avrcp", " Avrcp Transport"):
                        if clean.lower().endswith(suf.lower()):
                            clean = clean[: -len(suf)].strip()
                    key_l = clean.lower()
                    if key_l not in found:
                        found[key_l] = {"name": clean, "percent": pct}
            finally:
                setupapi.SetupDiDestroyDeviceInfoList(hinfo)

        return list(found.values())
    except Exception:
        return []


def get_xinput_batteries():
    """Le nivel aproximado de bateria de controles Xbox via XInput (slots 0..3)."""
    dll = None
    for dll_name in ("xinput1_4", "xinput1_3"):
        try:
            dll = ctypes.WinDLL(dll_name)
            break
        except Exception:
            continue
    if dll is None:
        return []

    class _XINPUT_BATTERY_INFORMATION(ctypes.Structure):
        _fields_ = [("BatteryType", ctypes.c_ubyte), ("BatteryLevel", ctypes.c_ubyte)]

    try:
        dll.XInputGetBatteryInformation.argtypes = (
            wintypes.DWORD,
            ctypes.c_ubyte,
            ctypes.POINTER(_XINPUT_BATTERY_INFORMATION),
        )
        dll.XInputGetBatteryInformation.restype = wintypes.DWORD
        type_map = {1: "Com fio", 2: "Pilha alcalina", 3: "Recarregável", 255: "Desconhecida"}
        lvl_map = {0: "Vazia", 1: "Baixa", 2: "Média", 3: "Cheia"}
        out = []
        for slot in range(4):
            info = _XINPUT_BATTERY_INFORMATION()
            rc = dll.XInputGetBatteryInformation(slot, 0, ctypes.byref(info))
            if rc != 0 or info.BatteryType == 0:
                continue
            out.append({
                "slot": slot,
                "type_label": type_map.get(int(info.BatteryType), "Desconhecida"),
                "level_label": lvl_map.get(int(info.BatteryLevel), "Desconhecida"),
            })
        return out
    except Exception:
        return []


# --- BACKUP AUTOMATICO (SEM TOKEN.TXT) E HISTORICO SEGURO ---

BACKUP_FILES = (
    "config.json",
    "server.py",
    "wake_monitor.py",
    "youtube_search.py",
    "win_audio.py",
    "win_system.py",
    "bridge_features.py",
    "download_manager.py",
    "screen_capture.py",
    "etapa3_features.py",
    "ambient_display.py",
    "etapa4_features.py",
    "etapa_a_audio.py",
    "onboarding.py",
    "updater.py",
    "installer.py",
    "version.py",
    "mirror_geometry.py",
    "mirror_system.py",
    "mirror_stream.py",
    "clipboard_image.py",
    "upload_manager.py",
    "window_layouts.py",
    "monitor_ddc.py",
    "mp4_muxer.py",
    "replay_buffer.py",
    "phone_cam.py",
    "travel_tab.py",
    "screen_summary.py",
    "physical_triggers.py",
    "dualsense_hid.py",
    "ps5_bridge.py",
    "convidado.html",
    "painel.html",
    "manifest.webmanifest",
    "sw.js",
    "instalar-inicializacao.ps1",
    "testar-local.ps1",
    "rotinas.json",
    "avisos_config.json",
)


def create_safe_backup(reason="manual"):
    """Cria backup datado em backups\\backup-YYYYMMDD-HHMMSS sem incluir token.txt."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_reason = "".join(ch for ch in str(reason) if ch.isalnum() or ch in ("-", "_"))[:24]
    folder_name = f"backup-{stamp}" + (f"-{safe_reason}" if safe_reason else "")
    dest = BACKUPS_DIR / folder_name
    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    for fname in BACKUP_FILES:
        src = BASE / fname
        if src.exists():
            shutil.copy2(src, dest / fname)
            copied.append(fname)
    icons_src = BASE / "icons"
    if icons_src.exists():
        shutil.copytree(icons_src, dest / "icons", dirs_exist_ok=True)
        copied.append("icons/")
    # Garantia absoluta de nunca copiar token.txt
    token_copy = dest / "token.txt"
    if token_copy.exists():
        token_copy.unlink()
    return {"folder": str(dest), "name": folder_name, "files": copied, "token_excluded": True}


def record_history(command, ok, summary):
    """Registra apenas data, hora, comando e resumo curto — nunca token, texto enviado ou conteudo de arquivo."""
    now = datetime.datetime.now()
    entry = {
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M:%S"),
        "command": str(command),
        "ok": bool(ok),
        "result": str(summary)[:180],
    }
    with _HISTORY_LOCK:
        items = []
        if HISTORY_PATH.exists():
            try:
                loaded = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    items = loaded
            except Exception:
                items = []
        items.append(entry)
        if len(items) > MAX_HISTORY_ITEMS:
            items = items[-MAX_HISTORY_ITEMS:]
        try:
            HISTORY_PATH.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    return entry


def get_history(limit=40):
    with _HISTORY_LOCK:
        if not HISTORY_PATH.exists():
            return []
        try:
            loaded = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
            if not isinstance(loaded, list):
                return []
            return list(reversed(loaded[-max(1, min(int(limit), MAX_HISTORY_ITEMS)):]))
        except Exception:
            return []


def clear_history():
    """Limpa somente historico.json sem tocar em configuracoes, token, rotinas ou backups."""
    with _HISTORY_LOCK:
        prev_count = 0
        if HISTORY_PATH.exists():
            try:
                loaded = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    prev_count = len(loaded)
            except Exception:
                prev_count = 0
        try:
            HISTORY_PATH.write_text("[]", encoding="utf-8")
        except Exception as exc:
            return {"ok": False, "error": str(exc), "cleared_count": 0}
        return {"ok": True, "cleared_count": prev_count}


# --- TAMANHO DO PONTEIRO DO MOUSE (ACESSIBILIDADE OFICIAL DO WINDOWS) ---

def _cursor_size_label(level):
    if level <= 1:
        return "Normal"
    if level <= 3:
        return "Médio"
    if level <= 6:
        return "Grande"
    return "Bem grande"


def _cursor_level_to_px(level):
    return 32 + (level - 1) * 16


def get_cursor_size():
    """Le o tamanho oficial do ponteiro nas configuracoes de Acessibilidade do Windows."""
    level = None
    base_px = None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Accessibility", 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, "CursorSize")
            if isinstance(val, int):
                level = val
    except OSError:
        pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Cursors", 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, "CursorBaseSize")
            if isinstance(val, int):
                base_px = val
    except OSError:
        pass

    if level is None:
        if base_px is not None and base_px >= 32:
            level = max(CURSOR_MIN_LEVEL, min(CURSOR_MAX_LEVEL, round((base_px - 32) / 16) + 1))
        else:
            level = CURSOR_MIN_LEVEL
    else:
        level = max(CURSOR_MIN_LEVEL, min(CURSOR_MAX_LEVEL, int(level)))

    px = int(base_px) if (base_px is not None and 32 <= base_px <= 256) else _cursor_level_to_px(level)
    return {
        "supported": True,
        "level": level,
        "px": px,
        "label": _cursor_size_label(level),
        "is_default": level == CURSOR_MIN_LEVEL,
    }


def set_cursor_size(level):
    """Aplica e persiste o tamanho do ponteiro usando a chave oficial de Acessibilidade do Windows."""
    if not isinstance(level, int) or isinstance(level, bool) or not (CURSOR_MIN_LEVEL <= level <= CURSOR_MAX_LEVEL):
        raise ValueError(f"tamanho do ponteiro deve ser inteiro entre {CURSOR_MIN_LEVEL} e {CURSOR_MAX_LEVEL}")

    px = _cursor_level_to_px(level)
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Accessibility", 0, winreg.KEY_SET_VALUE
    ) as k:
        winreg.SetValueEx(k, "CursorSize", 0, winreg.REG_DWORD, level)

    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, r"Control Panel\Cursors", 0, winreg.KEY_SET_VALUE
    ) as k:
        winreg.SetValueEx(k, "CursorBaseSize", 0, winreg.REG_DWORD, px)

    flags = SPIF_UPDATEINIFILE | SPIF_SENDCHANGE
    spi_size_ok = bool(user32.SystemParametersInfoW(SPI_SETCURSORSIZE, 0, ctypes.c_void_p(px), flags))
    spi_reload_ok = bool(user32.SystemParametersInfoW(SPI_SETCURSORS, 0, None, 0))

    msg_res = ctypes.c_size_t(0)
    user32.SendMessageTimeoutW(
        HWND_BROADCAST,
        WM_SETTINGCHANGE,
        0,
        "Control Panel\\Cursors",
        SMTO_ABORTIFHUNG,
        1000,
        ctypes.byref(msg_res),
    )

    label = _cursor_size_label(level)
    applied = bool(spi_size_ok or spi_reload_ok)
    if level == CURSOR_MIN_LEVEL:
        msg = f"Ponteiro do mouse voltou ao tamanho normal ({px} px)."
    else:
        msg = f"Ponteiro do mouse ajustado para {label} (nível {level}, {px} px)."
    return {
        "ok": True,
        "level": level,
        "px": px,
        "label": label,
        "is_default": level == CURSOR_MIN_LEVEL,
        "applied_immediately": applied,
        "spi_size_ok": spi_size_ok,
        "spi_reload_ok": spi_reload_ok,
        "restarted_service": False,
        "message": msg,
    }
