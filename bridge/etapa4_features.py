"""Modulos multiplataforma da Etapa 4 (stdlib pura, zero Win32/winreg no topo):
- HealthPeakTracker + build_health_report (Saude do notebook em portugues simples)
- PresenceTracker (Presenca inteligente fail-safe contra Doze/DERP/relay, nunca desbloqueia)
- GuestSessionManager (Modo convidado temporario com SHA-256, lista fechada e expiracao)
- build_intent_catalog (Catalogo declarativo de intencoes em linguagem natural para GET /intencoes)
"""

import datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time

GUEST_ID_RE = re.compile(r"^gst_[0-9a-f]{12}$")
GUEST_ALLOWED_COMMANDS = frozenset({
    "volume_definir",
    "volume_mais",
    "volume_menos",
    "volume_mudo",
    "midia_play_pause",
    "avancar_10s",
    "voltar_10s",
    "tela_cheia_alternar",
    "pular_abertura",
})
MAX_GUEST_SESSIONS = 5
MIN_GUEST_MIN = 5
MAX_GUEST_MIN = 480
MAX_GUEST_CODE_LEN = 128
GUEST_FAIL_WINDOW_SEC = 60.0
GUEST_FAIL_LIMIT = 10
MIN_PRESENCE_MIN = 3
MAX_PRESENCE_MIN = 30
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


# ---------------------------------------------------------------------------
# 1) SAUDE DO NOTEBOOK
# ---------------------------------------------------------------------------

class HealthPeakTracker:
    """Mantem em memoria o pico termico da sessao e de uso em jogo (sem gravar arquivos)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._gpu_pico_c = None
        self._cpu_pico_c = None
        self._jogo_pico_gpu_c = None
        self._jogo_pico_cpu_c = None
        self._jogo_pico_em = ""
        self._jogo_pico_nome = ""

    def record_sample(self, gpu_temp_c=None, cpu_temp_c=None, in_game=False, game_name=""):
        now_str = datetime.datetime.now().strftime("%H:%M")
        with self._lock:
            if isinstance(gpu_temp_c, (int, float)) and gpu_temp_c > 0:
                g = int(round(gpu_temp_c))
                if self._gpu_pico_c is None or g > self._gpu_pico_c:
                    self._gpu_pico_c = g
                if in_game and (self._jogo_pico_gpu_c is None or g > self._jogo_pico_gpu_c):
                    self._jogo_pico_gpu_c = g
                    self._jogo_pico_em = now_str
                    if game_name:
                        self._jogo_pico_nome = _strip_ctrl(game_name, 60)
            if isinstance(cpu_temp_c, (int, float)) and cpu_temp_c > 0:
                c = int(round(cpu_temp_c))
                if self._cpu_pico_c is None or c > self._cpu_pico_c:
                    self._cpu_pico_c = c
                if in_game and (self._jogo_pico_cpu_c is None or c > self._jogo_pico_cpu_c):
                    self._jogo_pico_cpu_c = c
                    self._jogo_pico_em = now_str
                    if game_name:
                        self._jogo_pico_nome = _strip_ctrl(game_name, 60)

    def snapshot(self):
        with self._lock:
            return {
                "gpu_pico_c": self._gpu_pico_c,
                "cpu_pico_c": self._cpu_pico_c,
                "jogo_pico_gpu_c": self._jogo_pico_gpu_c,
                "jogo_pico_cpu_c": self._jogo_pico_cpu_c,
                "jogo_pico_em": self._jogo_pico_em,
                "jogo_pico_nome": self._jogo_pico_nome,
            }


def build_health_report(
    battery=None,
    disk=None,
    gpu=None,
    cpu_percent=None,
    cpu_temp_c=None,
    ram=None,
    peaks=None,
    online_desde="",
    uptime_segundos=0,
    reinicios_7d=0,
    quedas_7d=0,
    ultimo_backup=None,
):
    """Monta relatorio de saude em linguagem simples sem inventar nenhum numero ausente."""
    bat = battery if isinstance(battery, dict) else {}
    dsk = disk if isinstance(disk, dict) else {}
    gp = gpu if isinstance(gpu, dict) else {}
    rm = ram if isinstance(ram, dict) else {}
    pk = peaks if isinstance(peaks, dict) else {}

    severity = 0  # 0=tudo_certo, 1=atencao, 2=alerta
    dicas = []

    def bump(level, text):
        nonlocal severity
        if level == "alerta":
            severity = max(severity, 2)
        elif level == "atencao":
            severity = max(severity, 1)
        dicas.append({"nivel": level, "texto": text})

    # Disco
    disk_status = "indisponivel"
    if dsk.get("disponivel"):
        free_gb = float(dsk.get("livre_gb", 0.0))
        free_pct = float(dsk.get("livre_percent", 100.0))
        if free_pct < 10.0 or free_gb < 10.0:
            disk_status = "alerta"
            bump("alerta", f"Disco {dsk.get('drive', 'C:')} quase cheio ({free_gb:.0f} GB livres). Apague downloads ou jogos antigos para evitar lentidão.")
        elif free_pct < 15.0 or free_gb < 20.0:
            disk_status = "atencao"
            bump("atencao", f"Disco {dsk.get('drive', 'C:')} começando a apertar ({free_gb:.0f} GB livres). Vale revisar a pasta Downloads\\Chulapito e a Lixeira.")
        else:
            disk_status = "ok"

    # Temperatura e uso
    gpu_temp = gp.get("temp_c") if gp.get("available") else None
    temp_status = "indisponivel"
    if isinstance(gpu_temp, (int, float)) or isinstance(cpu_temp_c, (int, float)):
        g_hot = isinstance(gpu_temp, (int, float)) and gpu_temp >= 88
        c_hot = isinstance(cpu_temp_c, (int, float)) and cpu_temp_c >= 93
        g_warm = isinstance(gpu_temp, (int, float)) and gpu_temp >= 80
        c_warm = isinstance(cpu_temp_c, (int, float)) and cpu_temp_c >= 85
        pk_g_warm = isinstance(pk.get("jogo_pico_gpu_c"), (int, float)) and pk["jogo_pico_gpu_c"] >= 86
        if g_hot or c_hot:
            temp_status = "alerta"
            bump("alerta", "Notebook muito quente agora. Eleve a traseira, confira as saídas de ar e ative ventoinha mais forte no NitroSense.")
        elif g_warm or c_warm or pk_g_warm:
            temp_status = "atencao"
            bump("atencao", "Temperatura subindo em carga alta. Manter a base livre e a ventoinha limpa ajuda a evitar queda de desempenho.")
        else:
            temp_status = "ok"

    # Memoria RAM
    ram_pct = rm.get("percent")
    ram_status = "ok"
    if isinstance(ram_pct, (int, float)):
        if ram_pct >= 92:
            ram_status = "alerta"
            bump("alerta", f"Memória RAM quase cheia ({int(ram_pct)}%). Feche abas ou apps que não está usando.")
        elif ram_pct >= 85:
            ram_status = "atencao"
            bump("atencao", f"Memória RAM alta ({int(ram_pct)}%). Se sentir travadas, feche programas em segundo plano.")

    # Bateria e desgaste (somente quando Windows informar de verdade)
    bat_status = "indisponivel"
    if bat.get("percent") is not None:
        bat_status = "ok"
        if bat.get("desgaste_disponivel") and isinstance(bat.get("saude_percent"), (int, float)) and bat["saude_percent"] < 70:
            bat_status = "atencao"
            bump("atencao", f"Bateria com desgaste perceptível ({bat['saude_percent']:.0f}% da capacidade original). Evite descarregar até 0% com frequência.")
        elif not bat.get("ac_online") and isinstance(bat.get("percent"), (int, float)) and bat["percent"] <= 15:
            bat_status = "atencao"
            bump("atencao", f"Bateria baixa fora da tomada ({int(bat['percent'])}%). Conecte o carregador.")

    # Ponte e backup
    if int(quedas_7d or 0) >= 5:
        bump("atencao", f"A ponte reiniciou {int(quedas_7d)} vezes nos últimos 7 dias sem pedido manual. Confira o histórico.")
    if not isinstance(ultimo_backup, dict) or not ultimo_backup.get("existe"):
        bump("info", "Ainda não há backup das configurações. Crie um backup rápido na página Sistema.")
    elif int(ultimo_backup.get("dias_atras", 0)) >= 14:
        bump("info", f"Último backup foi há {int(ultimo_backup['dias_atras'])} dias. Vale gerar uma nova cópia segura.")

    status_geral = ("tudo_certo", "atencao", "alerta")[severity]
    if status_geral == "tudo_certo":
        resumo = "Tudo funcionando bem. Nenhum ponto de atenção agora."
    elif status_geral == "atencao":
        n_att = sum(1 for d in dicas if d["nivel"] in ("atencao", "alerta"))
        resumo = f"Vale dar uma olhada em {n_att} ponto(s) abaixo."
    else:
        resumo = "Há um cuidado importante para resolver hoje."

    return {
        "ok": True,
        "status_geral": status_geral,
        "resumo": resumo,
        "dicas": dicas,
        "verificado_em": datetime.datetime.now().strftime("%H:%M"),
        "bateria": {
            "disponivel": bat.get("percent") is not None,
            "percent": bat.get("percent"),
            "ac_online": bat.get("ac_online"),
            "status": bat.get("status") or "Indisponível",
            "capacidade_atual_wh": bat.get("capacidade_atual_wh"),
            "capacidade_desenho_wh": bat.get("capacidade_desenho_wh"),
            "desgaste_disponivel": bool(bat.get("desgaste_disponivel", False)),
            "saude_percent": bat.get("saude_percent"),
            "desgaste_percent": bat.get("desgaste_percent"),
            "motivo_desgaste": bat.get("motivo_desgaste") or "",
            "nivel": bat_status,
        },
        "disco": {
            "disponivel": bool(dsk.get("disponivel", False)),
            "drive": dsk.get("drive", "C:"),
            "total_gb": dsk.get("total_gb"),
            "livre_gb": dsk.get("livre_gb"),
            "usado_percent": dsk.get("usado_percent"),
            "livre_percent": dsk.get("livre_percent"),
            "nivel": disk_status,
        },
        "temperatura": {
            "cpu_percent": cpu_percent,
            "cpu_temp_c": cpu_temp_c,
            "gpu_disponivel": bool(gp.get("available", False)),
            "gpu_nome": gp.get("name", ""),
            "gpu_percent": gp.get("percent"),
            "gpu_temp_c": gpu_temp,
            "vram_used_mb": gp.get("vram_used_mb"),
            "vram_total_mb": gp.get("vram_total_mb"),
            "pico_sessao_gpu_c": pk.get("gpu_pico_c"),
            "pico_sessao_cpu_c": pk.get("cpu_pico_c"),
            "jogo_pico_gpu_c": pk.get("jogo_pico_gpu_c"),
            "jogo_pico_cpu_c": pk.get("jogo_pico_cpu_c"),
            "jogo_pico_em": pk.get("jogo_pico_em", ""),
            "jogo_pico_nome": pk.get("jogo_pico_nome", ""),
            "nivel": temp_status,
        },
        "memoria": {
            "disponivel": rm.get("percent") is not None,
            "percent": rm.get("percent"),
            "used_gb": rm.get("used_gb"),
            "total_gb": rm.get("total_gb"),
            "nivel": ram_status,
        },
        "ponte": {
            "online_desde": online_desde,
            "uptime_segundos": int(uptime_segundos or 0),
            "reinicios_7d": int(reinicios_7d or 0),
            "quedas_7d": int(quedas_7d or 0),
            "ultimo_backup": ultimo_backup or {"existe": False},
        },
    }


# ---------------------------------------------------------------------------
# 2) PRESENCA INTELIGENTE (FAIL-SAFE CONTRA DOZE / DERP / RELAY)
# ---------------------------------------------------------------------------

class PresenceTracker:
    """Maquina de estados da presenca inteligente.
    - Desligada por padrao.
    - Em duvida (celular dormindo/Doze, relay DERP, sinal antigo, erro de rede): NUNCA bloqueia e zera contagem.
    - Ao voltar: nunca desbloqueia o Windows, apenas registra e avisa.
    """

    def __init__(self, peer_hint="MeuCelular", tolerance_minutes=5):
        self._lock = threading.Lock()
        self._enabled = False
        self._tolerance_minutes = int(tolerance_minutes)
        self._peer_hint = str(peer_hint or "MeuCelular")
        self._status = "desligada"
        self._away_since = None
        self._consecutive_away = 0
        self._warned_for_away = False
        self._locked_for_away = False
        self._last_check = ""
        self._last_detail = "Desligada por padrão. Só bloqueia com ausência confirmada."
        self._ultima_chegada = ""
        self._chegou_recentemente_until = 0.0
        self._pending_suggestion = None
        self._suggestion_enabled = True
        self._suggestion_hour_map = {
            "manha_tarde": "modo_estudo",  # 06:00 - 17:59
            "noite": "modo_jogo",          # 18:00 - 21:59
            "madrugada": "modo_cinema",    # 22:00 - 05:59
        }

    def suggest_scene_for_hour(self, hour):
        h = int(hour) % 24
        if 6 <= h <= 17:
            return self._suggestion_hour_map["manha_tarde"]
        if 18 <= h <= 21:
            return self._suggestion_hour_map["noite"]
        return self._suggestion_hour_map["madrugada"]

    def dismiss_suggestion(self):
        with self._lock:
            self._pending_suggestion = None
        return True, "Sugestao de chegada dispensada."

    def configure(self, enabled, tolerance_minutes=None, peer_hint=None):
        if not isinstance(enabled, bool):
            return False, "ativo deve ser booleano", self.get_public_state()
        if tolerance_minutes is not None:
            if not isinstance(tolerance_minutes, int) or isinstance(tolerance_minutes, bool):
                return False, "tolerancia_minutos deve ser inteiro", self.get_public_state()
            if not (MIN_PRESENCE_MIN <= tolerance_minutes <= MAX_PRESENCE_MIN):
                return False, f"tolerancia_minutos deve ficar entre {MIN_PRESENCE_MIN} e {MAX_PRESENCE_MIN}", self.get_public_state()
        with self._lock:
            self._enabled = enabled
            if tolerance_minutes is not None:
                self._tolerance_minutes = tolerance_minutes
            if peer_hint:
                self._peer_hint = str(peer_hint)
            self._away_since = None
            self._consecutive_away = 0
            self._warned_for_away = False
            self._locked_for_away = False
            if enabled:
                self._status = "verificando"
                self._last_detail = f"Ativada (tolerância de {self._tolerance_minutes} min). Em dúvida, não bloqueia."
            else:
                self._status = "desligada"
                self._last_detail = "Desligada por padrão. Só bloqueia com ausência confirmada."
        return True, "presenca atualizada", self.get_public_state()

    def process_probe(self, probe, idle_seconds=999.0, now_mono=None, now_str=None):
        """Processa uma leitura e retorna acoes a executar: {'warn': str|None, 'lock': bool, 'arrived': str|None}."""
        now_m = now_mono if now_mono is not None else time.monotonic()
        stamp = now_str or datetime.datetime.now().strftime("%H:%M")
        actions = {"warn": None, "lock": False, "arrived": None}

        with self._lock:
            if not self._enabled:
                return actions
            self._last_check = stamp
            reliable = bool(isinstance(probe, dict) and probe.get("reliable") is True)
            at_home = probe.get("at_home") if isinstance(probe, dict) else None
            reason = str((probe or {}).get("reason", "")).strip()

            # REGRA DE OURO: qualquer ambiguidade (Doze, DERP, stale, erro) ZERA contagem e NUNCA bloqueia.
            if not reliable or at_home is None:
                self._away_since = None
                self._consecutive_away = 0
                self._warned_for_away = False
                self._status = "em_duvida"
                self._last_detail = reason or "Em dúvida (celular dormindo ou em relay) — não bloqueei."
                return actions

            if at_home is True:
                was_away_or_locked = self._locked_for_away or self._status == "ausente"
                self._away_since = None
                self._consecutive_away = 0
                self._warned_for_away = False
                if was_away_or_locked:
                    self._ultima_chegada = stamp
                    self._chegou_recentemente_until = now_m + 300.0
                    actions["arrived"] = f"Celular voltou para casa às {stamp} (desbloqueio continua manual)."
                    if self._suggestion_enabled:
                        try:
                            cur_hour = int(stamp.split(":", 1)[0])
                        except Exception:
                            cur_hour = datetime.datetime.now().hour
                        sug_scene = self.suggest_scene_for_hour(cur_hour)
                        self._pending_suggestion = {
                            "cena": sug_scene,
                            "horario": stamp,
                            "expires_at": now_m + 900.0,
                        }
                        actions["suggestion"] = {"cena": sug_scene, "horario": stamp}
                if self._locked_for_away:
                    self._status = "em_casa"
                    self._last_detail = f"Celular voltou às {stamp} — o notebook continua bloqueado até você entrar."
                    self._locked_for_away = False
                else:
                    self._status = "em_casa"
                    self._last_detail = reason or f"Celular na rede de casa às {stamp}."
                return actions

            # Ausencia CONFIRMADA (reliable=True and at_home=False)
            self._consecutive_away += 1
            if self._away_since is None:
                self._away_since = now_m
            elapsed = max(0.0, now_m - self._away_since)
            tol_sec = float(self._tolerance_minutes * 60)
            remaining = tol_sec - elapsed

            if self._locked_for_away:
                self._status = "bloqueado"
                self._last_detail = f"Notebook bloqueado por ausência (verificado às {stamp})."
                return actions

            if elapsed >= tol_sec and self._consecutive_away >= 2:
                if float(idle_seconds or 0.0) < 45.0:
                    self._status = "ausente"
                    self._last_detail = "Notebook em uso agora; bloqueio adiado por segurança."
                    return actions
                self._locked_for_away = True
                self._status = "bloqueado"
                self._last_detail = f"Bloqueado após {self._tolerance_minutes} min de ausência confirmada ({stamp})."
                actions["lock"] = True
                return actions

            self._status = "ausente"
            mins_away = int(elapsed // 60)
            self._last_detail = f"Ausência confirmada há {mins_away} min (tolerância {self._tolerance_minutes} min)."
            if not self._warned_for_away and 0 < remaining <= 60.0 and self._consecutive_away >= 2:
                self._warned_for_away = True
                actions["warn"] = f"Celular fora da rede de casa. O notebook vai bloquear em ~{max(10, int(remaining))}s."
            return actions

    def get_public_state(self):
        with self._lock:
            now_m = time.monotonic()
            return {
                "enabled": self._enabled,
                "tolerance_minutes": self._tolerance_minutes,
                "status": self._status,
                "last_check": self._last_check,
                "last_detail": self._last_detail,
                "ultima_chegada": self._ultima_chegada,
                "chegou_recentemente": bool(self._ultima_chegada and now_m < self._chegou_recentemente_until),
                "sugestao_chegada": (
                    {"cena": self._pending_suggestion["cena"], "horario": self._pending_suggestion["horario"]}
                    if (self._pending_suggestion and now_m < self._pending_suggestion.get("expires_at", 0.0))
                    else None
                ),
            }


# ---------------------------------------------------------------------------
# 3) MODO CONVIDADO TEMPORARIO (SOMENTE SHA-256, LISTA FECHADA E EXPIRACAO)
# ---------------------------------------------------------------------------

class GuestSessionManager:
    """Gerencia acessos temporarios de convidado com entropia >= 144 bits e hash SHA-256."""

    def __init__(self, state_path=None):
        self.state_path = Path(state_path) if state_path else None
        self._lock = threading.RLock()
        self._sessions = {}  # id -> {id, rotulo, digest, criado_em, expira_em_ts, expira_em, usos}
        self._fail_by_ip = {}  # ip -> [mono_ts, ...]
        self._load()

    def _hash_code(self, code):
        return hashlib.sha256(str(code).encode("utf-8")).hexdigest()

    def _load(self):
        if not self.state_path or not self.state_path.exists():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            now = time.time()
            with self._lock:
                for sid, rec in raw.items():
                    if not isinstance(rec, dict) or not GUEST_ID_RE.match(str(sid)):
                        continue
                    dig = str(rec.get("digest", ""))
                    exp = float(rec.get("expira_em_ts", 0))
                    if len(dig) == 64 and exp > now:
                        self._sessions[sid] = {
                            "id": sid,
                            "rotulo": _strip_ctrl(rec.get("rotulo", "Convidado"), 40) or "Convidado",
                            "digest": dig,
                            "criado_em": str(rec.get("criado_em", "")),
                            "expira_em_ts": exp,
                            "expira_em": str(rec.get("expira_em", "")),
                            "usos": int(rec.get("usos", 0)),
                        }
        except Exception:
            pass

    def _save_locked(self):
        if not self.state_path:
            return
        try:
            _atomic_write_json(self.state_path, self._sessions)
        except Exception:
            pass

    def _prune_locked(self):
        now = time.time()
        expired = [sid for sid, rec in self._sessions.items() if rec["expira_em_ts"] <= now]
        for sid in expired:
            del self._sessions[sid]
        if expired:
            self._save_locked()

    def create_session(self, minutos=60, rotulo="Convidado"):
        if not isinstance(minutos, int) or isinstance(minutos, bool):
            return 400, {"ok": False, "error": "minutos deve ser um numero inteiro"}
        if not (MIN_GUEST_MIN <= minutos <= MAX_GUEST_MIN):
            return 400, {"ok": False, "error": f"minutos deve ficar entre {MIN_GUEST_MIN} e {MAX_GUEST_MIN}"}
        if rotulo is not None and not isinstance(rotulo, str):
            return 400, {"ok": False, "error": "rotulo invalido"}
        clean_label = _strip_ctrl(rotulo or "Convidado", 40) or "Convidado"

        with self._lock:
            self._prune_locked()
            if len(self._sessions) >= MAX_GUEST_SESSIONS:
                return 429, {"ok": False, "error": f"limite de {MAX_GUEST_SESSIONS} acessos convidados ativos atingido; revogue um antes de criar outro"}
            code = secrets.token_urlsafe(18)  # 144 bits de entropia
            sid = "gst_" + secrets.token_hex(6)
            now_dt = datetime.datetime.now()
            exp_dt = now_dt + datetime.timedelta(minutes=minutos)
            exp_ts = time.time() + (minutos * 60)
            self._sessions[sid] = {
                "id": sid,
                "rotulo": clean_label,
                "digest": self._hash_code(code),
                "criado_em": now_dt.strftime("%H:%M"),
                "expira_em_ts": exp_ts,
                "expira_em": exp_dt.strftime("%H:%M"),
                "usos": 0,
            }
            self._save_locked()

        return 200, {
            "ok": True,
            "id": sid,
            "rotulo": clean_label,
            "codigo": code,  # exibido UMA unica vez na criacao
            "minutos": minutos,
            "expires_in_sec": minutos * 60,
            "expira_em": exp_dt.strftime("%H:%M"),
            "url_caminho": "/convidado",
            "comandos_permitidos": sorted(GUEST_ALLOWED_COMMANDS),
            "message": f"Acesso convidado criado por {minutos} min. O codigo so aparece agora.",
        }

    def authenticate(self, raw_code, client_ip="local"):
        """Valida header X-Chulapito-Guest. Retorna (status_code, session_public_or_none, error_msg)."""
        now_m = time.monotonic()
        ip_key = str(client_ip or "local")
        with self._lock:
            recent_fails = [t for t in self._fail_by_ip.get(ip_key, []) if (now_m - t) < GUEST_FAIL_WINDOW_SEC]
            if len(recent_fails) >= GUEST_FAIL_LIMIT:
                self._fail_by_ip[ip_key] = recent_fails
                return 429, None, "muitas tentativas invalidas; aguarde 1 minuto"

        if not isinstance(raw_code, str) or not raw_code.strip() or len(raw_code) > MAX_GUEST_CODE_LEN:
            self._record_fail(ip_key, now_m)
            return 401, None, "codigo de convidado invalido ou ausente"

        candidate_digest = self._hash_code(raw_code.strip())
        now_ts = time.time()
        matched = None
        with self._lock:
            self._prune_locked()
            for rec in self._sessions.values():
                if hmac.compare_digest(candidate_digest, rec["digest"]):
                    if rec["expira_em_ts"] > now_ts:
                        matched = rec
                    break
            if matched is None:
                self._record_fail_locked(ip_key, now_m)
                return 401, None, "este acesso temporario expirou ou foi encerrado"
            matched["usos"] = int(matched.get("usos", 0)) + 1
            rem = max(0, int(matched["expira_em_ts"] - now_ts))
            return 200, {
                "id": matched["id"],
                "rotulo": matched["rotulo"],
                "expira_em": matched["expira_em"],
                "expires_in_sec": rem,
            }, ""

    def _record_fail(self, ip_key, now_m):
        with self._lock:
            self._record_fail_locked(ip_key, now_m)

    def _record_fail_locked(self, ip_key, now_m):
        arr = [t for t in self._fail_by_ip.get(ip_key, []) if (now_m - t) < GUEST_FAIL_WINDOW_SEC]
        arr.append(now_m)
        self._fail_by_ip[ip_key] = arr

    def is_command_allowed(self, cmd_name):
        return isinstance(cmd_name, str) and cmd_name in GUEST_ALLOWED_COMMANDS

    def revoke(self, session_id=None, todas=False):
        if todas:
            if not isinstance(todas, bool):
                return 400, {"ok": False, "error": "todas deve ser booleano"}
            with self._lock:
                count = len(self._sessions)
                self._sessions.clear()
                self._save_locked()
            return 200, {"ok": True, "revogados": count, "message": "Todos os acessos de convidado foram encerrados."}
        if not isinstance(session_id, str) or not GUEST_ID_RE.match(session_id):
            return 400, {"ok": False, "error": "identificador de sessao convidada invalido"}
        with self._lock:
            if session_id not in self._sessions:
                return 404, {"ok": False, "error": "sessao nao encontrada ou ja expirada"}
            del self._sessions[session_id]
            self._save_locked()
        return 200, {"ok": True, "revogado": session_id, "message": "Acesso convidado revogado."}

    def list_sessions(self):
        now_ts = time.time()
        with self._lock:
            self._prune_locked()
            out = []
            for rec in self._sessions.values():
                out.append({
                    "id": rec["id"],
                    "rotulo": rec["rotulo"],
                    "criado_em": rec["criado_em"],
                    "expira_em": rec["expira_em"],
                    "expires_in_sec": max(0, int(rec["expira_em_ts"] - now_ts)),
                    "usos": int(rec.get("usos", 0)),
                })
            out.sort(key=lambda x: x["expires_in_sec"])
            return out

    def active_count(self):
        with self._lock:
            self._prune_locked()
            return len(self._sessions)


# ---------------------------------------------------------------------------
# 4) CATALOGO DECLARATIVO DE INTENCOES EM LINGUAGEM NATURAL (GET /intencoes)
# ---------------------------------------------------------------------------

_BASE_INTENTS = (
    ("ativar_modo_cinema", "modos", ["ligar modo cinema", "quero ver filme", "modo cinema crunchyroll"], "modo_cinema", {"streaming": "youtube|prime_video|crunchyroll (opcional)"}, False, ""),
    ("sair_modo_cinema", "modos", ["sair do modo cinema", "desligar cinema"], "sair_modo_cinema", {}, False, ""),
    ("ativar_modo_jogo", "modos", ["ligar modo jogo", "hora de jogar"], "modo_jogo", {}, True, "Fecha apps de trabalho da lista combinada antes de abrir Discord, Steam, Spotify e NitroSense."),
    ("ativar_modo_estudo", "modos", ["modo estudo", "vou estudar"], "modo_estudo", {}, False, ""),
    ("ativar_modo_dormir", "modos", ["dormir em 30 minutos", "desligar em 45 minutos"], "modo_dormir", {"minutos": "int 5..240", "acao_final": "suspender|desligar"}, True, "Agenda suspensão ou desligamento automático ao final do timer."),
    ("cancelar_modo_dormir", "modos", ["cancelar timer de sono", "parar modo dormir"], "cancelar_modo_dormir", {}, False, ""),
    ("desfazer_ultimo_modo", "modos", ["desfazer último modo", "voltar ao modo anterior"], "desfazer_ultimo_modo", {}, False, ""),
    ("ajustar_volume", "midia_e_som", ["volume 40", "colocar som em 25%"], "volume_definir", {"volume": "int 0..100"}, False, ""),
    ("aumentar_volume", "midia_e_som", ["aumentar volume", "mais alto"], "volume_mais", {}, False, ""),
    ("diminuir_volume", "midia_e_som", ["diminuir volume", "abaixar som"], "volume_menos", {}, False, ""),
    ("alternar_mudo", "midia_e_som", ["mutar", "silenciar som", "mudo"], "volume_mudo", {}, False, ""),
    ("pausar_ou_tocar", "midia_e_som", ["pausar", "play", "continuar vídeo"], "midia_play_pause", {}, False, ""),
    ("pular_abertura", "midia_e_som", ["pular abertura", "pular intro"], "pular_abertura", {"segundos": "int 10..180 (opcional)"}, False, ""),
    ("avancar_video", "midia_e_som", ["avançar 10 segundos", "pular um pouco"], "avancar_10s", {}, False, ""),
    ("voltar_video", "midia_e_som", ["voltar 10 segundos", "retroceder"], "voltar_10s", {}, False, ""),
    ("alternar_tela_cheia", "tela_e_controle", ["tela cheia", "sair da tela cheia"], "tela_cheia_alternar", {}, False, ""),
    ("abrir_youtube", "tela_e_controle", ["abrir youtube", "colocar youtube"], "abrir_youtube", {}, False, ""),
    ("abrir_prime_video", "tela_e_controle", ["abrir prime video"], "abrir_prime_video_app", {}, False, ""),
    ("abrir_crunchyroll", "tela_e_controle", ["abrir crunchyroll"], "abrir_crunchyroll", {}, False, ""),
    ("brilho_minimo", "tela_e_controle", ["brilho mínimo", "escurecer tela do notebook"], "brilho_minimo", {}, False, ""),
    ("brilho_restaurar", "tela_e_controle", ["restaurar brilho", "brilho normal"], "brilho_restaurar", {}, False, ""),
    ("ligar_tela_viva", "tela_e_controle", ["ligar tela viva"], "tela_viva_ligar", {}, False, ""),
    ("desligar_tela_viva", "tela_e_controle", ["desligar tela viva"], "tela_viva_desligar", {}, False, ""),
    ("iniciar_modo_foco", "estudo_e_foco", ["modo foco 45 minutos", "ativar foco"], "modo_foco_iniciar", {"minutos": "int 5..180", "volume_spotify": "int 0..60"}, True, "Pode fechar apps de distração escolhidos antes de abrir o ambiente de estudo."),
    ("pausar_modo_foco", "estudo_e_foco", ["pausar foco"], "modo_foco_pausar", {}, False, ""),
    ("retomar_modo_foco", "estudo_e_foco", ["retomar foco", "continuar foco"], "modo_foco_retomar", {}, False, ""),
    ("encerrar_modo_foco", "estudo_e_foco", ["encerrar foco", "sair do modo foco"], "modo_foco_encerrar", {}, False, ""),
    ("fechar_janela", "energia_e_seguranca", ["fechar janela específica"], "fechar_janela", {"id": "id temporário de GET /apps"}, True, "Fecha uma janela aberta do usuário (pode conter trabalho não salvo)."),
    ("discord_sair_call", "jogos_e_discord", ["sair da call", "desconectar do discord"], "discord_sair_call", {}, True, "Desconecta imediatamente da chamada de voz no Discord."),
    ("bloquear_notebook", "energia_e_seguranca", ["bloquear notebook", "travar tela"], "bloquear", {}, True, "Bloqueia a sessão do Windows imediatamente."),
    ("desligar_notebook", "energia_e_seguranca", ["desligar notebook"], "desligar", {}, True, "Agenda o desligamento completo do notebook."),
    ("reiniciar_notebook", "energia_e_seguranca", ["reiniciar notebook"], "reiniciar", {}, True, "Agenda a reinicialização do notebook."),
    ("cancelar_desligar", "energia_e_seguranca", ["cancelar desligamento"], "cancelar_desligar", {}, False, ""),
    ("verificar_saude", "convidado_e_sistema", ["saúde do notebook", "como está o notebook"], "saude_verificar", {}, False, ""),
    ("limpar_historico", "convidado_e_sistema", ["limpar histórico"], "historico_limpar", {}, True, "Apaga os registros do histórico de atividades."),
    ("criar_convidado", "convidado_e_sistema", ["criar acesso convidado"], "convidado_criar", {"minutos": "int 5..480", "rotulo": "str <= 40"}, False, ""),
    ("revogar_convidado", "convidado_e_sistema", ["revogar convidado", "encerrar acessos convidados"], "convidado_revogar", {"id": "gst_... ou todas: true"}, False, ""),
    ("configurar_presenca", "energia_e_seguranca", ["ligar presença", "desligar presença"], "presenca_configurar", {"ativo": "bool", "tolerancia_minutos": "int 3..30 (opcional)"}, True, "Ao ligar, pode bloquear a tela quando detectar ausência confirmada."),
    ("trocar_perfil_eq_p40i", "midia_e_som", ["grave forte", "pagode ao vivo", "eq cinema", "perfil padrao", "voz e podcast", "eq neutro"], "audio_perfil_eq", {"perfil": "padrao|grave_forte|pagode_ao_vivo|voz_podcast|jogo|cinema|foco|neutro"}, False, ""),
    ("trocar_saida_audio", "midia_e_som", ["som no fone", "som no monitor", "som no notebook"], "audio_saida_definir", {"categoria": "fone|monitor|notebook ou id out_..."}, False, ""),
    ("ajustar_volume_app", "midia_e_som", ["volume do spotify 30", "mutar discord"], "audio_app_volume", {"app": "spotify|discord|jogo|navegador", "volume": "int 0..100 (opcional)", "mudo": "bool (opcional)"}, False, ""),
    ("mutar_microfone_global", "midia_e_som", ["mutar microfone", "abrir microfone", "alternar microfone"], "microfone_mudo", {"mutado": "bool (opcional; ausente alterna)"}, False, ""),
    ("restaurar_eq_original", "midia_e_som", ["restaurar backup do equalizador"], "audio_eq_restaurar", {}, True, "Sobrescreve o perfil atual do Peace com o backup original."),
    ("configurar_som_contexto", "midia_e_som", ["ligar som por contexto", "desligar som por contexto"], "audio_contexto_configurar", {"ativo": "bool", "mapa": "dict cena->perfil (opcional)"}, False, ""),
)


def build_intent_catalog(commands_dict):
    """Constroi catalogo filtrado exclusivamente pelos comandos presentes na lista fechada."""
    valid_cmds = set(commands_dict.keys()) if isinstance(commands_dict, dict) else set()
    itens = []
    categorias = set()
    for intencao, cat, exemplos, cmd, params, confirm, motivo in _BASE_INTENTS:
        if cmd not in valid_cmds:
            continue
        categorias.add(cat)
        itens.append({
            "intencao": intencao,
            "categoria": cat,
            "exemplos": list(exemplos),
            "comando": cmd,
            "parametros_aceitos": dict(params),
            "pede_confirmacao": bool(confirm),
            "motivo_confirmacao": motivo,
        })
    return {
        "ok": True,
        "versao": 1,
        "total": len(itens),
        "categorias": sorted(categorias),
        "intencoes": itens,
    }
