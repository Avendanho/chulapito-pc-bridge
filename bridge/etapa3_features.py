"""Modulos multiplataforma da Etapa 3 (stdlib pura, zero Win32/winreg no topo):
- TelaVivaStore (configuracao segura, feed Canvas .ics anti-SSRF/mascarado e tarefas/entregas manuais)
- GameProfileStore (perfis por jogo da Steam validados contra closable_apps e brilho seguro >= 5%)
- FocusSessionManager (sessao de foco cronometrada com pausa, resumo e restauracao de volume/brilho)
"""

import datetime
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import threading
import time
import urllib.parse

import download_manager

TV_ITEM_ID_RE = re.compile(r"^tv_[0-9a-f]{12}$")
STEAM_GAME_ID_RE = re.compile(r"^steam_(\d{1,10})$")
MAX_ICS_BYTES = 2 * 1024 * 1024
MAX_ICS_REDIRECTS = 5
ICS_SOCKET_TIMEOUT = 10
ICS_CACHE_TTL_SEC = 15 * 60
ICS_MANUAL_COOLDOWN_SEC = 30
MAX_TV_ITEMS = 20
MAX_GAME_PROFILES = 100
ALLOWED_SCENES = frozenset({"modo_jogo", "normal", "modo_jogo_celular"})
ALLOWED_IDLE_MIN = 1
ALLOWED_IDLE_MAX = 60
MIN_SAFE_BRIGHTNESS = 5
MIN_FOCUS_MIN = 5
MAX_FOCUS_MIN = 180
MAX_FOCUS_SPOTIFY_VOL = 60
CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def _strip_ctrl(val, max_len):
    if not isinstance(val, str):
        return ""
    clean = CONTROL_CHARS_RE.sub(" ", val).strip()
    clean = re.sub(r"\s+", " ", clean)
    return clean[:max_len]


def _atomic_write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path, default):
    p = Path(path)
    if not p.exists():
        return default
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else default
    except Exception:
        return default


def _parse_ics_datetime(raw_val):
    val = str(raw_val or "").strip()
    if not val:
        return None
    is_utc = val.endswith("Z")
    core = val[:-1] if is_utc else val
    dt = None
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M", "%Y%m%d"):
        try:
            dt = datetime.datetime.strptime(core, fmt)
            break
        except ValueError:
            continue
    if dt is None:
        return None
    if is_utc:
        dt = dt.replace(tzinfo=datetime.timezone.utc).astimezone().replace(tzinfo=None)
    return dt


def parse_ics_events(raw_text, now_dt=None, max_events=MAX_TV_ITEMS):
    """Parser RFC 5545 estritamente textual (apenas VEVENT: SUMMARY, DTSTART, DTEND, DUE).
    Ignora DESCRIPTION, ATTACH e HTML; remove caracteres de controle e trunca titulos.
    """
    if not isinstance(raw_text, str) or not raw_text:
        return []
    now = now_dt or datetime.datetime.now()
    # Unfold folded lines (RFC 5545 section 3.1)
    raw_lines = raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = []
    for ln in raw_lines:
        if ln.startswith((" ", "\t")) and lines:
            lines[-1] += ln[1:]
        else:
            lines.append(ln)

    events = []
    in_event = False
    cur = {}
    for ln in lines:
        up = ln.upper()
        if up == "BEGIN:VEVENT":
            in_event = True
            cur = {}
            continue
        if up == "END:VEVENT":
            if in_event:
                summary = _strip_ctrl(cur.get("SUMMARY", ""), 120)
                dt = cur.get("DUE") or cur.get("DTSTART") or cur.get("DTEND")
                if summary and dt is not None:
                    # Permite eventos de hoje ou futuros (margem de 6h para aulas/entregas do dia)
                    if dt >= (now - datetime.timedelta(hours=6)):
                        has_time = not (dt.hour == 0 and dt.minute == 0 and cur.get("_DATE_ONLY"))
                        events.append({
                            "titulo": summary,
                            "prazo": dt.strftime("%d/%m %H:%M" if has_time else "%d/%m"),
                            "prazo_iso": dt.strftime("%Y-%m-%d %H:%M" if has_time else "%Y-%m-%d"),
                            "origem": "canvas",
                            "_sort": dt,
                        })
            in_event = False
            cur = {}
            continue
        if not in_event or ":" not in ln:
            continue
        left, value = ln.split(":", 1)
        key = left.split(";", 1)[0].strip().upper()
        if key == "SUMMARY":
            # Unescape basic RFC 5545 escapes
            val = value.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").replace("\\N", " ").replace("\\\\", "\\")
            cur["SUMMARY"] = val
        elif key in ("DTSTART", "DTEND", "DUE"):
            parsed_dt = _parse_ics_datetime(value)
            if parsed_dt is not None:
                cur[key] = parsed_dt
                if "VALUE=DATE" in left.upper() and "T" not in value:
                    cur["_DATE_ONLY"] = True

    events.sort(key=lambda e: e["_sort"])
    out = []
    for e in events[:max_events]:
        e.pop("_sort", None)
        out.append(e)
    return out


def fetch_ics_text_safe(raw_url, max_bytes=MAX_ICS_BYTES, timeout=ICS_SOCKET_TIMEOUT):
    """Baixa feed .ics usando apenas HTTPS porta 443, IP publico fixado (anti-SSRF),
    revalidacao a cada redirect (ate 5 saltos) e limite de leitura de 2 MB em streaming.
    Nunca inclui a URL bruta em mensagens de erro (para nao vazar token do calendario).
    """
    current_url = raw_url
    for hop in range(MAX_ICS_REDIRECTS + 1):
        norm_url, err = download_manager.validate_download_url(current_url)
        if norm_url is None:
            return None, err or "endereco de calendario invalido"
        parsed = urllib.parse.urlsplit(norm_url)
        host = parsed.hostname
        ips, ip_err = download_manager.resolve_and_validate_public_ips(host)
        if ip_err or not ips:
            return None, "endereco do calendario bloqueado por seguranca (rede privada ou invalida)"
        pinned_ip = ips[0]
        target = parsed.path or "/"
        if parsed.query:
            target += "?" + parsed.query

        conn = None
        try:
            ctx = ssl.create_default_context()
            conn = download_manager._PinnedHTTPSConnection(
                host,
                port=443,
                pinned_ip=pinned_ip,
                timeout=timeout,
                context=ctx,
            )
            conn.request(
                "GET",
                target,
                headers={
                    "User-Agent": "ChulapitoPCBridge-CalendarSync/1.0",
                    "Accept": "text/calendar, text/plain;q=0.8",
                    "Accept-Encoding": "identity",
                },
            )
            resp = conn.getresponse()
            status = resp.status
            if status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location")
                if not loc or hop >= MAX_ICS_REDIRECTS:
                    return None, "calendario excedeu o limite de redirecionamentos"
                current_url = urllib.parse.urljoin(current_url, loc.strip())
                continue
            if status < 200 or status >= 300:
                return None, f"servidor de calendario respondeu codigo {status}"

            chunks = []
            total = 0
            while True:
                chunk = resp.read(32768)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    return None, "arquivo de calendario excedeu o limite de 2 MB"
                chunks.append(chunk)
            raw = b"".join(chunks).decode("utf-8", errors="replace")
            if "BEGIN:VCALENDAR" not in raw.upper():
                return None, "endereco nao retornou um calendario .ics valido"
            return raw, None
        except Exception:
            return None, "nao foi possivel acessar o calendario agora"
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
    return None, "nao foi possivel baixar o calendario"


class TelaVivaStore:
    """Persistencia local segura da Tela viva (gitignored tela_viva_config.json).
    A URL do feed .ics do Canvas e tratada como segredo: nunca devolvida pela API nem gravada no historico.
    """

    def __init__(self, config_path, fetcher=fetch_ics_text_safe):
        self.config_path = Path(config_path)
        self._fetcher = fetcher
        self._lock = threading.RLock()
        self._state = {
            "ativo_ocioso": False,
            "minutos_ocioso": 5,
            "canvas_ics_url": "",
            "tarefas": [],
            "entregas": [],
        }
        self._canvas_events = []
        self._last_sync_ts = 0.0
        self._last_sync_at = ""
        self._sync_error = ""
        self._load()

    def _load(self):
        raw = _read_json(self.config_path, {})
        with self._lock:
            self._state["ativo_ocioso"] = bool(raw.get("ativo_ocioso", False))
            mins = raw.get("minutos_ocioso", 5)
            if isinstance(mins, int) and not isinstance(mins, bool) and ALLOWED_IDLE_MIN <= mins <= ALLOWED_IDLE_MAX:
                self._state["minutos_ocioso"] = mins
            ics = raw.get("canvas_ics_url", "")
            if isinstance(ics, str):
                self._state["canvas_ics_url"] = ics.strip()
            t_list = raw.get("tarefas", [])
            if isinstance(t_list, list):
                self._state["tarefas"] = [x for x in t_list if isinstance(x, dict) and TV_ITEM_ID_RE.match(str(x.get("id", "")))][:MAX_TV_ITEMS]
            e_list = raw.get("entregas", [])
            if isinstance(e_list, list):
                self._state["entregas"] = [x for x in e_list if isinstance(x, dict) and TV_ITEM_ID_RE.match(str(x.get("id", "")))][:MAX_TV_ITEMS]

    def _save_locked(self):
        _atomic_write_json(self.config_path, self._state)

    def _canvas_host_locked(self):
        url = self._state.get("canvas_ics_url") or ""
        if not url:
            return ""
        try:
            return (urllib.parse.urlsplit(url).hostname or "").lower()
        except Exception:
            return ""

    def sync_canvas_if_due(self, force=False):
        with self._lock:
            url = self._state.get("canvas_ics_url", "")
            if not url:
                self._canvas_events = []
                self._sync_error = ""
                return False, "nenhum calendario configurado"
            now_mono = time.monotonic()
            ttl = ICS_MANUAL_COOLDOWN_SEC if force else ICS_CACHE_TTL_SEC
            if self._last_sync_ts > 0 and (now_mono - self._last_sync_ts) < ttl:
                return True, "cache recente"
            self._last_sync_ts = now_mono

        raw_ics, err = self._fetcher(url)
        with self._lock:
            if err:
                self._sync_error = str(err)[:140]
                return False, self._sync_error
            self._canvas_events = parse_ics_events(raw_ics)
            self._sync_error = ""
            self._last_sync_at = datetime.datetime.now().strftime("%d/%m %H:%M")
            return True, f"{len(self._canvas_events)} evento(s) sincronizado(s)"

    def update_config(self, ativo_ocioso=None, minutos_ocioso=None, canvas_ics_url=None, remover_canvas_ics=False):
        with self._lock:
            if ativo_ocioso is not None:
                if not isinstance(ativo_ocioso, bool):
                    return False, "ativo_ocioso deve ser booleano"
                self._state["ativo_ocioso"] = ativo_ocioso
            if minutos_ocioso is not None:
                if not isinstance(minutos_ocioso, int) or isinstance(minutos_ocioso, bool):
                    return False, "minutos_ocioso deve ser numero inteiro"
                if not (ALLOWED_IDLE_MIN <= minutos_ocioso <= ALLOWED_IDLE_MAX):
                    return False, f"minutos_ocioso deve ficar entre {ALLOWED_IDLE_MIN} e {ALLOWED_IDLE_MAX}"
                self._state["minutos_ocioso"] = minutos_ocioso
            if remover_canvas_ics:
                if not isinstance(remover_canvas_ics, bool):
                    return False, "remover_canvas_ics deve ser booleano"
                self._state["canvas_ics_url"] = ""
                self._canvas_events = []
                self._last_sync_ts = 0.0
                self._last_sync_at = ""
                self._sync_error = ""
            url_changed = False
            if canvas_ics_url is not None:
                if not isinstance(canvas_ics_url, str):
                    return False, "canvas_ics_url deve ser texto"
                cleaned = canvas_ics_url.strip()
                if cleaned == "":
                    self._state["canvas_ics_url"] = ""
                    self._canvas_events = []
                    self._last_sync_ts = 0.0
                    self._last_sync_at = ""
                    self._sync_error = ""
                else:
                    norm_url, err = download_manager.validate_download_url(cleaned)
                    if norm_url is None:
                        return False, err or "endereco de calendario invalido"
                    parsed = urllib.parse.urlsplit(norm_url)
                    ips, ip_err = download_manager.resolve_and_validate_public_ips(parsed.hostname)
                    if ip_err or not ips:
                        return False, "endereco de calendario bloqueado por seguranca (rede privada ou invalida)"
                    self._state["canvas_ics_url"] = norm_url
                    self._last_sync_ts = 0.0
                    self._sync_error = ""
                    url_changed = True
            self._save_locked()

        if url_changed:
            ok_s, msg_s = self.sync_canvas_if_due(force=True)
            if not ok_s:
                return True, f"link salvo, mas nao consegui sincronizar agora: {msg_s}"
            return True, f"configuracao salva e calendario sincronizado ({msg_s})"
        return True, "configuracao da tela viva salva"

    def save_item(self, tipo, titulo, prazo="", detalhe=""):
        if tipo not in ("tarefa", "entrega"):
            return 400, {"ok": False, "error": "tipo deve ser 'tarefa' ou 'entrega'"}
        clean_title = _strip_ctrl(titulo, 120)
        if not clean_title:
            return 400, {"ok": False, "error": "informe um titulo valido (1 a 120 caracteres)"}
        clean_prazo = _strip_ctrl(prazo or "", 32)
        clean_detalhe = _strip_ctrl(detalhe or "", 80)
        key = "tarefas" if tipo == "tarefa" else "entregas"
        with self._lock:
            items = self._state[key]
            if len(items) >= MAX_TV_ITEMS:
                return 400, {"ok": False, "error": f"limite de {MAX_TV_ITEMS} itens atingido"}
            item = {
                "id": "tv_" + secrets.token_hex(6),
                "tipo": tipo,
                "titulo": clean_title,
                "prazo": clean_prazo,
                "detalhe": clean_detalhe,
                "origem": "manual",
            }
            items.append(item)
            self._save_locked()
        return 200, {"ok": True, "item": item, "message": "item adicionado"}

    def delete_item(self, tipo, item_id):
        if tipo not in ("tarefa", "entrega"):
            return 400, {"ok": False, "error": "tipo deve ser 'tarefa' ou 'entrega'"}
        if not isinstance(item_id, str) or not TV_ITEM_ID_RE.match(item_id):
            return 400, {"ok": False, "error": "identificador de item invalido"}
        key = "tarefas" if tipo == "tarefa" else "entregas"
        with self._lock:
            before = len(self._state[key])
            self._state[key] = [x for x in self._state[key] if x.get("id") != item_id]
            if len(self._state[key]) == before:
                return 404, {"ok": False, "error": "item nao encontrado"}
            self._save_locked()
        return 200, {"ok": True, "deleted": item_id, "message": "item removido"}

    def get_all_tasks_public(self):
        with self._lock:
            combined = list(self._canvas_events) + [dict(x) for x in self._state["tarefas"]]
        return combined[:MAX_TV_ITEMS]

    def get_next_canvas_task(self):
        with self._lock:
            if self._canvas_events:
                return dict(self._canvas_events[0])
            if self._state["tarefas"]:
                return dict(self._state["tarefas"][0])
        return None

    def get_public_payload(self, runtime_status=None):
        with self._lock:
            has_ics = bool(self._state.get("canvas_ics_url"))
            host = self._canvas_host_locked()
            payload = {
                "ok": True,
                "ativo_ocioso": bool(self._state["ativo_ocioso"]),
                "minutos_ocioso": int(self._state["minutos_ocioso"]),
                "has_canvas_ics": has_ics,
                "canvas_host": host,
                "last_sync_at": self._last_sync_at,
                "sync_error": self._sync_error,
                "tarefas_canvas": [dict(x) for x in self._canvas_events[:MAX_TV_ITEMS]],
                "tarefas": [dict(x) for x in self._state["tarefas"]],
                "entregas": [dict(x) for x in self._state["entregas"]],
            }
        if isinstance(runtime_status, dict):
            payload.update(runtime_status)
        return payload

    def get_compact_state(self, runtime_status=None):
        rt = runtime_status or {}
        with self._lock:
            return {
                "visivel": bool(rt.get("visivel", False)),
                "ativo_ocioso": bool(self._state["ativo_ocioso"]),
                "minutos_ocioso": int(self._state["minutos_ocioso"]),
                "has_canvas_ics": bool(self._state.get("canvas_ics_url")),
                "tarefas_count": len(self._canvas_events) + len(self._state["tarefas"]),
                "entregas_count": len(self._state["entregas"]),
            }


class GameProfileStore:
    """Perfis personalizados por jogo instalado da Steam (gitignored jogos_perfis.json)."""

    def __init__(self, path, closable_apps_provider, protected_processes_provider, validate_installed_fn):
        self.path = Path(path)
        self._closable_apps_provider = closable_apps_provider
        self._protected_processes_provider = protected_processes_provider
        self._validate_installed_fn = validate_installed_fn
        self._lock = threading.RLock()
        self._profiles = {}
        self._load()

    def _load(self):
        raw = _read_json(self.path, {})
        with self._lock:
            clean = {}
            for gid, prof in raw.items():
                if isinstance(gid, str) and STEAM_GAME_ID_RE.match(gid) and isinstance(prof, dict):
                    clean[gid] = prof
            self._profiles = clean

    def _save_locked(self):
        _atomic_write_json(self.path, self._profiles)

    def _allowed_closable_map(self):
        protected = {str(p).lower() for p in self._protected_processes_provider()}
        allowed = {}
        for item in self._closable_apps_provider():
            proc = str(item.get("process", "")).strip()
            if proc and proc.lower() not in protected:
                allowed[proc.lower()] = proc
        return allowed

    def get_profile(self, game_id):
        with self._lock:
            prof = self._profiles.get(str(game_id or ""))
            return dict(prof) if isinstance(prof, dict) else None

    def list_profiles(self):
        with self._lock:
            return {gid: dict(p) for gid, p in self._profiles.items()}

    def save_profile(self, game_id, volume=None, discord=True, brilho=None, cena="modo_jogo", fechar_apps=None):
        if not isinstance(game_id, str) or not STEAM_GAME_ID_RE.match(game_id):
            return 400, {"ok": False, "error": "identificador de jogo invalido"}
        game = self._validate_installed_fn(game_id)
        if not game:
            return 404, {"ok": False, "error": "jogo nao encontrado na Steam instalada"}

        if volume is not None:
            if not isinstance(volume, int) or isinstance(volume, bool) or not (0 <= volume <= 100):
                return 400, {"ok": False, "error": "volume deve ser inteiro de 0 a 100 ou nulo"}
        if brilho is not None:
            if not isinstance(brilho, int) or isinstance(brilho, bool) or not (MIN_SAFE_BRIGHTNESS <= brilho <= 100):
                return 400, {"ok": False, "error": f"brilho deve ser inteiro de {MIN_SAFE_BRIGHTNESS} a 100 (a tela interna nunca e desligada)"}
        if not isinstance(discord, bool):
            return 400, {"ok": False, "error": "discord deve ser booleano"}
        if not isinstance(cena, str) or cena not in ALLOWED_SCENES:
            return 400, {"ok": False, "error": "cena invalida (use modo_jogo, normal ou modo_jogo_celular)"}

        allowed_map = self._allowed_closable_map()
        protected = {str(p).lower() for p in self._protected_processes_provider()}
        clean_close = []
        if fechar_apps is not None:
            if not isinstance(fechar_apps, list):
                return 400, {"ok": False, "error": "fechar_apps deve ser uma lista"}
            seen = set()
            for entry in fechar_apps:
                if not isinstance(entry, str) or not entry.strip():
                    return 400, {"ok": False, "error": "item invalido em fechar_apps"}
                low = entry.strip().lower()
                if low in protected:
                    return 400, {"ok": False, "error": f"processo protegido nao pode ser fechado: {entry.strip()}"}
                if low not in allowed_map:
                    return 400, {"ok": False, "error": f"aplicativo fora da lista permitida: {entry.strip()}"}
                if low not in seen:
                    seen.add(low)
                    clean_close.append(allowed_map[low])

        profile = {
            "volume": volume,
            "discord": discord,
            "brilho": brilho,
            "cena": cena,
            "fechar_apps": clean_close,
        }
        with self._lock:
            if game_id not in self._profiles and len(self._profiles) >= MAX_GAME_PROFILES:
                return 400, {"ok": False, "error": f"limite de {MAX_GAME_PROFILES} perfis atingido"}
            self._profiles[game_id] = profile
            self._save_locked()
        return 200, {"ok": True, "game_id": game_id, "perfil": profile, "message": "perfil salvo"}

    def delete_profile(self, game_id):
        if not isinstance(game_id, str) or not STEAM_GAME_ID_RE.match(game_id):
            return 400, {"ok": False, "error": "identificador de jogo invalido"}
        with self._lock:
            if game_id not in self._profiles:
                return 404, {"ok": False, "error": "jogo ja usa o perfil padrao"}
            del self._profiles[game_id]
            self._save_locked()
        return 200, {"ok": True, "game_id": game_id, "message": "perfil restaurado para o padrao"}


class FocusSessionManager:
    """Maquina de estados do Modo Foco de estudo (inativo -> ativo <-> pausado -> concluido/interrompido)."""

    def __init__(
        self,
        state_path,
        closable_apps_provider,
        protected_processes_provider,
        get_audio_fn=None,
        set_volume_fn=None,
        get_brightness_fn=None,
        set_brightness_fn=None,
        on_start_env_fn=None,
        on_restore_scene_fn=None,
        next_task_fn=None,
        alert_manager=None,
    ):
        self.state_path = Path(state_path)
        self._closable_apps_provider = closable_apps_provider
        self._protected_processes_provider = protected_processes_provider
        self._get_audio_fn = get_audio_fn
        self._set_volume_fn = set_volume_fn
        self._get_brightness_fn = get_brightness_fn
        self._set_brightness_fn = set_brightness_fn
        self._on_start_env_fn = on_start_env_fn
        self._on_restore_scene_fn = on_restore_scene_fn
        self._next_task_fn = next_task_fn
        self._alert_manager = alert_manager

        self._lock = threading.RLock()
        self._status = "inativo"
        self._target_sec = 0
        self._minutos_meta = 45
        self._focused_base_sec = 0.0
        self._segment_start_mono = 0.0
        self._paused_base_sec = 0.0
        self._pause_start_mono = 0.0
        self._pause_count = 0
        self._prev_volume = None
        self._prev_brightness = None
        self._prev_scene = "normal"
        self._last_summary = None
        self._timer_stop = threading.Event()
        self._timer_thread = None

        self._load_clean()

    def _load_clean(self):
        # Descarta sessao expirada ao reiniciar (nunca re-fecha apps automaticamente).
        raw = _read_json(self.state_path, {})
        summary = raw.get("ultimo_resumo")
        with self._lock:
            if isinstance(summary, dict):
                self._last_summary = summary
            self._status = "inativo"

    def _save_locked(self):
        _atomic_write_json(self.state_path, {"ultimo_resumo": self._last_summary})

    def _allowed_closable_map(self):
        protected = {str(p).lower() for p in self._protected_processes_provider()}
        allowed = {}
        for item in self._closable_apps_provider():
            proc = str(item.get("process", "")).strip()
            if proc and proc.lower() not in protected:
                allowed[proc.lower()] = proc
        return allowed

    def _validate_distractions(self, fechar_distracoes):
        if fechar_distracoes is None:
            return [], None
        if not isinstance(fechar_distracoes, list):
            return None, "fechar_distracoes deve ser uma lista"
        allowed_map = self._allowed_closable_map()
        protected = {str(p).lower() for p in self._protected_processes_provider()}
        out = []
        seen = set()
        for entry in fechar_distracoes:
            if not isinstance(entry, str) or not entry.strip():
                return None, "item invalido em fechar_distracoes"
            low = entry.strip().lower()
            if low in protected:
                return None, f"processo protegido nao pode ser fechado: {entry.strip()}"
            if low not in allowed_map:
                return None, f"aplicativo fora da lista permitida: {entry.strip()}"
            if low not in seen:
                seen.add(low)
                out.append(allowed_map[low])
        return out, None

    def _calc_elapsed_locked(self, now_mono=None):
        now = now_mono if now_mono is not None else time.monotonic()
        focused = self._focused_base_sec
        paused = self._paused_base_sec
        if self._status == "ativo" and self._segment_start_mono > 0:
            focused += max(0.0, now - self._segment_start_mono)
        elif self._status == "pausado" and self._pause_start_mono > 0:
            paused += max(0.0, now - self._pause_start_mono)
        return focused, paused

    def _spawn_watcher(self):
        self._timer_stop.clear()

        def _watch():
            while not self._timer_stop.wait(1.0):
                should_finish = False
                with self._lock:
                    if self._status == "ativo":
                        focused, _ = self._calc_elapsed_locked()
                        if focused >= self._target_sec:
                            should_finish = True
                    elif self._status == "inativo":
                        return
                if should_finish:
                    self.stop(completed=True)
                    return

        self._timer_thread = threading.Thread(target=_watch, daemon=True, name="focus-timer")
        self._timer_thread.start()

    def start(
        self,
        minutos=45,
        volume_spotify=20,
        fechar_distracoes=None,
        abrir_canvas=True,
        confirmado=False,
        find_work_apps_fn=None,
    ):
        if not isinstance(minutos, int) or isinstance(minutos, bool) or not (MIN_FOCUS_MIN <= minutos <= MAX_FOCUS_MIN):
            return 400, {"ok": False, "error": f"minutos deve ser inteiro entre {MIN_FOCUS_MIN} e {MAX_FOCUS_MIN}"}
        if volume_spotify is not None:
            if not isinstance(volume_spotify, int) or isinstance(volume_spotify, bool) or not (0 <= volume_spotify <= MAX_FOCUS_SPOTIFY_VOL):
                return 400, {"ok": False, "error": f"volume_spotify deve ser inteiro entre 0 e {MAX_FOCUS_SPOTIFY_VOL}"}
        if not isinstance(abrir_canvas, bool):
            return 400, {"ok": False, "error": "abrir_canvas deve ser booleano"}
        if not isinstance(confirmado, bool):
            return 400, {"ok": False, "error": "confirmado deve ser booleano"}

        clean_close, err = self._validate_distractions(fechar_distracoes)
        if err:
            return 400, {"ok": False, "error": err}

        with self._lock:
            if self._status in ("ativo", "pausado"):
                return 409, {"ok": False, "error": "ja existe uma sessao de foco em andamento"}

        if clean_close and not confirmado and find_work_apps_fn is not None:
            work_labels = find_work_apps_fn(clean_close)
            if work_labels:
                return 409, {
                    "ok": False,
                    "needs_confirmation": True,
                    "apps_para_fechar": work_labels,
                    "message": f"Confirme para fechar educadamente: {', '.join(work_labels)}.",
                }

        prev_vol = None
        if self._get_audio_fn is not None:
            try:
                aud = self._get_audio_fn()
                if isinstance(aud, dict) and isinstance(aud.get("percent"), (int, float)):
                    prev_vol = int(aud["percent"])
            except Exception:
                pass
        prev_br = None
        if self._get_brightness_fn is not None:
            try:
                br = self._get_brightness_fn()
                if isinstance(br, dict) and br.get("supported") and isinstance(br.get("percent"), int):
                    prev_br = int(br["percent"])
            except Exception:
                pass

        env_info = {}
        prev_scene = "normal"
        if self._on_start_env_fn is not None:
            env_info = self._on_start_env_fn(clean_close, abrir_canvas) or {}
            prev_scene = env_info.get("prev_scene") or "normal"

        if volume_spotify is not None and self._set_volume_fn is not None:
            try:
                self._set_volume_fn(volume_spotify)
            except Exception:
                pass

        now_mono = time.monotonic()
        with self._lock:
            self._status = "ativo"
            self._minutos_meta = minutos
            self._target_sec = minutos * 60
            self._focused_base_sec = 0.0
            self._segment_start_mono = now_mono
            self._paused_base_sec = 0.0
            self._pause_start_mono = 0.0
            self._pause_count = 0
            self._prev_volume = prev_vol
            self._prev_brightness = prev_br
            self._prev_scene = prev_scene
            self._last_summary = None
        self._spawn_watcher()

        state = self.get_status()
        state["message"] = f"Modo foco iniciado ({minutos} min)."
        return 200, state

    def pause(self):
        now_mono = time.monotonic()
        with self._lock:
            if self._status != "ativo":
                return 409, {"ok": False, "error": "nenhuma sessao de foco ativa para pausar"}
            self._focused_base_sec += max(0.0, now_mono - self._segment_start_mono)
            self._segment_start_mono = 0.0
            self._pause_start_mono = now_mono
            self._pause_count += 1
            self._status = "pausado"
        st = self.get_status()
        st["message"] = "Foco pausado."
        return 200, st

    def resume(self):
        now_mono = time.monotonic()
        with self._lock:
            if self._status != "pausado":
                return 409, {"ok": False, "error": "o foco nao esta pausado"}
            if self._pause_start_mono > 0:
                self._paused_base_sec += max(0.0, now_mono - self._pause_start_mono)
                self._pause_start_mono = 0.0
            self._segment_start_mono = now_mono
            self._status = "ativo"
        st = self.get_status()
        st["message"] = "Foco retomado."
        return 200, st

    def stop(self, completed=False):
        now_mono = time.monotonic()
        with self._lock:
            if self._status not in ("ativo", "pausado"):
                return 409, {"ok": False, "error": "nenhuma sessao de foco em andamento"}
            focused, paused = self._calc_elapsed_locked(now_mono)
            pauses = self._pause_count
            meta = self._minutos_meta
            prev_vol = self._prev_volume
            prev_br = self._prev_brightness
            prev_scene = self._prev_scene

            self._status = "inativo"
            self._segment_start_mono = 0.0
            self._pause_start_mono = 0.0
            self._focused_base_sec = 0.0
            self._paused_base_sec = 0.0
            self._timer_stop.set()

            summary = {
                "concluido": bool(completed),
                "minutos_meta": meta,
                "focado_seg": int(round(focused)),
                "pausado_seg": int(round(paused)),
                "pausas": pauses,
                "encerrado_em": datetime.datetime.now().strftime("%H:%M"),
            }
            self._last_summary = summary
            self._save_locked()

        if prev_vol is not None and self._set_volume_fn is not None:
            try:
                self._set_volume_fn(prev_vol)
            except Exception:
                pass
        if prev_br is not None and self._set_brightness_fn is not None:
            try:
                self._set_brightness_fn(max(MIN_SAFE_BRIGHTNESS, int(prev_br)))
            except Exception:
                pass
        if self._on_restore_scene_fn is not None:
            try:
                self._on_restore_scene_fn(prev_scene)
            except Exception:
                pass
        if completed and self._alert_manager is not None:
            try:
                mins_done = max(1, int(round(summary["focado_seg"] / 60.0)))
                self._alert_manager.emit(
                    "foco_concluido",
                    f"Sessao de foco concluida: {mins_done} min focados e {summary['pausas']} pausa(s). Brilho e volume restaurados.",
                )
            except Exception:
                pass

        st = self.get_status()
        st["resumo"] = summary
        st["message"] = "Sessao de foco concluida. Brilho e volume restaurados." if completed else "Foco encerrado. Brilho e volume restaurados."
        return 200, st

    def get_status(self):
        with self._lock:
            focused, paused = self._calc_elapsed_locked()
            active = self._status in ("ativo", "pausado")
            rem = max(0, int(round(self._target_sec - focused))) if active else 0
            status = self._status
            summary = dict(self._last_summary) if isinstance(self._last_summary, dict) else None
            meta = self._minutos_meta
            pauses = self._pause_count
        next_task = None
        if self._next_task_fn is not None:
            try:
                next_task = self._next_task_fn()
            except Exception:
                next_task = None
        return {
            "ok": True,
            "ativo": active,
            "status": status,
            "minutos_meta": meta,
            "focado_seg": int(round(focused)) if active else 0,
            "pausado_seg": int(round(paused)) if active else 0,
            "restante_seg": rem,
            "pausas": pauses if active else 0,
            "ultimo_resumo": summary,
            "proxima_tarefa": next_task,
        }

    def get_compact_state(self):
        with self._lock:
            focused, _ = self._calc_elapsed_locked()
            active = self._status in ("ativo", "pausado")
            rem = max(0, int(round(self._target_sec - focused))) if active else 0
            return {
                "ativo": active,
                "status": self._status,
                "minutos_meta": self._minutos_meta,
                "restante_seg": rem,
                "focado_seg": int(round(focused)) if active else 0,
                "pausas": self._pause_count if active else 0,
            }
