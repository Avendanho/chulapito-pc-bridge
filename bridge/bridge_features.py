"""Modulos de extensao da ponte ChulapitoPCBridge: Jogos da Steam, Discord seguro, Avisos Inteligentes e Rotinas por horario."""

import datetime
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time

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
    "steam_download": True,
    "temperatura_alta": True,
    "ponte_reiniciada": True,
    "despertar_inesperado": True,
    "modo_dormir_iminente": True,
    "presenca_bloqueio_iminente": True,
}
ALERT_LABELS = {
    "bateria_baixa": "Bateria baixa fora da tomada (<= 20%)",
    "bateria_cheia": "Bateria cheia na tomada (>= 98%)",
    "steam_download": "Download/instalacao da Steam concluido",
    "temperatura_alta": "GPU (>= 85°C) ou CPU (>= 90°C) quente por tempo sustentado",
    "ponte_reiniciada": "Ponte reiniciou e voltou ao ar",
    "despertar_inesperado": "Notebook acordou de suspensão sem comando meu",
    "modo_dormir_iminente": "Modo dormir prestes a executar",
    "presenca_bloqueio_iminente": "Presenca prestes a bloquear o notebook",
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


def get_discord_status(proc_snapshot=None):
    running = False
    if isinstance(proc_snapshot, dict):
        running = bool(proc_snapshot.get("discord.exe"))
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

class AlertManager:
    def __init__(self, get_state_fn=None):
        self._lock = threading.Lock()
        self._get_state_fn = get_state_fn
        self._stop = threading.Event()
        self._thread = None
        self._config = self._load_config()
        state = self._load_state()
        self._alerts = state.get("alerts", [])
        self._next_id = int(state.get("next_id", 1))
        self._last_read_id = int(state.get("last_read_id", 0))

        # Estados internos anti-spam (latched)
        self._low_bat_latched = False
        self._full_bat_latched = False
        self._gpu_hot_since = None
        self._gpu_hot_latched = False
        self._cpu_hot_since = None
        self._cpu_hot_latched = False
        self._steam_downloading = {}  # appid -> name
        self._steam_initialized = False

    def _load_config(self):
        cfg = dict(DEFAULT_ALERT_CONFIG)
        if AVISOS_CONFIG_PATH.exists():
            try:
                raw = json.loads(AVISOS_CONFIG_PATH.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k in DEFAULT_ALERT_CONFIG:
                        if isinstance(raw.get(k), bool):
                            cfg[k] = raw[k]
            except Exception:
                pass
        return cfg

    def _save_config_locked(self):
        try:
            AVISOS_CONFIG_PATH.write_text(
                json.dumps(self._config, ensure_ascii=False, indent=2),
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

    def set_config(self, updates):
        if not isinstance(updates, dict) or not updates:
            return False, "informe um objeto 'tipos' com configuracoes booleanas", self.get_config()
        invalid = set(updates.keys()) - set(DEFAULT_ALERT_CONFIG.keys())
        if invalid:
            return False, f"tipos de aviso desconhecidos: {', '.join(sorted(invalid))}", self.get_config()
        for k, v in updates.items():
            if not isinstance(v, bool):
                return False, f"valor invalido para {k}: deve ser booleano", self.get_config()
        with self._lock:
            self._config.update(updates)
            self._save_config_locked()
            cur = dict(self._config)
        return True, "preferencias de avisos atualizadas", cur

    def emit(self, alert_type, message, force=False, extra=None):
        if alert_type not in DEFAULT_ALERT_CONFIG:
            return None
        with self._lock:
            if not force and not self._config.get(alert_type, False):
                return None
            now_dt = datetime.datetime.now()
            item = {
                "id": self._next_id,
                "date": now_dt.strftime("%Y-%m-%d"),
                "time": now_dt.strftime("%H:%M:%S"),
                "type": alert_type,
                "message": str(message)[:240],
            }
            if isinstance(extra, dict):
                for key in ("wake_id", "motivo", "desbloqueado", "apps_abertos"):
                    if key in extra:
                        item[key] = extra[key]
            self._next_id += 1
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
            return sum(1 for a in self._alerts if int(a.get("id", 0)) > self._last_read_id)

    def read_new_alerts(self, include_recent=False):
        """Retorna somente eventos novos desde a ultima leitura (e opcionalmente ultimos recentes para o painel)."""
        with self._lock:
            novos = [dict(a) for a in self._alerts if int(a.get("id", 0)) > self._last_read_id]
            if novos:
                self._last_read_id = max(int(a["id"]) for a in novos)
                self._save_state_locked()
            res = {
                "ok": True,
                "avisos": list(reversed(novos)),
                "novos_count": len(novos),
                "cursor": self._last_read_id,
                "config": dict(self._config),
                "labels": dict(ALERT_LABELS),
            }
            if include_recent:
                res["recentes"] = list(reversed(self._alerts[-20:]))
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
