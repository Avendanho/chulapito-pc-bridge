"""Modulos de extensao da ponte ChulapitoPCBridge: Jogos da Steam, Discord seguro, Avisos Inteligentes e Rotinas por horario."""

import datetime
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
import winreg

import win_system

BRIDGE_DIR = Path(__file__).resolve().parent
BASE = BRIDGE_DIR.parent
STEAM_DIR = Path(os.path.expandvars(r"%PROGRAMFILES(X86)%\Steam"))
STEAM_EXE = STEAM_DIR / "steam.exe"

AVISOS_CONFIG_PATH = BASE / "avisos_config.json"
AVISOS_STATE_PATH = BASE / "avisos_state.json"
ROTINAS_PATH = BASE / "rotinas.json"

# IDs e ferramentas da Steam que nao sao jogos lancaveis no modo jogo
STEAM_EXCLUDED_APPIDS = frozenset({
    "228980",  # Steamworks Common Redistributables
    "431960",  # Wallpaper Engine (utilitario de papel de parede)
    "1070560",  # Steam Linux Runtime
    "1391110",  # Steam Linux Runtime - Soldier
    "1628350",  # Steam Linux Runtime - Sniper
})
STEAM_EXCLUDED_NAME_RE = re.compile(
    r"(steamworks common redistributables|steam linux runtime|^proton\b|wallpaper engine)",
    re.IGNORECASE,
)
STEAM_GAME_ID_RE = re.compile(r"^steam_(\d{1,10})$")

DEFAULT_ALERT_CONFIG = {
    "bateria_baixa": True,
    "bateria_cheia": False,  # Desligado por padrao; usuario ativa se quiser
    "bateria_drenando_ac": True,
    "steam_download": True,
    "download_concluido": True,
    "download_travado": True,
    "chamada_discord": True,
    "reuniao_comecando": True,
    "temperatura_alta": True,
    "cpu_alta": True,
    "gpu_alta": True,
    "ponte_reiniciada": True,
    "ponte_queda_recuperada": True,
    "despertar_inesperado": True,
    "modo_dormir_iminente": True,
    "presenca_bloqueio_iminente": True,
    "chegada_sugestao": True,
    "foco_concluido": True,
}
URGENT_ALERT_TYPES = frozenset({
    "temperatura_alta",
    "despertar_inesperado",
    "modo_dormir_iminente",
    "presenca_bloqueio_iminente",
})
DEFAULT_HEALTH_THRESHOLDS = {
    "cpu_percent": 90,
    "gpu_percent": 95,
    "cpu_temp_c": 90,
    "gpu_temp_c": 85,
    "bateria_baixa_percent": 20,
    "download_travado_seg": 180,
    "cooldown_padrao_seg": 180,
}
ALERT_LABELS = {
    "bateria_baixa": "Bateria baixa fora da tomada",
    "bateria_cheia": "Bateria cheia na tomada (>= 98%)",
    "bateria_drenando_ac": "Bateria descarregando mesmo na tomada",
    "steam_download": "Download/instalacao da Steam concluido",
    "download_concluido": "Download no notebook concluido",
    "download_travado": "Download parado sem progresso",
    "chamada_discord": "Call ativa no Discord (microfone em uso)",
    "reuniao_comecando": "Reuniao aberta/iniciada (Meet, Zoom, Teams)",
    "temperatura_alta": "GPU ou CPU quente por tempo sustentado",
    "cpu_alta": "Uso elevado de CPU por tempo sustentado",
    "gpu_alta": "Uso elevado de GPU por tempo sustentado",
    "ponte_reiniciada": "Ponte reiniciou e voltou ao ar",
    "ponte_queda_recuperada": "Ponte caiu e se recuperou automaticamente",
    "foco_concluido": "Sessao de foco de estudo concluida",
    "despertar_inesperado": "Notebook acordou de suspensão sem comando meu",
    "modo_dormir_iminente": "Modo dormir prestes a executar",
    "presenca_bloqueio_iminente": "Presenca prestes a bloquear o notebook",
    "chegada_sugestao": "Sugestao de rotina ao voltar para casa",
}
ALERT_COOLDOWN_SECONDS = {
    "chamada_discord": 120.0,
    "reuniao_comecando": 120.0,
    "bateria_baixa": 300.0,
    "bateria_cheia": 300.0,
    "bateria_drenando_ac": 300.0,
    "temperatura_alta": 180.0,
    "cpu_alta": 180.0,
    "gpu_alta": 180.0,
    "download_travado": 300.0,
    "chegada_sugestao": 300.0,
}
DEFAULT_QUIET_HOURS = {
    "silencio_ativo": False,
    "silencio_inicio": "23:00",
    "silencio_fim": "07:00",
}

ALLOWED_ROUTINE_SCENES = frozenset({"modo_cinema", "modo_jogo", "modo_estudo", "modo_dormir"})
ROUTINE_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
DAY_NAMES_PT = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sab", "Dom"]
MAX_ROUTINES = 20
MAX_ALERTS_STORED = 80


# =============================================================================
# 1. STEAM: JOGOS INSTALADOS, CAPAS LOCAIS E DETECCAO DE DOWNLOAD CONCLUIDO
# =============================================================================

def _parse_acf_fields(text):
    out = {}
    for key in ("appid", "name", "StateFlags", "SizeOnDisk", "BytesToDownload", "BytesDownloaded", "installdir"):
        m = re.search(rf'"{key}"\s+"([^"]*)"', text)
        out[key] = m.group(1) if m else ""
    return out


def _get_steam_library_paths():
    if not STEAM_DIR.exists():
        return []
    vdf = STEAM_DIR / "steamapps" / "libraryfolders.vdf"
    libs = []
    if vdf.exists():
        try:
            txt = vdf.read_text(encoding="utf-8", errors="ignore")
            for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
                p = Path(m.group(1).replace("\\\\", "\\"))
                if p.exists() and p not in libs:
                    libs.append(p)
        except Exception:
            pass
    if STEAM_DIR not in libs:
        libs.insert(0, STEAM_DIR)
    return libs


def _find_local_steam_cover(appid):
    """Procura capa ou icone ja em cache local da Steam (sem baixar nada de fora)."""
    cache_root = STEAM_DIR / "appcache" / "librarycache"
    if not cache_root.exists():
        return None
    app_dir = cache_root / str(appid)
    candidates = []
    if app_dir.is_dir():
        all_imgs = [
            p for p in app_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
        ]
        # Ordem de preferencia: header paisagem > capsule/600x900 > hero > logo > qualquer jpg local
        priorities = (
            lambda p: "library_header" in p.name.lower(),
            lambda p: p.name.lower() == "header.jpg",
            lambda p: "library_capsule" in p.name.lower(),
            lambda p: "library_600x900" in p.name.lower(),
            lambda p: p.name.lower() == "library_hero.jpg",
            lambda p: p.name.lower() == "logo.png",
            lambda p: "blur" not in p.name.lower(),
        )
        for pred in priorities:
            matches = sorted([p for p in all_imgs if pred(p)], key=lambda x: len(x.name))
            if matches:
                return matches[0]
        if all_imgs:
            return all_imgs[0]

    # Formato antigo direto em librarycache/<appid>_header.jpg etc.
    for suf in ("_header.jpg", "_library_600x900.jpg", "_icon.jpg"):
        p = cache_root / f"{appid}{suf}"
        if p.is_file():
            candidates.append(p)
    return candidates[0] if candidates else None


def _format_bytes_gb(raw_bytes):
    try:
        b = int(raw_bytes)
        if b <= 0:
            return ""
        gb = b / (1024 ** 3)
        if gb >= 1.0:
            return f"{gb:.1f} GB"
        mb = b / (1024 ** 2)
        return f"{mb:.0f} MB"
    except Exception:
        return ""


def scan_steam_manifests():
    """Le todos os appmanifest_*.acf das bibliotecas Steam locais."""
    if not STEAM_EXE.exists():
        return False, []
    entries = []
    seen = set()
    for lib in _get_steam_library_paths():
        sa = lib / "steamapps"
        if not sa.is_dir():
            continue
        for acf in sorted(sa.glob("appmanifest_*.acf")):
            try:
                f = _parse_acf_fields(acf.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                continue
            appid = f.get("appid", "").strip()
            name = f.get("name", "").strip()
            if not appid.isdigit() or not name or appid in seen:
                continue
            seen.add(appid)
            try:
                flags = int(f.get("StateFlags") or "0")
            except ValueError:
                flags = 0
            try:
                btd = int(f.get("BytesToDownload") or "0")
            except ValueError:
                btd = 0
            try:
                bd = int(f.get("BytesDownloaded") or "0")
            except ValueError:
                bd = 0
            entries.append({
                "appid": appid,
                "name": name,
                "flags": flags,
                "size_bytes": f.get("SizeOnDisk", ""),
                "bytes_to_download": btd,
                "bytes_downloaded": bd,
                "installed": bool(flags & 4),
                "update_required": bool(flags & 2),
                "downloading": bool(flags & (256 | 1024 | 2048 | 4096)) or (btd > 0 and bd < btd and bool(flags & 1024)),
            })
    return True, entries


def scan_installed_steam_games():
    """Retorna somente jogos reais instalados na Steam local com capa local (sem baixar nada)."""
    steam_ok, manifests = scan_steam_manifests()
    if not steam_ok:
        return {
            "ok": True,
            "steam_instalada": False,
            "jogos": [],
            "total": 0,
            "aviso": "Steam nao foi encontrada em C:\\Program Files (x86)\\Steam neste notebook.",
        }

    games = []
    for item in manifests:
        appid = item["appid"]
        name = item["name"]
        if not item["installed"]:
            continue
        if appid in STEAM_EXCLUDED_APPIDS or STEAM_EXCLUDED_NAME_RE.search(name):
            continue
        cover = _find_local_steam_cover(appid)
        game_id = f"steam_{appid}"
        games.append({
            "id": game_id,
            "appid": appid,
            "nome": name,
            "tamanho": _format_bytes_gb(item["size_bytes"]),
            "atualizacao_pendente": item["update_required"],
            "baixando": item["downloading"],
            "tem_capa_local": cover is not None,
            "capa_url": f"/steam-capa/{game_id}" if cover is not None else None,
        })

    games.sort(key=lambda g: g["nome"].lower())
    aviso = "" if games else "Steam instalada, mas nenhum jogo instalado foi encontrado nas bibliotecas locais."
    return {
        "ok": True,
        "steam_instalada": True,
        "jogos": games,
        "total": len(games),
        "aviso": aviso,
    }


def detect_running_steam_game():
    """Detecta jogo Steam rodando inspecionando caminhos de processo em \\steamapps\\common\\
    (evita HKCU\\Software\\Valve\\Steam RunningAppID que falha com WinError 5 nesta maquina).
    """
    try:
        TH32CS_SNAPPROCESS = 0x00000002
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class _PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        excluded_dirs = ("wallpaper_engine", "steamworks shared", "steamlinuxruntime", "proton")
        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap == wintypes.HANDLE(-1).value or not snap:
            return None
        try:
            pe = _PROCESSENTRY32W()
            pe.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = kernel32.Process32FirstW(snap, ctypes.byref(pe))
            buf = ctypes.create_unicode_buffer(1024)
            while ok:
                pid = int(pe.th32ProcessID)
                if pid > 4:
                    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                    if hproc:
                        try:
                            sz = wintypes.DWORD(len(buf))
                            if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(sz)):
                                low = buf.value.lower()
                                idx = low.find("\\steamapps\\common\\")
                                if idx >= 0:
                                    folder = low[idx + len("\\steamapps\\common\\"):].split("\\", 1)[0]
                                    if folder and not any(ex in folder for ex in excluded_dirs):
                                        return folder
                        finally:
                            kernel32.CloseHandle(hproc)
                ok = kernel32.Process32NextW(snap, ctypes.byref(pe))
        finally:
            kernel32.CloseHandle(snap)
    except Exception:
        return None
    return None


def validate_installed_steam_game(game_id):
    """Valida se game_id (steam_<appid>) corresponde a um jogo real instalado na Steam agora."""
    if not isinstance(game_id, str):
        return None, "identificador de jogo invalido"
    m = STEAM_GAME_ID_RE.match(game_id.strip())
    if not m:
        return None, "identificador de jogo fora do formato permitido (steam_<appid>)"
    listing = scan_installed_steam_games()
    if not listing["steam_instalada"]:
        return None, listing["aviso"]
    for g in listing["jogos"]:
        if g["id"] == game_id.strip():
            return g, None
    return None, "jogo nao encontrado entre os jogos instalados da Steam neste notebook"


def resolve_steam_cover_path(game_id):
    """Resolve caminho absoluto seguro de capa local somente para jogo Steam instalado."""
    game, err = validate_installed_steam_game(game_id)
    if err or not game:
        return None, None
    cover = _find_local_steam_cover(game["appid"])
    if not cover or not cover.is_file():
        return None, None
    # Garante que o arquivo realmente esta dentro de Steam\appcache\librarycache
    cache_root = (STEAM_DIR / "appcache" / "librarycache").resolve()
    try:
        resolved = cover.resolve()
        resolved.relative_to(cache_root)
    except Exception:
        return None, None
    ext = resolved.suffix.lower()
    ctype = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
    }.get(ext, "application/octet-stream")
    return resolved, ctype


# =============================================================================
# 2. DISCORD: INVESTIGACAO HONESTA E STATUS SEGURO (SEM TOKEN / SEM CLIQUE FRAGIL)
# =============================================================================

DISCORD_UNAVAILABLE_REASON = (
    "Discord para Windows nao oferece CLI oficial nem API local sem autenticacao: "
    "o pipe local discord-ipc-0 exige App no Discord Developer Portal + token OAuth2 (proibido aqui), "
    "e nao ha atalho padrao para sair da call nem leitura de estado sem token. "
    "Para habilitar com seguranca no futuro, configure atalhos globais dedicados em Discord > Configuracoes > Atalhos do Teclado."
)

DISCORD_SHORT_REASON = "Indisponivel: requer atalho global no Discord ou token OAuth2 RPC (nao armazenado)"


def _has_valid_discord_vks(spec):
    if not isinstance(spec, dict):
        return False
    vks = spec.get("vks")
    return (
        isinstance(vks, list)
        and 1 <= len(vks) <= 4
        and all(isinstance(vk, int) and not isinstance(vk, bool) and 1 <= vk <= 254 for vk in vks)
    )


def get_discord_status(proc_snapshot=None, commands_cfg=None):
    running = False
    if isinstance(proc_snapshot, dict):
        running = bool(proc_snapshot.get("discord.exe"))
    cmds = commands_cfg if isinstance(commands_cfg, dict) else {}
    mute_spec = cmds.get("discord_mudo")
    deafen_spec = cmds.get("discord_ensurdecer")
    disc_spec = cmds.get("discord_sair_call")
    if (
        _has_valid_discord_vks(mute_spec)
        and _has_valid_discord_vks(deafen_spec)
        and _has_valid_discord_vks(disc_spec)
    ):
        return {
            "running": running,
            "available": True,
            "state_readable": False,
            "mode": "global_keybinds",
            "shortcuts": {
                "mute": str(mute_spec.get("shortcut_label", "Ctrl + Shift + Alt + M")),
                "deafen": str(deafen_spec.get("shortcut_label", "Ctrl + Shift + Alt + D")),
                "disconnect": str(disc_spec.get("shortcut_label", "Ctrl + Shift + Alt + K")),
            },
            "short_reason": "Atalhos globais do Discord configurados (funciona em segundo plano; estado interno nao e lido).",
            "reason": "Controle via atalhos globais fixos configurados no Discord (sem token do Discord e sem roubar foco do jogo).",
        }
    return {
        "running": running,
        "available": False,
        "state_readable": False,
        "short_reason": DISCORD_SHORT_REASON,
        "reason": DISCORD_UNAVAILABLE_REASON,
    }


# =============================================================================
# 3. AVISOS INTELIGENTES (SEM SPAM, COM CURSOR DE ULTIMA LEITURA E TOGGLES)
# =============================================================================

def _hhmm_to_minutes(hhmm):
    m = ROUTINE_TIME_RE.match(str(hhmm or "").strip())
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def _check_mic_active_in_registry(match_substrings):
    """Consulta ConsentStore\\microphone para detectar microfone ativo sem ler audio nem conteudo."""
    base_roots = (
        r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone\NonPackaged",
        r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone",
    )
    needles = tuple(s.lower() for s in match_substrings)
    for root_path in base_roots:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, root_path, 0, winreg.KEY_READ) as root_key:
                idx = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(root_key, idx)
                        idx += 1
                    except OSError:
                        break
                    low = sub_name.lower()
                    if not any(n in low for n in needles):
                        continue
                    try:
                        with winreg.OpenKey(root_key, sub_name, 0, winreg.KEY_READ) as sk:
                            start_val, _ = winreg.QueryValueEx(sk, "LastUsedTimeStart")
                            stop_val, _ = winreg.QueryValueEx(sk, "LastUsedTimeStop")
                            if isinstance(start_val, int) and start_val > 0 and stop_val == 0:
                                return True
                    except OSError:
                        continue
        except OSError:
            continue
    return False


def _detect_meeting_platform():
    """Detecta reuniao aberta/ativa (Google Meet, Zoom, Teams) sem guardar titulo ou codigo da reuniao."""
    user32 = ctypes.windll.user32
    found = [None]
    meet_code_re = re.compile(r"\bmeet\s*[-–—]\s*[a-z]{3}-[a-z]{4}-[a-z]{3}\b", re.IGNORECASE)

    def _cb(hwnd, _lp):
        if found[0] or not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0 or length > 512:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        tl = title.lower()
        if meet_code_re.search(title) or ("google meet" in tl and "online video calls" not in tl and "chamadas de video" not in tl):
            found[0] = "Google Meet"
            return False
        if any(k in tl for k in ("zoom meeting", "zoom webinar", "reunião do zoom", "reuniao do zoom", "joining meeting")):
            found[0] = "Zoom"
            return False
        if "microsoft teams" in tl and any(k in tl for k in ("| meeting", "| reunião", "| reuniao", "| call", "| chamada")):
            found[0] = "Microsoft Teams"
            return False
        return True

    try:
        cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(cb_type(_cb), 0)
    except Exception:
        pass
    if found[0]:
        return found[0]
    if _check_mic_active_in_registry(("msteams", "teams.exe")):
        return "Microsoft Teams"
    if _check_mic_active_in_registry(("zoom.exe",)):
        return "Zoom"
    return None


class AlertManager:
    def __init__(self, get_state_fn=None):
        self._lock = threading.Lock()
        self._get_state_fn = get_state_fn
        self._stop = threading.Event()
        self._thread = None
        self._config, self._quiet = self._load_config()
        state = self._load_state()
        self._alerts = state.get("alerts", [])
        self._next_id = int(state.get("next_id", 1))
        self._last_read_id = int(state.get("last_read_id", 0))
        self._last_emit_mono = {}

        # Estados internos anti-spam (latched)
        self._low_bat_latched = False
        self._full_bat_latched = False
        self._gpu_hot_since = None
        self._gpu_hot_latched = False
        self._cpu_hot_since = None
        self._cpu_hot_latched = False
        self._discord_call_latched = False
        self._discord_call_absent = 0
        self._meeting_latched = False
        self._meeting_absent = 0
        self._steam_downloading = {}  # appid -> name
        self._steam_initialized = False
        self._scene_silenced = False
        self._scene_silenced_reason = ""
        self._thresholds = dict(DEFAULT_HEALTH_THRESHOLDS)

    def _load_config(self):
        cfg = dict(DEFAULT_ALERT_CONFIG)
        quiet = dict(DEFAULT_QUIET_HOURS)
        if AVISOS_CONFIG_PATH.exists():
            try:
                raw = json.loads(AVISOS_CONFIG_PATH.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k in DEFAULT_ALERT_CONFIG:
                        if isinstance(raw.get(k), bool):
                            cfg[k] = raw[k]
                    if isinstance(raw.get("silencio_ativo"), bool):
                        quiet["silencio_ativo"] = raw["silencio_ativo"]
                    if isinstance(raw.get("silencio_inicio"), str) and ROUTINE_TIME_RE.match(raw["silencio_inicio"].strip()):
                        quiet["silencio_inicio"] = raw["silencio_inicio"].strip()
                    if isinstance(raw.get("silencio_fim"), str) and ROUTINE_TIME_RE.match(raw["silencio_fim"].strip()):
                        quiet["silencio_fim"] = raw["silencio_fim"].strip()
            except Exception:
                pass
        return cfg, quiet

    def _save_config_locked(self):
        try:
            payload = dict(self._config)
            payload.update(self._quiet)
            AVISOS_CONFIG_PATH.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _load_state(self):
        if not AVISOS_STATE_PATH.exists():
            return {"alerts": [], "next_id": 1, "last_read_id": 0}
        try:
            data = json.loads(AVISOS_STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("alerts"), list):
                return data
        except Exception:
            pass
        return {"alerts": [], "next_id": 1, "last_read_id": 0}

    def _save_state_locked(self):
        payload = {
            "next_id": self._next_id,
            "last_read_id": self._last_read_id,
            "alerts": self._alerts[-MAX_ALERTS_STORED:],
        }
        try:
            AVISOS_STATE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def get_config(self):
        with self._lock:
            return dict(self._config)

    def get_quiet_hours(self, now_dt=None):
        with self._lock:
            q = dict(self._quiet)
        return {
            "ativo": bool(q["silencio_ativo"]),
            "inicio": q["silencio_inicio"],
            "fim": q["silencio_fim"],
            "em_silencio_agora": self.is_quiet_hours_now(now_dt=now_dt),
        }

    def is_quiet_hours_now(self, now_dt=None):
        with self._lock:
            q = dict(self._quiet)
        if not q.get("silencio_ativo"):
            return False
        start = _hhmm_to_minutes(q.get("silencio_inicio"))
        end = _hhmm_to_minutes(q.get("silencio_fim"))
        if start is None or end is None or start == end:
            return False
        dt = now_dt or datetime.datetime.now()
        cur = dt.hour * 60 + dt.minute
        return (start <= cur < end) if start < end else (cur >= start or cur < end)

    def set_config(self, updates=None, silencio_ativo=None, silencio_inicio=None, silencio_fim=None):
        has_types = updates is not None
        has_quiet = any(v is not None for v in (silencio_ativo, silencio_inicio, silencio_fim))
        if not has_types and not has_quiet:
            return False, "informe 'tipos' ou configuracoes de horario de silencio", self.get_config()

        if has_types:
            if not isinstance(updates, dict) or not updates:
                return False, "informe um objeto 'tipos' com configuracoes booleanas", self.get_config()
            invalid = set(updates.keys()) - set(DEFAULT_ALERT_CONFIG.keys())
            if invalid:
                return False, f"tipos de aviso desconhecidos: {', '.join(sorted(invalid))}", self.get_config()
            for k, v in updates.items():
                if not isinstance(v, bool):
                    return False, f"valor invalido para {k}: deve ser booleano", self.get_config()

        with self._lock:
            new_q = dict(self._quiet)
            if silencio_ativo is not None:
                if not isinstance(silencio_ativo, bool):
                    return False, "silencio_ativo deve ser booleano", dict(self._config)
                new_q["silencio_ativo"] = silencio_ativo
            if silencio_inicio is not None:
                if not isinstance(silencio_inicio, str) or not ROUTINE_TIME_RE.match(silencio_inicio.strip()):
                    return False, "silencio_inicio deve estar no formato HH:MM (00:00 a 23:59)", dict(self._config)
                new_q["silencio_inicio"] = silencio_inicio.strip()
            if silencio_fim is not None:
                if not isinstance(silencio_fim, str) or not ROUTINE_TIME_RE.match(silencio_fim.strip()):
                    return False, "silencio_fim deve estar no formato HH:MM (00:00 a 23:59)", dict(self._config)
                new_q["silencio_fim"] = silencio_fim.strip()
            if new_q["silencio_ativo"] and new_q["silencio_inicio"] == new_q["silencio_fim"]:
                return False, "horario de inicio e fim do silencio devem ser diferentes", dict(self._config)

            if has_types:
                self._config.update(updates)
            self._quiet = new_q
            self._save_config_locked()
            cur = dict(self._config)
        return True, "preferencias de avisos atualizadas", cur

    def set_scene_silenced(self, active, reason=""):
        with self._lock:
            self._scene_silenced = bool(active)
            self._scene_silenced_reason = str(reason or "")[:40] if active else ""

    def get_thresholds(self):
        with self._lock:
            return dict(self._thresholds)

    def set_thresholds(self, payload):
        if not isinstance(payload, dict) or not payload:
            return False, "Informe os limites desejados.", self.get_thresholds()
        limits = {
            "cpu_percent": (50, 99),
            "gpu_percent": (50, 99),
            "cpu_temp_c": (70, 105),
            "gpu_temp_c": (65, 100),
            "bateria_baixa_percent": (5, 40),
            "download_travado_seg": (60, 900),
            "cooldown_padrao_seg": (60, 1800),
        }
        new_t = dict(self._thresholds)
        for k, v in payload.items():
            if k == "command":
                continue
            if k not in limits:
                return False, f"Limite desconhecido: {k}", self.get_thresholds()
            if not isinstance(v, int) or isinstance(v, bool):
                return False, f"Valor invalido para {k}.", self.get_thresholds()
            lo, hi = limits[k]
            if not (lo <= v <= hi):
                return False, f"{k} deve ficar entre {lo} e {hi}.", self.get_thresholds()
            new_t[k] = v
        with self._lock:
            self._thresholds = new_t
        return True, "Limites de alerta atualizados.", dict(new_t)

    def emit(self, alert_type, message, force=False, extra=None, now_dt=None):
        if alert_type not in DEFAULT_ALERT_CONFIG:
            return None
        with self._lock:
            if not force and not self._config.get(alert_type, False):
                return None
            mono_now = time.monotonic()
            cooldown = ALERT_COOLDOWN_SECONDS.get(alert_type, 0.0)
            last_mono = self._last_emit_mono.get(alert_type)
            if not force and cooldown > 0 and last_mono is not None and (mono_now - last_mono) < cooldown:
                return None
            self._last_emit_mono[alert_type] = mono_now

            dt = now_dt or datetime.datetime.now()
            silenced = False
            if self._quiet.get("silencio_ativo"):
                start = _hhmm_to_minutes(self._quiet.get("silencio_inicio"))
                end = _hhmm_to_minutes(self._quiet.get("silencio_fim"))
                if start is not None and end is not None and start != end:
                    cur_min = dt.hour * 60 + dt.minute
                    silenced = (start <= cur_min < end) if start < end else (cur_min >= start or cur_min < end)
            if self._scene_silenced and alert_type not in URGENT_ALERT_TYPES and not force:
                silenced = True

            item = {
                "id": self._next_id,
                "date": dt.strftime("%Y-%m-%d"),
                "time": dt.strftime("%H:%M:%S"),
                "type": alert_type,
                "message": str(message)[:240],
            }
            if silenced:
                item["silenced"] = True
            if isinstance(extra, dict):
                for key in ("wake_id", "motivo", "desbloqueado", "apps_abertos"):
                    if key in extra:
                        item[key] = extra[key]
            self._next_id += 1
            if silenced and item["id"] > self._last_read_id:
                self._last_read_id = item["id"]
            self._alerts.append(item)
            self._alerts = self._alerts[-MAX_ALERTS_STORED:]
            self._save_state_locked()

        # Tambem registra no historico da ponte (sem dados pessoais)
        if alert_type != "despertar_inesperado":
            try:
                win_system.record_history(f"aviso:{alert_type}", True, item["message"])
            except Exception:
                pass
        return item

    def update_alert(self, alert_id, message, extra=None, mark_unread=True):
        """Atualiza um aviso existente (ex.: desbloqueio logo apos despertar) sem duplicar entrada."""
        with self._lock:
            target = next((a for a in self._alerts if int(a.get("id", -1)) == int(alert_id)), None)
            if not target:
                return None
            target["message"] = str(message)[:240]
            if isinstance(extra, dict):
                for key in ("wake_id", "motivo", "desbloqueado", "apps_abertos"):
                    if key in extra:
                        target[key] = extra[key]
            if mark_unread and int(target.get("id", 0)) <= self._last_read_id:
                self._last_read_id = max(0, int(target.get("id", 0)) - 1)
            self._save_state_locked()
            return dict(target)

    def get_unread_count(self):
        with self._lock:
            return sum(
                1 for a in self._alerts
                if int(a.get("id", 0)) > self._last_read_id and not a.get("silenced")
            )

    def read_new_alerts(self, include_recent=False, since_id=None):
        """Retorna eventos novos. Com since_id (stateless), nao consome o cursor global do painel."""
        with self._lock:
            if since_id is not None:
                novos = [
                    dict(a) for a in self._alerts
                    if int(a.get("id", 0)) > since_id and not a.get("silenced")
                ]
                cursor_out = max([since_id] + [int(a["id"]) for a in self._alerts]) if self._alerts else since_id
            else:
                novos = [
                    dict(a) for a in self._alerts
                    if int(a.get("id", 0)) > self._last_read_id and not a.get("silenced")
                ]
                if novos:
                    self._last_read_id = max(int(a["id"]) for a in novos)
                    self._save_state_locked()
                cursor_out = self._last_read_id
            ultimo_id = max([int(a["id"]) for a in self._alerts], default=0)
            cfg_copy = dict(self._config)
            q_copy = dict(self._quiet)
            res = {
                "ok": True,
                "avisos": list(reversed(novos)),
                "novos_count": len(novos),
                "cursor": cursor_out,
                "ultimo_id": ultimo_id,
                "config": cfg_copy,
                "labels": dict(ALERT_LABELS),
            }
            if include_recent:
                res["recentes"] = list(reversed(self._alerts[-20:]))
        start = _hhmm_to_minutes(q_copy.get("silencio_inicio"))
        end = _hhmm_to_minutes(q_copy.get("silencio_fim"))
        now_dt = datetime.datetime.now()
        cur_min = now_dt.hour * 60 + now_dt.minute
        in_quiet = False
        if q_copy.get("silencio_ativo") and start is not None and end is not None and start != end:
            in_quiet = (start <= cur_min < end) if start < end else (cur_min >= start or cur_min < end)
        res["quiet_hours"] = {
            "ativo": bool(q_copy.get("silencio_ativo")),
            "inicio": q_copy.get("silencio_inicio", "23:00"),
            "fim": q_copy.get("silencio_fim", "07:00"),
            "em_silencio_agora": in_quiet,
        }
        return res

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="smart-alerts", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()

    def _poll_once(self):
        cfg = self.get_config()
        now = time.monotonic()

        # 1) Bateria baixa (fora da tomada) e bateria cheia (na tomada, se ativado)
        bat = win_system.get_battery_info()
        pct = bat.get("percent")
        plugged = bat.get("ac_online")
        if isinstance(pct, int) and plugged is not None:
            if not plugged and pct <= 20:
                if not self._low_bat_latched:
                    self._low_bat_latched = True
                    self.emit("bateria_baixa", f"Bateria baixa ({pct}%) fora da tomada")
            elif plugged or pct >= 28:
                self._low_bat_latched = False

            if plugged and pct >= 98:
                if not self._full_bat_latched:
                    self._full_bat_latched = True
                    if cfg.get("bateria_cheia"):
                        self.emit("bateria_cheia", f"Bateria cheia ({pct}%) na tomada")
            elif (not plugged) or pct <= 92:
                self._full_bat_latched = False

        # 2) Temperatura sustentada (>= 60s): GPU >= 85°C ou CPU/ACPI >= 90°C
        if cfg.get("temperatura_alta"):
            gpu = win_system.get_gpu_info()
            gtemp = gpu.get("temp_c") if gpu.get("available") else None
            if isinstance(gtemp, int):
                if gtemp >= 85:
                    if self._gpu_hot_since is None:
                        self._gpu_hot_since = now
                    elif (now - self._gpu_hot_since) >= 60.0 and not self._gpu_hot_latched:
                        self._gpu_hot_latched = True
                        self.emit("temperatura_alta", f"GPU quente por tempo sustentado ({gtemp}°C)")
                elif gtemp <= 76:
                    self._gpu_hot_since = None
                    self._gpu_hot_latched = False
                else:
                    self._gpu_hot_since = None

            ctemp = win_system.get_cpu_temp_c()
            if isinstance(ctemp, (int, float)):
                if ctemp >= 90:
                    if self._cpu_hot_since is None:
                        self._cpu_hot_since = now
                    elif (now - self._cpu_hot_since) >= 60.0 and not self._cpu_hot_latched:
                        self._cpu_hot_latched = True
                        self.emit("temperatura_alta", f"CPU quente por tempo sustentado ({int(round(ctemp))}°C)")
                elif ctemp <= 80:
                    self._cpu_hot_since = None
                    self._cpu_hot_latched = False
                else:
                    self._cpu_hot_since = None

        # 3) Download/instalacao da Steam concluido
        if cfg.get("steam_download"):
            steam_ok, manifests = scan_steam_manifests()
            if steam_ok:
                by_id = {m["appid"]: m for m in manifests}
                if not self._steam_initialized:
                    for m in manifests:
                        if m["downloading"]:
                            self._steam_downloading[m["appid"]] = m["name"]
                    self._steam_initialized = True
                else:
                    for appid, prev_name in list(self._steam_downloading.items()):
                        cur = by_id.get(appid)
                        if cur and cur["installed"] and not cur["downloading"]:
                            self._steam_downloading.pop(appid, None)
                            self.emit("steam_download", f"Download/instalacao da Steam terminou: {cur['name']}")
                        elif not cur:
                            self._steam_downloading.pop(appid, None)
                    for m in manifests:
                        if m["downloading"]:
                            self._steam_downloading[m["appid"]] = m["name"]

        # 4) Call ativa no Discord (microfone em uso via ConsentStore — sem OAuth nem conteudo pessoal)
        if cfg.get("chamada_discord"):
            in_discord_call = _check_mic_active_in_registry(("discord.exe",))
            if in_discord_call:
                self._discord_call_absent = 0
                if not self._discord_call_latched:
                    self._discord_call_latched = True
                    self.emit("chamada_discord", "Call ativa no Discord (microfone em uso).")
            elif self._discord_call_latched:
                self._discord_call_absent += 1
                if self._discord_call_absent >= 3:
                    self._discord_call_latched = False
                    self._discord_call_absent = 0

        # 5) Reuniao aberta/iniciada (Meet, Zoom, Teams — apenas plataforma, sem titulo nem codigo)
        if cfg.get("reuniao_comecando"):
            platform = _detect_meeting_platform()
            if platform:
                self._meeting_absent = 0
                if not self._meeting_latched:
                    self._meeting_latched = True
                    self.emit("reuniao_comecando", f"Reuniao iniciada ({platform}).")
            elif self._meeting_latched:
                self._meeting_absent += 1
                if self._meeting_absent >= 3:
                    self._meeting_latched = False
                    self._meeting_absent = 0

    def _loop(self):
        # Espera inicial leve para nao disputar boot
        if self._stop.wait(4.0):
            return
        while not self._stop.is_set():
            try:
                self._poll_once()
            except Exception:
                pass
            if self._stop.wait(15.0):
                break


# =============================================================================
# 4. ROTINAS POR HORARIO (DESLIGADAS POR PADRAO, SEM DESLIGAR DIRETO)
# =============================================================================

class RoutineManager:
    def __init__(self, execute_command_fn, alert_manager=None):
        self._lock = threading.Lock()
        self._execute_fn = execute_command_fn
        self._alerts = alert_manager
        self._stop = threading.Event()
        self._thread = None
        self._routines = self._load_routines()
        self._warned_keys = set()  # "id|YYYY-MM-DD HH:MM"
        self._ran_keys = set()     # "id|YYYY-MM-DD HH:MM"

    def _load_routines(self):
        if not ROTINAS_PATH.exists():
            return []
        try:
            data = json.loads(ROTINAS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [r for r in data if isinstance(r, dict) and r.get("id")]
        except Exception:
            pass
        return []

    def _save_locked(self):
        try:
            ROTINAS_PATH.write_text(json.dumps(self._routines, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    @staticmethod
    def compute_next_run(routine, now_dt=None):
        """Calcula a proxima data/hora de execucao para uma rotina ativa."""
        if not routine.get("ativa"):
            return None, "Pausada"
        now_dt = now_dt or datetime.datetime.now()
        dias = set(routine.get("dias") or [])
        m = ROUTINE_TIME_RE.match(str(routine.get("horario", "")))
        if not dias or not m:
            return None, "Configuracao invalida"
        hh, mm = int(m.group(1)), int(m.group(2))
        for offset in range(0, 8):
            cand_date = now_dt.date() + datetime.timedelta(days=offset)
            if cand_date.weekday() not in dias:
                continue
            cand_dt = datetime.datetime(cand_date.year, cand_date.month, cand_date.day, hh, mm, 0)
            if cand_dt > now_dt:
                if offset == 0:
                    label = f"Hoje {hh:02d}:{mm:02d}"
                elif offset == 1:
                    label = f"Amanha {hh:02d}:{mm:02d}"
                else:
                    label = f"{DAY_NAMES_PT[cand_date.weekday()]} {cand_date.strftime('%d/%m')} {hh:02d}:{mm:02d}"
                return cand_dt, label
        return None, "--"

    def _format_routine_public(self, r, now_dt=None):
        now_dt = now_dt or datetime.datetime.now()
        next_dt, next_label = self.compute_next_run(r, now_dt)
        iminente = False
        segundos_restantes = None
        if next_dt is not None:
            diff = (next_dt - now_dt).total_seconds()
            segundos_restantes = max(0, int(diff))
            iminente = 0 <= diff <= 65
        return {
            "id": r["id"],
            "nome": r["nome"],
            "dias": list(r["dias"]),
            "dias_texto": ", ".join(DAY_NAMES_PT[d] for d in r["dias"] if 0 <= d <= 6),
            "horario": r["horario"],
            "cena": r["cena"],
            "minutos_dormir": r.get("minutos_dormir", 30),
            "ativa": bool(r.get("ativa", False)),
            "proxima_execucao": next_label,
            "segundos_ate_execucao": segundos_restantes,
            "iminente": iminente,
            "ultima_execucao": r.get("ultima_execucao", ""),
        }

    def list_routines(self):
        now_dt = datetime.datetime.now()
        with self._lock:
            items = [self._format_routine_public(r, now_dt) for r in self._routines]
        imminent = next((x for x in items if x["iminente"]), None)
        return {
            "ok": True,
            "rotinas": items,
            "total": len(items),
            "ativas": sum(1 for x in items if x["ativa"]),
            "rotina_iminente": imminent,
        }

    def get_imminent_routine(self):
        data = self.list_routines()
        return data.get("rotina_iminente")

    def save_routine(self, payload):
        nome = " ".join(str(payload.get("nome", "")).split())[:60]
        cena = str(payload.get("cena", "")).strip().lower()
        horario = str(payload.get("horario", "")).strip()
        dias_raw = payload.get("dias")
        ativa = payload.get("ativa", False)  # Desligada por padrao!
        minutos_dormir = payload.get("minutos_dormir", 30)

        if cena not in ALLOWED_ROUTINE_SCENES:
            return 400, {"ok": False, "error": "cena invalida: use modo_cinema, modo_jogo, modo_estudo ou modo_dormir"}
        if not ROUTINE_TIME_RE.match(horario):
            return 400, {"ok": False, "error": "horario invalido: use formato HH:MM (00:00 a 23:59)"}
        if not isinstance(dias_raw, list) or not dias_raw:
            return 400, {"ok": False, "error": "escolha pelo menos um dia da semana (0=Seg a 6=Dom)"}
        dias = []
        for d in dias_raw:
            if not isinstance(d, int) or isinstance(d, bool) or not (0 <= d <= 6):
                return 400, {"ok": False, "error": "dias devem ser inteiros de 0 (Seg) a 6 (Dom)"}
            if d not in dias:
                dias.append(d)
        dias.sort()

        if not isinstance(ativa, bool):
            return 400, {"ok": False, "error": "campo ativa deve ser booleano"}
        if not isinstance(minutos_dormir, int) or isinstance(minutos_dormir, bool) or not (1 <= minutos_dormir <= 180):
            return 400, {"ok": False, "error": "minutos_dormir deve ser inteiro entre 1 e 180"}

        if not nome:
            scene_names = {
                "modo_cinema": "Cinema",
                "modo_jogo": "Jogo",
                "modo_estudo": "Estudo",
                "modo_dormir": "Dormir (suspender)",
            }
            nome = f"Rotina {scene_names.get(cena, cena)} {horario}"

        req_id = payload.get("id")
        with self._lock:
            if req_id:
                existing = next((r for r in self._routines if r["id"] == req_id), None)
                if not existing:
                    return 404, {"ok": False, "error": "rotina nao encontrada"}
                existing.update({
                    "nome": nome,
                    "dias": dias,
                    "horario": horario,
                    "cena": cena,
                    "minutos_dormir": minutos_dormir,
                    "ativa": ativa,
                })
                saved = existing
            else:
                if len(self._routines) >= MAX_ROUTINES:
                    return 400, {"ok": False, "error": f"limite maximo de {MAX_ROUTINES} rotinas atingido"}
                saved = {
                    "id": "rot_" + secrets.token_urlsafe(6),
                    "nome": nome,
                    "dias": dias,
                    "horario": horario,
                    "cena": cena,
                    "minutos_dormir": minutos_dormir,
                    "ativa": ativa,
                    "ultima_execucao": "",
                }
                self._routines.append(saved)
            self._save_locked()
            pub = self._format_routine_public(saved)

        estado_txt = "ativada" if pub["ativa"] else "criada pausada (desligada por padrao)"
        return 200, {
            "ok": True,
            "command": "rotina_salvar",
            "rotina": pub,
            "message": f"Rotina '{pub['nome']}' {estado_txt} ({pub['dias_texto']} as {pub['horario']})",
        }

    def toggle_routine(self, routine_id, ativa):
        if not isinstance(routine_id, str) or not routine_id.strip():
            return 400, {"ok": False, "error": "id da rotina obrigatorio"}
        if not isinstance(ativa, bool):
            return 400, {"ok": False, "error": "campo ativa obrigatorio (booleano)"}
        with self._lock:
            target = next((r for r in self._routines if r["id"] == routine_id.strip()), None)
            if not target:
                return 404, {"ok": False, "error": "rotina nao encontrada"}
            target["ativa"] = ativa
            self._save_locked()
            pub = self._format_routine_public(target)
        acao = "ativada" if ativa else "pausada"
        return 200, {
            "ok": True,
            "command": "rotina_alternar",
            "rotina": pub,
            "message": f"Rotina '{pub['nome']}' {acao} (proxima: {pub['proxima_execucao']})",
        }

    def delete_routine(self, routine_id):
        if not isinstance(routine_id, str) or not routine_id.strip():
            return 400, {"ok": False, "error": "id da rotina obrigatorio"}
        with self._lock:
            idx = next((i for i, r in enumerate(self._routines) if r["id"] == routine_id.strip()), None)
            if idx is None:
                return 404, {"ok": False, "error": "rotina nao encontrada"}
            removed = self._routines.pop(idx)
            self._save_locked()
        return 200, {
            "ok": True,
            "command": "rotina_excluir",
            "id": removed["id"],
            "message": f"Rotina '{removed['nome']}' excluida",
        }

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="routine-scheduler", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()

    def _tick(self):
        now_dt = datetime.datetime.now()
        today_wd = now_dt.weekday()
        cur_hhmm = now_dt.strftime("%H:%M")
        cur_slot = now_dt.strftime("%Y-%m-%d %H:%M")
        plus1_dt = now_dt + datetime.timedelta(minutes=1)
        plus1_wd = plus1_dt.weekday()
        plus1_hhmm = plus1_dt.strftime("%H:%M")
        plus1_slot = plus1_dt.strftime("%Y-%m-%d %H:%M")

        to_run = []
        with self._lock:
            for r in self._routines:
                if not r.get("ativa"):
                    continue
                dias = r.get("dias") or []
                hhmm = r.get("horario", "")
                rid = r["id"]

                # Aviso ~1 minuto antes
                warn_key = f"{rid}|{plus1_slot}"
                if plus1_wd in dias and hhmm == plus1_hhmm and warn_key not in self._warned_keys:
                    self._warned_keys.add(warn_key)
                    if self._alerts:
                        self._alerts.emit(
                            "modo_dormir_iminente" if r["cena"] == "modo_dormir" else "ponte_reiniciada",
                            f"Rotina '{r['nome']}' ({r['cena']}) executara as {hhmm}",
                            force=True,
                        )

                # Execucao exata no minuto agendado (1 vez por slot)
                run_key = f"{rid}|{cur_slot}"
                if today_wd in dias and hhmm == cur_hhmm and run_key not in self._ran_keys:
                    self._ran_keys.add(run_key)
                    r["ultima_execucao"] = cur_slot
                    self._save_locked()
                    to_run.append(dict(r))

            # Mantem sets enxutos
            if len(self._ran_keys) > 200:
                self._ran_keys = set(list(self._ran_keys)[-100:])
            if len(self._warned_keys) > 200:
                self._warned_keys = set(list(self._warned_keys)[-100:])

        for r in to_run:
            cena = r["cena"]
            # Seguranca: rotina NUNCA desliga o notebook direto; modo_dormir via rotina usa apenas 'suspender'.
            if cena == "modo_dormir":
                payload = {
                    "command": "modo_dormir",
                    "minutos": int(r.get("minutos_dormir", 30)),
                    "acao_final": "suspender",
                }
            else:
                payload = {"command": cena}
            try:
                status, res = self._execute_fn(cena, payload)
                ok = status == 200 and res.get("ok", False)
                win_system.record_history(f"rotina:{r['nome']}", ok, res.get("message") or res.get("error") or "")
            except Exception as exc:
                win_system.record_history(f"rotina:{r['nome']}", False, str(exc))

    def _loop(self):
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception:
                pass
            if self._stop.wait(10.0):
                break


# =============================================================================
# 4. STEAM DOWNLOADS AO VIVO + ACOES SEGURAS (ZERO SENHA)
# =============================================================================

_STEAM_SPEED_STATE: dict[str, tuple[float, int]] = {}


def get_steam_downloads_status(steam_running: bool = True, acf_items: list[dict] | None = None) -> dict:
    """Le progresso real de downloads/atualizacoes via manifests .acf sem inventar numeros."""
    if not steam_running:
        return {
            "ok": True,
            "steam_aberto": False,
            "downloads": [],
            "mensagem": "A Steam está fechada agora. Abra a Steam para acompanhar ou iniciar downloads.",
        }
    raw_items = acf_items if acf_items is not None else scan_installed_steam_games().get("jogos", [])
    now = time.monotonic()
    downloads = []
    for g in raw_items:
        appid = str(g.get("appid") or g.get("id") or "")
        flags = int(g.get("state_flags") or 0)
        b_dl = int(g.get("bytes_downloaded") or 0)
        b_tot = int(g.get("bytes_to_download") or 0)
        downloading = bool(flags & (1024 | 2048 | 4096 | 65536)) or (b_tot > 0 and b_dl < b_tot)
        update_req = bool(flags & 2)
        if not downloading and not update_req:
            continue
        pct = int(min(100, round(b_dl * 100.0 / b_tot))) if b_tot > 0 else 0
        speed_bps = 0.0
        prev = _STEAM_SPEED_STATE.get(appid)
        if prev and now > prev[0] and b_dl >= prev[1]:
            speed_bps = (b_dl - prev[1]) / (now - prev[0])
        _STEAM_SPEED_STATE[appid] = (now, b_dl)
        eta_sec = int((b_tot - b_dl) / speed_bps) if (speed_bps > 1024 and b_tot > b_dl) else None
        status_pt = "Baixando" if (flags & 1024) else ("Preparando" if (flags & 4096) else ("Validando" if (flags & 65536) else ("Pausado" if (flags & 256) else "Atualização pendente")))
        downloads.append({
            "appid": appid,
            "nome": g.get("nome") or g.get("name") or f"App {appid}",
            "percent": pct,
            "bytes_downloaded": b_dl,
            "bytes_to_download": b_tot,
            "speed_bps": round(speed_bps, 0),
            "eta_sec": eta_sec,
            "status_pt": status_pt,
            "pausado": bool(flags & 256),
        })
    return {
        "ok": True,
        "steam_aberto": True,
        "downloads": downloads,
        "mensagem": f"{len(downloads)} download(s)/atualização(ões) ativa(s)." if downloads else "Nenhum download ativo na Steam agora.",
    }


def steam_open_uri_action(action: str, appid: str, steam_exe_path: str | None = None) -> tuple[int, dict]:
    """Dispara steam://install|validate|rungameid/<appid> validando somente digitos."""
    act = str(action or "").strip().lower()
    uri_map = {"install": "install", "validate": "validate", "run": "rungameid"}
    if act not in uri_map:
        return 400, {"ok": False, "error": "Acao da Steam invalida."}
    aid = str(appid or "").strip()
    if aid.startswith("steam_"):
        aid = aid[6:]
    if not re.fullmatch(r"\d{1,10}", aid):
        return 400, {"ok": False, "error": "Identificador de jogo da Steam invalido."}
    exe = steam_exe_path or os.path.expandvars(r"%PROGRAMFILES(X86)%\Steam\steam.exe")
    if os.name == "nt" and not Path(exe).is_file():
        return 404, {"ok": False, "error": "Steam nao encontrada neste notebook."}
    uri = f"steam://{uri_map[act]}/{aid}"
    if os.name == "nt":
        subprocess.Popen([str(exe), uri], shell=False, stdin=subprocess.DEVNULL)
    return 200, {"ok": True, "appid": aid, "acao": act, "message": f"Comando enviado para a Steam ({act})."}
