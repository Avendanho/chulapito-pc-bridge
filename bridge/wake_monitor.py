"""Registro e aviso de despertar do notebook usando apenas APIs e logs oficiais do Windows.

- Nao requer privilegios de administrador e nao usa bibliotecas externas.
- Nao guarda senhas, titulos de janela, URLs, prints ou historico de navegacao.
- Nunca bloqueia o notebook sozinho e nunca altera configuracoes de senha.
"""

import ctypes
from ctypes import wintypes
import datetime
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import threading
import time

import win_system

BASE = Path(__file__).resolve().parent.parent
DESPERTARES_PATH = BASE / "despertares.json"
POWERSHELL_EXE = os.path.expandvars(r"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe")
POWERCFG_EXE = os.path.expandvars(r"%SystemRoot%\System32\powercfg.exe")

MAX_WAKE_EVENTS = 50
PHONE_WAKE_GRACE_SECONDS = 120.0
UNLOCK_WATCH_SECONDS = 60.0
RESUME_SETTLE_SECONDS = 5.0
CLOCK_JUMP_THRESHOLD_SECONDS = 15.0

WM_DESTROY = 0x0002
WM_POWERBROADCAST = 0x0218
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_APMRESUMESUSPEND = 0x0007
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_UNLOCK = 0x8
NOTIFY_FOR_THIS_SESSION = 0
HWND_MESSAGE = wintypes.HWND(-3)

_RE_NET = re.compile(
    r"(realtek|mediatek|wi-?fi|wireless|ethernet|gbe|\blan\b|network|adaptador de rede|mt79)",
    re.IGNORECASE,
)
_RE_POWER_BTN = re.compile(r"(power button|bot[aã]o de energia|recurso fixo.*energia)", re.IGNORECASE)
_RE_TIMER = re.compile(r"(wake timer|temporizador|despertador|\brtc\b|s4doze)", re.IGNORECASE)
_RE_KEYBOARD = re.compile(r"(keyboard|teclado)", re.IGNORECASE)
_RE_MOUSE = re.compile(r"(mouse|pointer|touchpad)", re.IGNORECASE)
_RE_LID = re.compile(r"(\blid\b|tampa)", re.IGNORECASE)
_RE_USB = re.compile(r"(\busb\b|xhci|\bhid\b)", re.IGNORECASE)
_RE_DEVICE = re.compile(r"(device|dispositivo)", re.IGNORECASE)


def _clean_short(text, max_len=80):
    clean = " ".join(str(text or "").replace("\u200e", "").split())
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 3].rstrip() + "..."


def _sanitize_app_names(raw_names, limit=12):
    """Aceita somente nomes curtos de apps, sem titulos pessoais."""
    if not isinstance(raw_names, (list, tuple)):
        return []
    out = []
    seen = set()
    for item in raw_names:
        name = _clean_short(item, 42)
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
        if len(out) >= limit:
            break
    return out


def classify_wake_source(source_type="", source_text="", timer_owner="", message="", lastwake_text=""):
    """Traduz a origem oficial de despertar do Windows para portugues simples."""
    st = str(source_type or "").strip()
    src = str(source_text or "").strip()
    owner = str(timer_owner or "").strip()
    msg = str(message or "").strip()
    lw = str(lastwake_text or "").strip()

    msg_source = ""
    m = re.search(r"(?:Ativar Origem|Wake Source)\s*:\s*([^\r\n]+)", msg, re.IGNORECASE)
    if m:
        msg_source = _clean_short(m.group(1), 80)

    combined = " | ".join(p for p in (src, owner, msg_source, lw) if p)

    # 1) Origem textual especifica primeiro (mais confiavel que somente o codigo numerico)
    if _RE_NET.search(combined):
        detail = _clean_short(src or msg_source or lw or "Adaptador de rede", 80)
        return "rede", "pela rede", detail
    if owner or _RE_TIMER.search(combined):
        detail = _clean_short(owner or src or msg_source or "Wake Timer", 80)
        return "despertador", "por despertador programado", detail
    if _RE_KEYBOARD.search(combined):
        detail = _clean_short(src or msg_source or lw or "Keyboard", 80)
        return "teclado", "pelo teclado", detail
    if _RE_MOUSE.search(combined):
        detail = _clean_short(src or msg_source or lw or "Mouse", 80)
        return "mouse", "pelo mouse", detail
    if _RE_LID.search(combined):
        detail = _clean_short(src or msg_source or lw or "Lid", 80)
        return "tampa", "ao abrir a tampa", detail
    if _RE_POWER_BTN.search(combined):
        detail = _clean_short(src or msg_source or lw or "Power Button", 80)
        return "botao_energia", "pelo botão de energia", detail
    if _RE_USB.search(combined):
        detail = _clean_short(src or msg_source or lw or "USB", 80)
        return "usb", "por um dispositivo USB", detail

    # 2) Fallback pelos codigos oficiais WakeSourceType do Power-Troubleshooter
    if st == "1":
        return "botao_energia", "pelo botão de energia", _clean_short(msg_source or "Power Button", 80)
    if st == "4":
        return "despertador", "por despertador programado", _clean_short(owner or msg_source or "Wake Timer", 80)
    if st == "2" or _RE_DEVICE.search(combined):
        return "dispositivo", "por um dispositivo do notebook", _clean_short(src or msg_source or lw or "Device", 80)

    detail = _clean_short(src or msg_source or lw or "Unknown", 80)
    return "desconhecido", "por motivo não informado pelo Windows", detail


def build_wake_sentence(time_hhmm, motivo_label, desbloqueado, esperado):
    """Monta frase amigavel em portugues simples para historico e aviso."""
    hhmm = str(time_hhmm or "--:--")[:5]
    if esperado:
        if desbloqueado:
            return f"Notebook acordou às {hhmm} {motivo_label} e foi desbloqueado."
        return f"Notebook acordou às {hhmm} {motivo_label} (tela continuou bloqueada)."
    if desbloqueado:
        return f"Notebook acordou às {hhmm} {motivo_label} e foi desbloqueado. Se não foi você, confira."
    return f"Notebook acordou às {hhmm} {motivo_label} (tela continuou bloqueada). Se não foi você, confira."


def is_session_unlocked():
    """Verifica se a sessao interativa atual esta desbloqueada via Win32 (sem alterar nada)."""
    if os.name != "nt":
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.OpenInputDesktop.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        user32.OpenInputDesktop.restype = wintypes.HANDLE
        user32.CloseDesktop.argtypes = (wintypes.HANDLE,)
        user32.CloseDesktop.restype = wintypes.BOOL
        hdesk = user32.OpenInputDesktop(0, False, 0x0001)
        if hdesk:
            user32.CloseDesktop(hdesk)
            return True
    except Exception:
        pass
    try:
        wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
        wts.WTSQuerySessionInformationW.argtypes = (
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.DWORD),
        )
        wts.WTSQuerySessionInformationW.restype = wintypes.BOOL
        wts.WTSFreeMemory.argtypes = (ctypes.c_void_p,)
        buf = ctypes.c_void_p()
        nb = wintypes.DWORD(0)
        ok = wts.WTSQuerySessionInformationW(0, 0xFFFFFFFF, 25, ctypes.byref(buf), ctypes.byref(nb))
        if ok and buf.value:
            try:
                vals = (ctypes.c_uint32 * 5).from_address(buf.value)
                # WTSINFOEXW: Level=1, SessionId, SessionState (0=Active), ...
                if nb.value >= 12 and vals[0] == 1:
                    return vals[2] == 0
            finally:
                wts.WTSFreeMemory(buf)
    except Exception:
        pass
    return False


def _query_powercfg_lastwake():
    if os.name != "nt" or not Path(POWERCFG_EXE).exists():
        return ""
    try:
        r = subprocess.run(
            [POWERCFG_EXE, "/lastwake"],
            capture_output=True,
            text=True,
            timeout=4,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if r.returncode == 0 and r.stdout:
            return _clean_short(r.stdout, 240)
    except Exception:
        pass
    return ""


def query_latest_windows_wake_event(include_lastwake=True):
    """Consulta o ultimo evento oficial Power-Troubleshooter Event ID 1 no log System."""
    if os.name != "nt" or not Path(POWERSHELL_EXE).exists():
        return None
    script = (
        "$e = Get-WinEvent -FilterHashtable @{LogName='System'; "
        "ProviderName='Microsoft-Windows-Power-Troubleshooter'; Id=1} "
        "-MaxEvents 1 -ErrorAction SilentlyContinue; "
        "if (-not $e) { exit 0 }; "
        "$xml = [xml]$e.ToXml(); "
        "$p = @{}; "
        "foreach ($d in $xml.Event.EventData.Data) { $p[$d.Name] = [string]$d.'#text' }; "
        "[PSCustomObject]@{"
        "record_id = [int64]$e.RecordId; "
        "time_created = $e.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss'); "
        "wake_source_type = [string]$p['WakeSourceType']; "
        "wake_source_text = [string]$p['WakeSourceText']; "
        "wake_timer_owner = [string]$p['WakeTimerOwner']; "
        "sleep_time = [string]$p['SleepTime']; "
        "wake_time = [string]$p['WakeTime']; "
        "message = [string]$e.Message"
        "} | ConvertTo-Json -Compress"
    )
    try:
        r = subprocess.run(
            [POWERSHELL_EXE, "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=6,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if r.returncode == 0 and r.stdout.strip():
            data = json.loads(r.stdout.strip().splitlines()[-1])
            if isinstance(data, dict):
                if include_lastwake and not str(data.get("wake_source_text", "")).strip():
                    data["lastwake_text"] = _query_powercfg_lastwake()
                else:
                    data["lastwake_text"] = ""
                return data
    except Exception:
        pass
    return None


class WakeMonitor:
    """Monitora retorno de suspensao, registra no historico e gera aviso quando inesperado."""

    def __init__(
        self,
        alert_manager=None,
        get_open_app_names_fn=None,
        storage_path=None,
        enable_windows_hooks=True,
    ):
        self._lock = threading.Lock()
        self._alerts = alert_manager
        self._get_open_app_names_fn = get_open_app_names_fn
        self._storage_path = Path(storage_path) if storage_path else DESPERTARES_PATH
        self._enable_windows_hooks = bool(enable_windows_hooks)

        self._events = self._load_events()
        self._phone_wake_ts = -999999.0
        self._last_seen_record_id = None
        self._last_recorded_mono = -999999.0
        self._pending_unlock_watch = None  # {"wake_id": str, "until_mono": float}
        self._resume_signal = threading.Event()
        self._unlock_signal = threading.Event()
        self._stop = threading.Event()
        self._poll_thread = None
        self._wnd_thread = None
        self._hwnd = None

    def _load_events(self):
        if not self._storage_path.exists():
            return []
        try:
            loaded = json.loads(self._storage_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                return [x for x in loaded if isinstance(x, dict)]
        except Exception:
            pass
        return []

    def _save_events_locked(self):
        try:
            self._storage_path.write_text(
                json.dumps(self._events[-MAX_WAKE_EVENTS:], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def mark_phone_wake_intent(self, now_mono=None):
        """Marca que o celular acabou de pedir/confirmar o despertar pela ponte."""
        now_m = time.monotonic() if now_mono is None else float(now_mono)
        with self._lock:
            self._phone_wake_ts = now_m
        return now_m

    def _is_phone_wake_recent_locked(self, now_m):
        return (now_m - self._phone_wake_ts) <= PHONE_WAKE_GRACE_SECONDS

    def _safe_snapshot_apps(self, explicit_apps=None):
        if explicit_apps is not None:
            return _sanitize_app_names(explicit_apps)
        if not self._get_open_app_names_fn:
            return []
        try:
            return _sanitize_app_names(self._get_open_app_names_fn())
        except Exception:
            return []

    def record_wake_event(self, event_info=None, unlocked=None, app_names=None, now_mono=None):
        """Registra um despertar classificado e emite aviso apenas quando inesperado."""
        info = event_info if isinstance(event_info, dict) else {}
        now_m = time.monotonic() if now_mono is None else float(now_mono)
        now_dt = datetime.datetime.now()

        tc = str(info.get("time_created", "")).strip()
        if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", tc):
            date_str, time_str = tc.split(" ", 1)
        else:
            date_str = now_dt.strftime("%Y-%m-%d")
            time_str = now_dt.strftime("%H:%M:%S")
        hhmm = time_str[:5]

        motivo_key, motivo_label, detalhe_tecnico = classify_wake_source(
            source_type=info.get("wake_source_type", ""),
            source_text=info.get("wake_source_text", ""),
            timer_owner=info.get("wake_timer_owner", ""),
            message=info.get("message", ""),
            lastwake_text=info.get("lastwake_text", ""),
        )

        if unlocked is None:
            desbloqueado = bool(is_session_unlocked())
        else:
            desbloqueado = bool(unlocked)

        apps_abertos = self._safe_snapshot_apps(app_names)
        wake_id = "wake_" + secrets.token_urlsafe(6)
        rec_id = info.get("record_id")

        with self._lock:
            esperado = (motivo_key == "rede") or self._is_phone_wake_recent_locked(now_m)
            message = build_wake_sentence(hhmm, motivo_label, desbloqueado, esperado)
            entry = {
                "id": wake_id,
                "record_id": rec_id,
                "date": date_str,
                "time": time_str,
                "motivo_key": motivo_key,
                "motivo": motivo_label,
                "detalhe_tecnico": detalhe_tecnico,
                "desbloqueado": desbloqueado,
                "desbloqueado_em": time_str if desbloqueado else "",
                "esperado": esperado,
                "virou_aviso": False,
                "alert_id": None,
                "apps_abertos": apps_abertos,
                "message": message,
            }
            if isinstance(rec_id, int):
                self._last_seen_record_id = rec_id
            self._last_recorded_mono = now_m
            self._events.append(entry)
            self._events = self._events[-MAX_WAKE_EVENTS:]
            if not desbloqueado:
                self._pending_unlock_watch = {"wake_id": wake_id, "until_mono": now_m + UNLOCK_WATCH_SECONDS}
            else:
                self._pending_unlock_watch = None
            self._save_events_locked()

        hist_cmd = "despertar" if esperado else "despertar_inesperado"
        try:
            win_system.record_history(hist_cmd, True, message)
        except Exception:
            pass

        if (not esperado) and self._alerts is not None:
            try:
                alert = self._alerts.emit(
                    "despertar_inesperado",
                    message,
                    extra={
                        "wake_id": wake_id,
                        "motivo": motivo_label,
                        "desbloqueado": desbloqueado,
                        "apps_abertos": apps_abertos,
                    },
                )
                if isinstance(alert, dict) and alert.get("id") is not None:
                    with self._lock:
                        for ev in self._events:
                            if ev.get("id") == wake_id:
                                ev["virou_aviso"] = True
                                ev["alert_id"] = alert["id"]
                                break
                        self._save_events_locked()
                        entry["virou_aviso"] = True
                        entry["alert_id"] = alert["id"]
            except Exception:
                pass

        return dict(entry)

    def update_unlock_for_wake(self, wake_id, unlocked_hhmm=None, app_names=None):
        """Atualiza um despertar recente quando a sessao e desbloqueada em seguida, sem duplicar aviso."""
        hhmm = unlocked_hhmm or datetime.datetime.now().strftime("%H:%M:%S")
        new_apps = self._safe_snapshot_apps(app_names)
        alert_id = None
        new_message = None
        apps_final = None
        motivo_label = None
        esperado = True

        with self._lock:
            target = next((ev for ev in self._events if ev.get("id") == wake_id), None)
            if not target or target.get("desbloqueado"):
                return None
            target["desbloqueado"] = True
            target["desbloqueado_em"] = hhmm
            if new_apps:
                merged = _sanitize_app_names(list(target.get("apps_abertos") or []) + new_apps)
                target["apps_abertos"] = merged
            apps_final = list(target.get("apps_abertos") or [])
            motivo_label = target.get("motivo")
            esperado = bool(target.get("esperado"))
            new_message = build_wake_sentence(
                str(target.get("time", ""))[:5],
                motivo_label,
                True,
                esperado,
            )
            target["message"] = new_message
            alert_id = target.get("alert_id")
            self._pending_unlock_watch = None
            self._save_events_locked()
            snapshot = dict(target)

        try:
            win_system.record_history("despertar" if esperado else "despertar_inesperado", True, new_message)
        except Exception:
            pass

        if alert_id is not None and self._alerts is not None and hasattr(self._alerts, "update_alert"):
            try:
                self._alerts.update_alert(
                    alert_id,
                    new_message,
                    extra={
                        "wake_id": wake_id,
                        "motivo": motivo_label,
                        "desbloqueado": True,
                        "apps_abertos": apps_final,
                    },
                    mark_unread=True,
                )
            except Exception:
                pass
        return snapshot

    def list_wakes(self, filtro="todos", limit=30):
        flt = str(filtro or "todos").strip().lower()
        lim = max(1, min(int(limit or 30), MAX_WAKE_EVENTS))
        with self._lock:
            all_items = list(reversed(self._events))
            avisos_count = sum(1 for x in all_items if not x.get("esperado"))
            if flt == "avisos":
                selected = [dict(x) for x in all_items if not x.get("esperado")]
            else:
                selected = [dict(x) for x in all_items]
        return {
            "ok": True,
            "filtro": "avisos" if flt == "avisos" else "todos",
            "despertares": selected[:lim],
            "total": len(all_items),
            "avisos_count": avisos_count,
        }

    def get_latest_summary(self):
        with self._lock:
            if not self._events:
                return None
            ev = self._events[-1]
            return {
                "date": ev.get("date"),
                "time": ev.get("time"),
                "motivo": ev.get("motivo"),
                "desbloqueado": bool(ev.get("desbloqueado")),
                "esperado": bool(ev.get("esperado")),
                "message": ev.get("message"),
                "apps_abertos": list(ev.get("apps_abertos") or []),
            }

    def start(self):
        with self._lock:
            if self._poll_thread and self._poll_thread.is_alive():
                return
            self._stop.clear()

        if os.name == "nt" and self._enable_windows_hooks and os.environ.get("CHULAPITO_DISABLE_WAKE_HOOKS") != "1":
            baseline = query_latest_windows_wake_event(include_lastwake=False)
            if isinstance(baseline, dict) and isinstance(baseline.get("record_id"), int):
                with self._lock:
                    self._last_seen_record_id = baseline["record_id"]

            self._poll_thread = threading.Thread(target=self._poll_loop, name="wake-monitor-poll", daemon=True)
            self._poll_thread.start()
            self._wnd_thread = threading.Thread(target=self._win32_window_loop, name="wake-monitor-wnd", daemon=True)
            self._wnd_thread.start()

    def stop(self):
        self._stop.set()
        self._resume_signal.set()
        self._unlock_signal.set()
        hwnd = self._hwnd
        if hwnd and os.name == "nt":
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            except Exception:
                pass

    def _win32_window_loop(self):
        """Janela oculta HWND_MESSAGE para capturar WM_POWERBROADCAST e WTS_SESSION_UNLOCK."""
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)

            LRESULT = ctypes.c_ssize_t
            WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

            class WNDCLASSEXW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.UINT),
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
                    ("hIconSm", wintypes.HICON),
                ]

            def _wnd_proc(hwnd, msg, wparam, lparam):
                if msg == WM_POWERBROADCAST and wparam in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
                    self._resume_signal.set()
                elif msg == WM_WTSSESSION_CHANGE and wparam == WTS_SESSION_UNLOCK:
                    self._unlock_signal.set()
                elif msg == WM_DESTROY:
                    user32.PostQuitMessage(0)
                    return 0
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            wnd_proc_cb = WNDPROC(_wnd_proc)
            cls_name = f"ChulapitoWakeMonitor_{os.getpid()}"
            hinst = kernel32.GetModuleHandleW(None)
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = wnd_proc_cb
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassExW(ctypes.byref(wc))

            hwnd = user32.CreateWindowExW(
                0, cls_name, "ChulapitoWakeMonitor", 0, 0, 0, 0, 0, HWND_MESSAGE, None, hinst, None
            )
            if not hwnd:
                return
            self._hwnd = hwnd
            try:
                wtsapi32.WTSRegisterSessionNotification(hwnd, NOTIFY_FOR_THIS_SESSION)
            except Exception:
                pass

            msg_struct = wintypes.MSG()
            while not self._stop.is_set() and user32.GetMessageW(ctypes.byref(msg_struct), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg_struct))
                user32.DispatchMessageW(ctypes.byref(msg_struct))

            try:
                wtsapi32.WTSUnRegisterSessionNotification(hwnd)
            except Exception:
                pass
            self._hwnd = None
        except Exception:
            pass

    def _poll_loop(self):
        last_wall = time.time()
        last_mono = time.monotonic()
        while not self._stop.is_set():
            try:
                now_wall = time.time()
                now_mono = time.monotonic()
                wall_gap = now_wall - last_wall
                mono_gap = now_mono - last_mono
                last_wall, last_mono = now_wall, now_mono

                triggered_by_signal = self._resume_signal.is_set()
                if triggered_by_signal:
                    self._resume_signal.clear()

                clock_jump = (wall_gap - mono_gap) >= CLOCK_JUMP_THRESHOLD_SECONDS

                if triggered_by_signal or clock_jump:
                    if self._stop.wait(RESUME_SETTLE_SECONDS):
                        break
                    ev = query_latest_windows_wake_event(include_lastwake=True)
                    with self._lock:
                        already = (
                            isinstance(ev, dict)
                            and isinstance(ev.get("record_id"), int)
                            and ev["record_id"] == self._last_seen_record_id
                        )
                        too_soon = (time.monotonic() - self._last_recorded_mono) < 20.0
                    if not already and not too_soon:
                        self.record_wake_event(ev or {})
                else:
                    # Verifica periodicamente se ha novo Event ID 1 que nao disparou sinal de janela
                    ev = query_latest_windows_wake_event(include_lastwake=False)
                    if isinstance(ev, dict) and isinstance(ev.get("record_id"), int):
                        with self._lock:
                            is_new = (
                                self._last_seen_record_id is not None
                                and ev["record_id"] > self._last_seen_record_id
                            )
                            too_soon = (time.monotonic() - self._last_recorded_mono) < 20.0
                        if is_new and not too_soon:
                            ev["lastwake_text"] = _query_powercfg_lastwake() if not ev.get("wake_source_text") else ""
                            self.record_wake_event(ev)

                # Se houve despertar bloqueado recentemente, acompanha desbloqueio por ate 60s
                with self._lock:
                    watch = dict(self._pending_unlock_watch) if self._pending_unlock_watch else None
                if watch:
                    if time.monotonic() > watch["until_mono"]:
                        with self._lock:
                            self._pending_unlock_watch = None
                    elif self._unlock_signal.is_set() or is_session_unlocked():
                        self._unlock_signal.clear()
                        self.update_unlock_for_wake(watch["wake_id"])
            except Exception:
                pass

            # Espera leve de 4s se estiver acompanhando desbloqueio, ou 10s no normal
            wait_s = 3.0 if self._pending_unlock_watch else 10.0
            self._stop.wait(wait_s)
