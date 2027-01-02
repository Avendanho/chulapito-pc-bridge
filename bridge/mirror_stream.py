"""Motor do Espelho em tempo real: RFC 6455 WebSocket stdlib, qualidade adaptativa e MirrorManager.

100% Python stdlib. Nunca aceita token permanente na URL, nunca grava imagem/video/texto em disco,
nunca permite convidado acessar o espelho e libera captura/codificador imediatamente ao encerrar.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

from mirror_geometry import (
    MIRROR_DEFAULT_MINUTES,
    MIRROR_MAX_MINUTES,
    MIRROR_MIN_MINUTES,
    MirrorGeometry,
    normalize_mirror_mode,
    normalize_mirror_quality,
    normalize_mirror_target,
    resolve_mirror_geometry,
    validate_mirror_input_payload,
)
from mirror_system import (
    MirrorIndicatorOverlay,
    MirrorInputController,
    detect_desktop_security_state,
    get_virtual_screen_rect,
)

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WS_MAX_CLIENT_PAYLOAD = 4096
FRAME_HEADER_MAGIC = b"CM"
AUDIO_HEADER_MAGIC = b"CA"
FRAME_HEADER_LEN = 24
MAX_AUDIO_PAYLOAD = 262144
TICKET_TTL_SEC = 60.0
_TICKET_RE = re.compile(r"^[A-Za-z0-9_\-]{24,96}$")

QUALITY_PRESETS = {
    "leve": {"max_w": 854, "max_h": 480, "fps": 15, "bitrate": 800_000, "label": "Leve"},
    "equilibrado": {"max_w": 1280, "max_h": 720, "fps": 30, "bitrate": 2_200_000, "label": "Equilibrado"},
    "nitido": {"max_w": 1920, "max_h": 1080, "fps": 30, "bitrate": 5_000_000, "label": "Nítido"},
}
QUALITY_LADDER = ("leve", "equilibrado", "nitido")


def _fit_even_dimensions(src_w: int, src_h: int, max_w: int, max_h: int) -> tuple[int, int]:
    sw = max(16, int(src_w))
    sh = max(16, int(src_h))
    scale = min(1.0, max_w / float(sw), max_h / float(sh))
    w = max(160, int(sw * scale) & ~1)
    h = max(120, int(sh * scale) & ~1)
    return w, h


def _sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


class AdaptiveQualityController:
    """Escada adaptativa com histerese (desce rapido em lentidao, sobe conservador sem oscilar)."""

    def __init__(self, initial_mode: str = "automatico", clock_fn=None):
        self._clock = clock_fn or time.monotonic
        self.mode = normalize_mirror_quality(initial_mode) or "automatico"
        self._tier_idx = 1  # comeca em "equilibrado"
        if self.mode in QUALITY_LADDER:
            self._tier_idx = QUALITY_LADDER.index(self.mode)
        self._bad_since: float | None = None
        self._good_since: float | None = None
        self._bitrate_factor = 1.0

    @property
    def active_tier(self) -> str:
        return QUALITY_LADDER[self._tier_idx]

    def set_mode(self, mode: str) -> str:
        norm = normalize_mirror_quality(mode) or "automatico"
        self.mode = norm
        if norm in QUALITY_LADDER:
            self._tier_idx = QUALITY_LADDER.index(norm)
        self._bitrate_factor = 1.0
        self._bad_since = None
        self._good_since = None
        return self.active_tier

    def current_spec(self, src_w: int, src_h: int) -> dict:
        base = QUALITY_PRESETS[self.active_tier]
        ow, oh = _fit_even_dimensions(src_w, src_h, base["max_w"], base["max_h"])
        br = max(350_000, int(base["bitrate"] * self._bitrate_factor))
        return {
            "mode": self.mode,
            "tier": self.active_tier,
            "label": base["label"],
            "out_w": ow,
            "out_h": oh,
            "fps": base["fps"],
            "bitrate": br,
        }

    def record_telemetry(self, rtt_ms: float = 0.0, decode_queue: int = 0, dropped: int = 0, send_backpressure: bool = False) -> bool:
        """Retorna True se o nivel/bitrate mudou e o encoder deve ser atualizado."""
        if self.mode != "automatico":
            return False
        now = self._clock()
        is_bad = (rtt_ms > 180) or (decode_queue >= 3) or (dropped > 0) or send_backpressure
        is_good = (rtt_ms < 60) and (decode_queue == 0) and (dropped == 0) and (not send_backpressure)

        if is_bad:
            self._good_since = None
            if self._bad_since is None:
                self._bad_since = now
                return False
            elapsed = now - self._bad_since
            if elapsed >= 2.0 and self._bitrate_factor > 0.65:
                self._bitrate_factor = 0.65
                return True
            if elapsed >= 4.0 and self._tier_idx > 0:
                self._tier_idx -= 1
                self._bitrate_factor = 1.0
                self._bad_since = now
                return True
            return False

        if is_good:
            self._bad_since = None
            if self._good_since is None:
                self._good_since = now
                return False
            elapsed = now - self._good_since
            if elapsed >= 8.0:
                if self._bitrate_factor < 1.0:
                    self._bitrate_factor = 1.0
                    self._good_since = now
                    return True
                if self._tier_idx < len(QUALITY_LADDER) - 1:
                    self._tier_idx += 1
                    self._bitrate_factor = 1.0
                    self._good_since = now
                    return True
            return False

        self._bad_since = None
        self._good_since = None
        return False


# --- Utilitarios H.264 Annex-B (cache de SPS/PPS para WebCodecs) ---

def _split_annexb_nals(data: bytes) -> list[tuple[bytes, int]]:
    """Retorna lista de (nal_com_start_code, nal_type) para stream Annex-B."""
    nals: list[tuple[bytes, int]] = []
    n = len(data)
    starts: list[tuple[int, int]] = []
    i = 0
    while i < n - 3:
        if data[i] == 0 and data[i + 1] == 0:
            if data[i + 2] == 1:
                starts.append((i, 3))
                i += 3
                continue
            if i + 3 < n and data[i + 2] == 0 and data[i + 3] == 1:
                starts.append((i, 4))
                i += 4
                continue
        i += 1
    for idx, (pos, sc_len) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else n
        body_start = pos + sc_len
        if body_start < end:
            nal_type = data[body_start] & 0x1F
            nals.append((data[pos:end], nal_type))
    return nals


def extract_sps_pps_from_annexb(data: bytes) -> tuple[bytes | None, bytes | None, str | None]:
    """Extrai SPS (7), PPS (8) e string avc1.PPCCLL de payload Annex-B."""
    sps = None
    pps = None
    codec_str = None
    for nal_bytes, ntype in _split_annexb_nals(data):
        if ntype == 7:
            sps = nal_bytes
            sc_len = 4 if nal_bytes.startswith(b"\x00\x00\x00\x01") else 3
            if len(nal_bytes) >= sc_len + 4:
                codec_str = f"avc1.{nal_bytes[sc_len + 1]:02X}{nal_bytes[sc_len + 2]:02X}{nal_bytes[sc_len + 3]:02X}"
        elif ntype == 8:
            pps = nal_bytes
    return sps, pps, codec_str


def ensure_sps_pps_on_keyframe(payload: bytes, sps_cache: bytes | None, pps_cache: bytes | None) -> tuple[bytes, bytes | None, bytes | None, str | None]:
    """Garante que todo keyframe H.264 contenha SPS + PPS antes do IDR."""
    sps, pps, codec_str = extract_sps_pps_from_annexb(payload)
    new_sps = sps or sps_cache
    new_pps = pps or pps_cache
    if not sps and new_sps and new_pps:
        return new_sps + new_pps + payload, new_sps, new_pps, codec_str
    return payload, new_sps, new_pps, codec_str


# --- RFC 6455 WebSocket minimo (stdlib pura) ---

def ws_compute_accept(client_key: str) -> str:
    raw = (client_key.strip() + WS_GUID).encode("ascii")
    return base64.b64encode(hashlib.sha1(raw).digest()).decode("ascii")


def ws_encode_frame(payload: bytes, opcode: int = 0x2) -> bytes:
    n = len(payload)
    first = 0x80 | (opcode & 0x0F)
    if n < 126:
        return bytes([first, n]) + payload
    if n < 65536:
        return struct.pack("!BBH", first, 126, n) + payload
    return struct.pack("!BBQ", first, 127, n) + payload


def _recv_exact(sock: socket.socket, n: int, prebuf: bytearray | None = None) -> bytes | None:
    """Le exatamente n bytes (drenando prebuf antes do socket). Propaga socket.timeout."""
    buf = bytearray()
    if prebuf:
        take = min(n, len(prebuf))
        if take > 0:
            buf.extend(prebuf[:take])
            del prebuf[:take]
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except socket.timeout:
            raise
        except OSError:
            return None
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def ws_read_frame(
    sock: socket.socket,
    max_len: int = WS_MAX_CLIENT_PAYLOAD,
    prebuf: bytearray | None = None,
) -> tuple[int | None, bytes | None]:
    """Retorna (opcode, payload) ou (None, None) em EOF/erro. Suporta fragmentacao RFC 6455."""
    frag_opcode: int | None = None
    frag_buf = bytearray()
    while True:
        hdr = _recv_exact(sock, 2, prebuf)
        if hdr is None:
            return None, None
        fin = (hdr[0] & 0x80) != 0
        opcode = hdr[0] & 0x0F
        masked = (hdr[1] & 0x80) != 0
        ln = hdr[1] & 0x7F
        if ln == 126:
            ext = _recv_exact(sock, 2, prebuf)
            if ext is None:
                return None, None
            ln = struct.unpack("!H", ext)[0]
        elif ln == 127:
            ext = _recv_exact(sock, 8, prebuf)
            if ext is None:
                return None, None
            ln = struct.unpack("!Q", ext)[0]
        if ln > max_len or len(frag_buf) + ln > max_len:
            return -1, b""  # signal message too big (1009)
        mask_key = _recv_exact(sock, 4, prebuf) if masked else None
        if masked and mask_key is None:
            return None, None
        data = _recv_exact(sock, ln, prebuf) if ln > 0 else b""
        if data is None:
            return None, None
        if mask_key:
            data = bytes(b ^ mask_key[i & 3] for i, b in enumerate(data))
        # Control frames podem vir intercalados entre fragmentos
        if opcode >= 0x8:
            return opcode, data
        if opcode == 0x0:
            if frag_opcode is None:
                return None, None
            frag_buf.extend(data)
            if fin:
                return frag_opcode, bytes(frag_buf)
            continue
        if fin:
            return opcode, data
        frag_opcode = opcode
        frag_buf = bytearray(data)


def _read_exact_stream(stream, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


class MirrorManager:
    """Gerencia sessao unica temporaria, tickets 60s, indicador, bloqueio/UAC, helper H.264 e coexistencia."""

    def __init__(
        self,
        base_dir: Path,
        get_monitors_fn,
        get_virtual_screen_fn=None,
        get_active_scene_fn=None,
        is_sunshine_installed_fn=None,
        is_sunshine_running_fn=None,
        get_recording_status_fn=None,
        desktop_state_fn=None,
        send_mouse_fn=None,
        send_unicode_text_fn=None,
        send_virtual_key_fn=None,
        send_virtual_key_combo_fn=None,
        indicator_overlay=None,
        history_fn=None,
        clock_fn=None,
        max_text_chars: int = 2000,
    ):
        self.base_dir = Path(base_dir).resolve()
        self.helper_path = self.base_dir / "bridge" / "bin" / "ChulapitoMirrorHelper.exe"
        self._get_monitors = get_monitors_fn
        self._get_vscreen = get_virtual_screen_fn or get_virtual_screen_rect
        self._get_scene = get_active_scene_fn or (lambda: "normal")
        self._sunshine_installed = is_sunshine_installed_fn or (lambda: False)
        self._sunshine_running = is_sunshine_running_fn or (lambda: False)
        self._recording_status = get_recording_status_fn or (lambda: {"active": False})
        self._desktop_state_fn = desktop_state_fn or detect_desktop_security_state
        self._history_fn = history_fn
        self._clock = clock_fn or time.monotonic
        self._max_text_chars = max_text_chars
        self._frame_tee_cb = None

        self.input_ctrl = MirrorInputController(
            send_mouse_fn=send_mouse_fn,
            send_unicode_text_fn=send_unicode_text_fn,
            send_virtual_key_fn=send_virtual_key_fn,
            send_virtual_key_combo_fn=send_virtual_key_combo_fn,
            clock_fn=self._clock,
        )
        self.indicator = indicator_overlay or MirrorIndicatorOverlay(
            get_primary_monitor_fn=lambda: next((m for m in (self._get_monitors() or []) if m.get("primary")), (self._get_monitors() or [None])[0])
        )

        self._lock = threading.RLock()
        self._session: dict | None = None
        self._geometry: MirrorGeometry | None = None
        self._quality = AdaptiveQualityController("automatico", clock_fn=self._clock)
        self._tickets: dict[str, dict] = {}
        self._ticket_fails: dict[str, list[float]] = {}
        self._stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None
        self._helper_proc: subprocess.Popen | None = None
        self._helper_stdin_lock = threading.Lock()
        self._active_ws: socket.socket | None = None
        self._ws_send_lock = threading.Lock()
        self._probe_cache: dict | None = None
        self._stats = {"fps": 0.0, "rtt_ms": 0.0, "resolution": "--", "encoder": "aguardando", "frames": 0}
        self._last_desktop_state = "default"
        self._indicator_info = {"visible": False, "excluded_from_capture": False}
        self._sps_cache: bytes | None = None
        self._pps_cache: bytes | None = None
        self._force_jpeg_mode = False
        self._diag = self._new_diag_dict()

    @staticmethod
    def _new_diag_dict() -> dict:
        return {
            "ponte": "ok",
            "ticket": "aguardando",
            "ws_conectado": False,
            "ws_close_code": None,
            "ws_close_reason": None,
            "helper_iniciado": False,
            "captura_ok": False,
            "codificacao": "h264",
            "perfil_h264": None,
            "quadros_enviados": 0,
            "quadros_decodificados_cliente": 0,
            "quadros_descartados_cliente": 0,
            "ttff_ms": None,
            "fallback_ativo": False,
            "ultimo_erro_helper": None,
            "ultimo_erro_amigavel": None,
        }

    def set_frame_tee(self, cb) -> None:
        self._frame_tee_cb = cb

    def get_indicator_hwnd(self) -> int | None:
        try:
            return self.indicator.get_hwnd()
        except Exception:
            return None

    def probe_capabilities(self, force: bool = False) -> dict:
        if self._probe_cache and not force:
            return dict(self._probe_cache)
        if os.environ.get("CHULAPITO_DISABLE_MIRROR") == "1":
            return {"ok": True, "capture": "desativado", "encoder": "indisponivel", "encoder_name": "desativado", "max_fps": 0}
        if os.name == "nt" and self.helper_path.is_file():
            try:
                res = subprocess.run(
                    [str(self.helper_path), "--probe"],
                    capture_output=True,
                    text=True,
                    timeout=6,
                    shell=False,
                    stdin=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                )
                if res.returncode == 0 and (res.stdout or "").strip():
                    data = json.loads(res.stdout.strip().splitlines()[-1])
                    if isinstance(data, dict) and data.get("ok"):
                        self._probe_cache = data
                        return dict(data)
            except Exception:
                pass
        fallback = {
            "ok": True,
            "capture": "gdi",
            "encoder": "jpeg",
            "encoder_name": "JPEG fallback (sem helper compilado)",
            "max_fps": 12,
        }
        self._probe_cache = fallback
        return dict(fallback)

    def _record_session_history(self, event_name: str, ok: bool, summary: str) -> None:
        if callable(self._history_fn):
            try:
                self._history_fn(event_name, ok, summary)
            except Exception:
                pass

    def _issue_ticket_locked(self, session_id: str) -> str:
        now = self._clock()
        self._tickets = {k: v for k, v in self._tickets.items() if not v["used"] and v["expires_at"] > now}
        raw = secrets.token_urlsafe(32)
        self._tickets[_sha256_hex(raw)] = {
            "session_id": session_id,
            "expires_at": now + TICKET_TTL_SEC,
            "used": False,
        }
        return raw

    def consume_ticket(self, raw_ticket: str, session_id: str | None = None, client_key: str = "local") -> tuple[int, bool, str]:
        now = self._clock()
        with self._lock:
            fails = [t for t in self._ticket_fails.get(client_key, []) if now - t < 60.0]
            self._ticket_fails[client_key] = fails
            if len(fails) >= 5:
                return 429, False, "Muitas tentativas. Aguarde um minuto."
            if not self._session:
                fails.append(now)
                return 409, False, "Nenhuma sessao de espelho ativa."
            if self._is_expired_locked(now):
                self._stop_locked(reason="expirado")
                return 401, False, "Sessao do espelho expirada."
            cand = str(raw_ticket or "").strip()
            if not _TICKET_RE.fullmatch(cand):
                fails.append(now)
                return 401, False, "Ticket de transmissao invalido."
            dig = _sha256_hex(cand)
            rec = self._tickets.get(dig)
            if not rec or rec["used"] or now >= rec["expires_at"]:
                fails.append(now)
                return 401, False, "Ticket expirado ou ja utilizado."
            if session_id and rec["session_id"] != session_id:
                fails.append(now)
                return 401, False, "Ticket nao corresponde a sessao ativa."
            # Uso unico imediato
            rec["used"] = True
            self._tickets.pop(dig, None)
            return 200, True, rec["session_id"]

    def issue_fresh_ticket(self) -> tuple[int, dict]:
        with self._lock:
            if not self._session:
                return 409, {"ok": False, "error": "Nenhuma sessão de espelho ativa."}
            if self._is_expired_locked(self._clock()):
                self._stop_locked(reason="expirado")
                return 409, {"ok": False, "error": "A sessão do espelho expirou."}
            t = self._issue_ticket_locked(self._session["id"])
            return 200, {
                "ok": True,
                "session_id": self._session["id"],
                "stream_ticket": t,
                "expires_in_sec": int(TICKET_TTL_SEC),
                "ws_path": "/espelho/ws",
            }

    def _is_expired_locked(self, now: float) -> bool:
        return bool(self._session and now >= self._session["expires_at"])

    def _check_expiry(self) -> bool:
        should_expire = False
        with self._lock:
            if self._session and self._is_expired_locked(self._clock()):
                should_expire = True
        if should_expire:
            self.stop(reason="expirado")
            return True
        return False

    def get_monitors_public(self) -> dict:
        mons = self._get_monitors() or []
        geom_all, _ = resolve_mirror_geometry(mons, "ambos", self._get_vscreen())
        geom_int, _ = resolve_mirror_geometry(mons, "interno", self._get_vscreen())
        has_sec = len(mons) >= 2
        avail = ["interno", "secundario", "ambos"] if has_sec else ["interno"]
        return {
            "disponiveis": avail,
            "tem_secundario": has_sec,
            "quantidade": len(mons),
            "lista": list(geom_all.active_monitors) if geom_all else (list(geom_int.active_monitors) if geom_int else []),
        }

    def get_compact_state(self) -> dict:
        self._check_expiry()
        with self._lock:
            s = self._session
            return {
                "ativo": bool(s),
                "pausado": bool(s["pausado"]) if s else False,
                "monitor": s["monitor"] if s else None,
                "modo": s["modo"] if s else "olhar",
                "audio_ativo": bool(s.get("audio", False)) if s else False,
                "audio_volume": int(s.get("audio_volume", 80)) if s else 80,
                "audio_mudo": bool(s.get("audio_mudo", False)) if s else False,
                "qualidade": self._quality.mode,
                "qualidade_ativa": self._quality.active_tier,
                "desktop_estado": self._last_desktop_state,
                "resolucao": self._stats["resolution"] if s else None,
                "fps": round(self._stats["fps"], 1) if s else 0,
                "fallback_ativo": bool(self._diag.get("fallback_ativo")),
            }

    def get_status(self) -> dict:
        self._check_expiry()
        caps = self.probe_capabilities()
        mons = self.get_monitors_public()
        sun_run = bool(self._sunshine_running())
        sun_inst = bool(self._sunshine_installed())
        desk = self._desktop_state_fn()
        with self._lock:
            s = dict(self._session) if self._session else None
            rem = max(0, int(s["expires_at"] - self._clock())) if s else 0
            return {
                "ok": True,
                "ativo": bool(s),
                "session_id": s["id"] if s else None,
                "pausado": bool(s["pausado"]) if s else False,
                "monitor": s["monitor"] if s else "interno",
                "modo": s["modo"] if s else "olhar",
                "audio_ativo": bool(s.get("audio", False)) if s else False,
                "audio_volume": int(s.get("audio_volume", 80)) if s else 80,
                "audio_mudo": bool(s.get("audio_mudo", False)) if s else False,
                "qualidade": self._quality.mode,
                "qualidade_ativa": self._quality.active_tier,
                "expira_em_seg": rem,
                "monitores": mons,
                "layout": list(self._geometry.active_monitors) if self._geometry else mons["lista"],
                "desktop": desk,
                "sunshine_instalado": sun_inst,
                "sunshine_ativo": sun_run,
                "capacidades": caps,
                "indicador": dict(self._indicator_info),
                "telemetria": dict(self._stats),
                "diagnostico_etapas": dict(self._diag),
            }

    def get_diagnostics_item(self) -> dict:
        self._check_expiry()
        caps = self.probe_capabilities()
        sun_run = bool(self._sunshine_running())
        with self._lock:
            s = self._session
            st_copy = dict(self._stats)
            dg = dict(self._diag)
            q_label = QUALITY_PRESETS[self._quality.active_tier]["label"]
        if s:
            modo_txt = "Modo compatível (JPEG)" if dg.get("fallback_ativo") else f"H.264 ({dg.get('perfil_h264') or 'auto'})"
            txt = (
                f"Ativo agora: {st_copy['resolution']} · {st_copy['fps']:.0f} fps · "
                f"{st_copy['rtt_ms']:.0f} ms · {modo_txt} · {q_label}."
            )
            return {
                "id": "espelho",
                "titulo": "Espelho de tela",
                "status": "ok",
                "explicacao": txt,
                "acao_resolver": "abrir_espelho",
                "acao_rotulo": "Abrir espelho",
            }
        enc_txt = "H.264 do Windows" if caps.get("encoder") in ("hardware", "software") else "Modo compatível de imagem"
        status = "aviso" if sun_run else "ok"
        extra = " Sunshine está ativo em segundo plano; prefira o Moonlight para jogos." if sun_run else ""
        return {
            "id": "espelho",
            "titulo": "Espelho de tela",
            "status": status,
            "explicacao": f"Pronto ({enc_txt} · captura {str(caps.get('capture', 'gdi')).upper()} · até 1080p / 30 fps).{extra}",
            "acao_resolver": "abrir_espelho",
            "acao_rotulo": "Abrir espelho",
        }

    def start(self, payload: dict | None = None, spawn_worker: bool = True) -> tuple[int, dict]:
        data = payload if isinstance(payload, dict) else {}
        extra = set(data.keys()) - {"command", "monitor", "qualidade", "modo", "minutos", "confirmar_sunshine", "audio"}
        if extra:
            return 400, {"ok": False, "error": "Campos nao permitidos ao iniciar espelho."}
        audio_on = data.get("audio", False)
        if not isinstance(audio_on, bool):
            return 400, {"ok": False, "error": "Campo audio invalido."}

        target = normalize_mirror_target(data.get("monitor", "interno"))
        if not target:
            return 400, {"ok": False, "error": "Escolha de monitor invalida."}
        qual = normalize_mirror_quality(data.get("qualidade", "automatico"))
        if not qual:
            return 400, {"ok": False, "error": "Qualidade invalida."}
        modo = normalize_mirror_mode(data.get("modo", "olhar"))
        if not modo:
            return 400, {"ok": False, "error": "Modo invalido."}
        minutos = data.get("minutos", MIRROR_DEFAULT_MINUTES)
        if not isinstance(minutos, int) or isinstance(minutos, bool) or not (MIRROR_MIN_MINUTES <= minutos <= MIRROR_MAX_MINUTES):
            return 400, {"ok": False, "error": f"Duracao da sessao deve ficar entre {MIRROR_MIN_MINUTES} e {MIRROR_MAX_MINUTES} minutos."}
        confirm_sun = data.get("confirmar_sunshine", False)
        if not isinstance(confirm_sun, bool):
            return 400, {"ok": False, "error": "Campo confirmar_sunshine invalido."}

        # Convivencia com Sunshine / Moonlight
        sun_run = bool(self._sunshine_running())
        scene = str(self._get_scene() or "normal")
        warnings: list[str] = []
        if sun_run and scene == "modo_jogo_celular" and not confirm_sun:
            return 409, {
                "ok": False,
                "needs_confirmation": True,
                "conflict": "sunshine",
                "sunshine_running": True,
                "message": "O Sunshine / Moonlight está ativo no modo jogo no celular. Usar o espelho junto pode disputar a captura. Prefira o Moonlight ou confirme para abrir mesmo assim.",
            }
        if sun_run:
            warnings.append("O Sunshine está rodando em segundo plano. Para jogos, prefira o Moonlight para evitar disputa de captura.")
        try:
            if (self._recording_status() or {}).get("active"):
                warnings.append("Há uma gravação de tela em andamento; o espelho pode usar mais recursos do notebook.")
        except Exception:
            pass

        mons = self._get_monitors() or []
        geom, gerr = resolve_mirror_geometry(mons, target, self._get_vscreen())
        if not geom:
            return 400, {"ok": False, "error": gerr or "Monitor solicitado nao disponivel."}

        desk = self._desktop_state_fn()
        with self._lock:
            if self._session and not self._is_expired_locked(self._clock()):
                return 409, {"ok": False, "error": "Já existe uma sessão de espelho ativa. Encerre ou continue a sessão atual."}
            if self._session:
                self._stop_locked(reason="expirado")

            sid = "esp_" + secrets.token_hex(8)
            now = self._clock()
            self._quality.set_mode(qual)
            spec = self._quality.current_spec(geom.capture_rect.width, geom.capture_rect.height)
            self._geometry = geom
            self._last_desktop_state = desk.get("state", "default")
            self._session = {
                "id": sid,
                "monitor": target,
                "modo": modo,
                "audio": bool(audio_on),
                "audio_volume": 80,
                "audio_mudo": False,
                "pausado": False,
                "started_at": now,
                "expires_at": now + (minutos * 60),
                "minutos": minutos,
                "codec": "avc1.42E01F",
            }
            self._stop_event.clear()
            caps = self.probe_capabilities()
            self._stats = {
                "fps": 0.0,
                "rtt_ms": 0.0,
                "resolution": f"{spec['out_w']}x{spec['out_h']}",
                "encoder": caps.get("encoder_name") or caps.get("encoder") or "H.264",
                "frames": 0,
            }
            self._sps_cache = None
            self._pps_cache = None
            self._force_jpeg_mode = False
            self._diag = self._new_diag_dict()
            self._diag["ticket"] = "emitido"
            ticket = self._issue_ticket_locked(sid)
            self._indicator_info = self.indicator.show(modo)

            if spawn_worker and os.environ.get("CHULAPITO_DISABLE_MIRROR") != "1":
                self._worker_thread = threading.Thread(target=self._capture_loop, args=(sid,), name="chulapito-mirror-loop", daemon=True)
                self._worker_thread.start()

        self._record_session_history("espelho_iniciar", True, f"espelho iniciado (monitor: {target}, modo: {modo}, limite: {minutos} min)")
        return 200, {
            "ok": True,
            "session_id": sid,
            "stream_ticket": ticket,
            "ws_path": "/espelho/ws",
            "monitor": target,
            "modo": modo,
            "audio_ativo": bool(audio_on),
            "qualidade": qual,
            "qualidade_ativa": spec["tier"],
            "codec": "avc1.42C01F",
            "resolucao": f"{spec['out_w']}x{spec['out_h']}",
            "layout": list(geom.active_monitors),
            "capture_rect": geom.capture_rect.to_dict(),
            "desktop": desk,
            "indicador": dict(self._indicator_info),
            "warnings": warnings,
            "expira_em_seg": minutos * 60,
            "message": "Espelho iniciado com sucesso! Ele abriu em modo Somente olhar." if modo == "olhar" else "Espelho iniciado em modo Controlar.",
        }

    def toggle_audio(self, payload: dict | None = None) -> tuple[int, dict]:
        data = payload if isinstance(payload, dict) else {}
        extra = set(data.keys()) - {"command", "ativo", "mudo", "volume"}
        if extra:
            return 400, {"ok": False, "error": "Campos nao permitidos para audio do espelho."}
        with self._lock:
            if not self._session:
                return 409, {"ok": False, "error": "Inicie o espelho antes de ativar o audio do notebook."}
            if "ativo" in data:
                if not isinstance(data["ativo"], bool):
                    return 400, {"ok": False, "error": "Campo ativo invalido."}
                self._session["audio"] = data["ativo"]
                self._send_helper_cmd({"cmd": "audio", "enabled": data["ativo"]})
            if "mudo" in data:
                if not isinstance(data["mudo"], bool):
                    return 400, {"ok": False, "error": "Campo mudo invalido."}
                self._session["audio_mudo"] = data["mudo"]
            if "volume" in data:
                vol = data["volume"]
                if not isinstance(vol, int) or isinstance(vol, bool) or not (0 <= vol <= 100):
                    return 400, {"ok": False, "error": "Volume do audio do espelho deve ficar entre 0 e 100."}
                self._session["audio_volume"] = vol
            s = dict(self._session)
        return 200, {
            "ok": True,
            "audio_ativo": bool(s["audio"]),
            "audio_mudo": bool(s["audio_mudo"]),
            "audio_volume": int(s["audio_volume"]),
            "message": "Áudio do PC ativado no espelho." if s["audio"] else "Áudio do espelho desligado.",
        }

    def configure(self, payload: dict | None = None) -> tuple[int, dict]:
        data = payload if isinstance(payload, dict) else {}
        extra = set(data.keys()) - {"command", "monitor", "modo", "qualidade", "audio"}
        if extra:
            return 400, {"ok": False, "error": "Campos nao permitidos."}

        with self._lock:
            if not self._session:
                return 409, {"ok": False, "error": "Nenhuma sessão de espelho ativa."}
            if self._is_expired_locked(self._clock()):
                self._stop_locked(reason="expirado")
                return 409, {"ok": False, "error": "A sessão do espelho expirou."}

            if "modo" in data:
                new_m = normalize_mirror_mode(data["modo"])
                if not new_m:
                    return 400, {"ok": False, "error": "Modo invalido."}
                if self._session["modo"] == "controlar" and new_m == "olhar":
                    self.input_ctrl.release_all_buttons()
                self._session["modo"] = new_m
                self.indicator.update_mode(new_m)

            if "qualidade" in data:
                new_q = normalize_mirror_quality(data["qualidade"])
                if not new_q:
                    return 400, {"ok": False, "error": "Qualidade invalida."}
                self._quality.set_mode(new_q)
                if self._geometry:
                    spec = self._quality.current_spec(self._geometry.capture_rect.width, self._geometry.capture_rect.height)
                    self._send_helper_cmd({"cmd": "config", "w": spec["out_w"], "h": spec["out_h"], "fps": spec["fps"], "bitrate": spec["bitrate"]})
                    self._stats["resolution"] = f"{spec['out_w']}x{spec['out_h']}"

            if "audio" in data:
                if not isinstance(data["audio"], bool):
                    return 400, {"ok": False, "error": "Campo audio invalido."}
                self._session["audio"] = data["audio"]
                self._send_helper_cmd({"cmd": "audio", "enabled": data["audio"]})

            restart_helper = False
            if "monitor" in data:
                new_t = normalize_mirror_target(data["monitor"])
                if not new_t:
                    return 400, {"ok": False, "error": "Escolha de monitor invalida."}
                geom, gerr = resolve_mirror_geometry(self._get_monitors() or [], new_t, self._get_vscreen())
                if not geom:
                    return 400, {"ok": False, "error": gerr or "Monitor nao disponivel."}
                self.input_ctrl.release_all_buttons()
                self._session["monitor"] = new_t
                self._geometry = geom
                restart_helper = True

            if restart_helper:
                self._terminate_helper_locked()

            return 200, {
                "ok": True,
                "monitor": self._session["monitor"],
                "modo": self._session["modo"],
                "qualidade": self._quality.mode,
                "qualidade_ativa": self._quality.active_tier,
                "layout": list(self._geometry.active_monitors) if self._geometry else [],
                "message": "Configuração do espelho atualizada.",
            }

    def set_paused(self, paused: bool) -> tuple[int, dict]:
        with self._lock:
            if not self._session:
                return 409, {"ok": False, "error": "Nenhuma sessão de espelho ativa."}
            self._session["pausado"] = bool(paused)
            if paused:
                self.input_ctrl.release_all_buttons()
                self._send_helper_cmd({"cmd": "pause"})
            else:
                self._send_helper_cmd({"cmd": "resume"})
            return 200, {"ok": True, "pausado": bool(paused), "message": "Espelho pausado." if paused else "Espelho retomado."}

    def handle_input(self, action: str, payload: dict | None = None) -> tuple[int, dict]:
        self._check_expiry()
        with self._lock:
            s = self._session
            geom = self._geometry
            if not s or not geom:
                return 409, {"ok": False, "error": "Nenhuma sessão de espelho ativa."}
            if s["pausado"]:
                return 403, {"ok": False, "error": "O espelho está pausado."}
            if s["modo"] != "controlar":
                return 403, {"ok": False, "error": "Modo somente olhar ativo. Toque em Controlar para interagir."}

        desk = self._desktop_state_fn()
        if not desk.get("capturable", True):
            self.input_ctrl.release_all_buttons()
            return 403, {"ok": False, "error": desk.get("message") or "Tela protegida do Windows ativa."}

        ok, err, clean = validate_mirror_input_payload(action, payload or {}, max_text_chars=self._max_text_chars)
        if not ok:
            return 400, {"ok": False, "error": err}

        if action == "move":
            return 200, self.input_ctrl.move_norm(geom, clean["x"], clean["y"])
        if action == "click":
            return 200, self.input_ctrl.click_norm(geom, clean["x"], clean["y"], button=clean["botao"], double=clean["duplo"])
        if action == "drag":
            return 200, self.input_ctrl.drag_norm(geom, clean["fase"], button=clean["botao"], nx=clean.get("x"), ny=clean.get("y"))
        if action == "scroll":
            return 200, self.input_ctrl.scroll(geom, dy=clean["dy"], dx=clean["dx"], nx=clean.get("x"), ny=clean.get("y"))
        if action == "text":
            return 200, self.input_ctrl.type_text(clean["texto"], enviar_enter=clean["enviar_enter"])
        if action == "key":
            return 200, self.input_ctrl.send_key_seq(clean["vks"])
        return 400, {"ok": False, "error": "Ação de controle não suportada."}

    def record_telemetry(
        self,
        rtt_ms: float = 0.0,
        decode_queue: int = 0,
        dropped: int = 0,
        decoded: int = 0,
        ttff_ms: float | None = None,
        codec_used: str | None = None,
        decoder_error: str | None = None,
    ) -> None:
        with self._lock:
            if not self._session:
                return
            self._stats["rtt_ms"] = float(max(0.0, min(10000.0, rtt_ms)))
            if decoded > 0:
                self._diag["quadros_decodificados_cliente"] = int(max(0, min(10_000_000, decoded)))
            if dropped > 0:
                self._diag["quadros_descartados_cliente"] = int(self._diag.get("quadros_descartados_cliente", 0)) + int(min(1000, dropped))
            if ttff_ms is not None and self._diag.get("ttff_ms") is None:
                try:
                    val = float(ttff_ms)
                    if 0 <= val <= 120000:
                        self._diag["ttff_ms"] = round(val, 1)
                except Exception:
                    pass
            if codec_used in ("h264", "jpeg"):
                self._diag["codificacao"] = codec_used
                if codec_used == "jpeg":
                    self._diag["fallback_ativo"] = True
            if decoder_error:
                clean_err = re.sub(r"[\r\n\t]+", " ", str(decoder_error))[:120].strip()
                if clean_err:
                    self._diag["ultimo_erro_amigavel"] = clean_err
            changed = self._quality.record_telemetry(rtt_ms=self._stats["rtt_ms"], decode_queue=int(decode_queue), dropped=int(dropped))
            if changed and self._geometry:
                spec = self._quality.current_spec(self._geometry.capture_rect.width, self._geometry.capture_rect.height)
                self._send_helper_cmd({"cmd": "config", "w": spec["out_w"], "h": spec["out_h"], "fps": spec["fps"], "bitrate": spec["bitrate"]})
                self._stats["resolution"] = f"{spec['out_w']}x{spec['out_h']}"
                self._send_ws_json({"type": "quality", "tier": spec["tier"], "resolution": self._stats["resolution"], "fps": spec["fps"]})

    def switch_to_jpeg_fallback(self, reason: str = "incompatibilidade") -> dict:
        clean_reason = re.sub(r"[\r\n\t]+", " ", str(reason or "incompatibilidade"))[:80].strip()
        with self._lock:
            if not self._session:
                return {"ok": False, "error": "Sessão encerrada."}
            self._force_jpeg_mode = True
            self._diag["codificacao"] = "jpeg"
            self._diag["fallback_ativo"] = True
            self._diag["ultimo_erro_amigavel"] = "Modo compatível ativado automaticamente para este aparelho."
            self._stats["encoder"] = "JPEG compatível"
            proc = self._helper_proc
        if proc and proc.poll() is None and proc.stdin:
            self._send_helper_cmd({"cmd": "mode", "value": "jpeg"})
        self._send_ws_json({
            "type": "codec",
            "codec": "jpeg",
            "reason": clean_reason,
            "message": "Modo compatível ativado automaticamente para este aparelho.",
        })
        return {"ok": True, "codec": "jpeg"}

    def _send_helper_cmd(self, obj: dict) -> None:
        proc = self._helper_proc
        if not proc or proc.poll() is not None or not proc.stdin:
            return
        line = (json.dumps(obj) + "\n").encode("utf-8")
        with self._helper_stdin_lock:
            try:
                proc.stdin.write(line)
                proc.stdin.flush()
            except Exception:
                pass

    def _terminate_helper_locked(self) -> None:
        proc = self._helper_proc
        self._helper_proc = None
        if not proc:
            return
        try:
            if proc.poll() is None and proc.stdin:
                proc.stdin.write(b'{"cmd":"stop"}\n')
                proc.stdin.flush()
        except Exception:
            pass
        try:
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _stop_locked(self, reason: str = "manual") -> dict:
        s = self._session
        self._session = None
        self._tickets.clear()
        self._stop_event.set()
        self.input_ctrl.release_all_buttons()
        self._terminate_helper_locked()
        ws = self._active_ws
        self._active_ws = None
        if ws is not None:
            try:
                ws.sendall(ws_encode_frame(struct.pack("!H", 1000) + reason.encode("utf-8")[:40], opcode=0x8))
            except Exception:
                pass
            try:
                ws.close()
            except Exception:
                pass
        try:
            self.indicator.hide()
            self._indicator_info = {"visible": False, "excluded_from_capture": self.indicator.is_excluded()}
        except Exception:
            pass
        if s:
            dur_s = max(0, int(self._clock() - s["started_at"]))
            self._record_session_history(
                "espelho_parar",
                True,
                f"espelho encerrado (monitor: {s['monitor']}, duracao: {dur_s}s, motivo: {reason})",
            )
            return {"ok": True, "stopped": True, "duracao_seg": dur_s, "motivo": reason}
        return {"ok": True, "stopped": False, "motivo": reason}

    def stop(self, reason: str = "manual") -> tuple[int, dict]:
        with self._lock:
            res = self._stop_locked(reason=reason)
            wt = self._worker_thread
            self._worker_thread = None
        if wt and wt.is_alive() and threading.current_thread() is not wt:
            wt.join(timeout=2.0)
        res["message"] = "Espelho encerrado e recursos liberados." if res.get("stopped") else "O espelho já estava parado."
        return 200, res

    def shutdown(self) -> None:
        self.stop(reason="servidor_encerrado")
        try:
            self.indicator.stop()
        except Exception:
            pass

    def _send_ws_json(self, obj: dict) -> bool:
        ws = self._active_ws
        if ws is None:
            return False
        data = ws_encode_frame(json.dumps(obj, ensure_ascii=False).encode("utf-8"), opcode=0x1)
        with self._ws_send_lock:
            try:
                ws.sendall(data)
                return True
            except Exception:
                return False

    def _send_ws_binary(self, data: bytes) -> bool:
        ws = self._active_ws
        if ws is None:
            return False
        frame = ws_encode_frame(data, opcode=0x2)
        t0 = self._clock()
        with self._ws_send_lock:
            try:
                ws.sendall(frame)
            except Exception:
                return False
        dt = self._clock() - t0
        if dt > 0.12:
            with self._lock:
                if self._session and self._geometry:
                    changed = self._quality.record_telemetry(rtt_ms=max(self._stats["rtt_ms"], dt * 1000.0), send_backpressure=True)
                    if changed:
                        spec = self._quality.current_spec(self._geometry.capture_rect.width, self._geometry.capture_rect.height)
                        self._send_helper_cmd({"cmd": "config", "w": spec["out_w"], "h": spec["out_h"], "fps": spec["fps"], "bitrate": spec["bitrate"]})
                        self._stats["resolution"] = f"{spec['out_w']}x{spec['out_h']}"
        return True

    def _capture_loop(self, session_id: str) -> None:
        fps_count = 0
        fps_t0 = self._clock()
        last_desk_check = 0.0
        while not self._stop_event.is_set():
            now = self._clock()
            if self._check_expiry():
                break
            self.input_ctrl.check_drag_watchdog()

            with self._lock:
                s = self._session
                geom = self._geometry
                if not s or s["id"] != session_id or not geom:
                    break
                paused = s["pausado"]
                spec = self._quality.current_spec(geom.capture_rect.width, geom.capture_rect.height)

            if paused:
                self._stop_event.wait(0.15)
                continue

            if now - last_desk_check >= 0.25:
                last_desk_check = now
                desk = self._desktop_state_fn()
                dstate = desk.get("state", "default")
                if dstate != self._last_desktop_state:
                    self._last_desktop_state = dstate
                    if not desk.get("capturable", True):
                        self.input_ctrl.release_all_buttons()
                        self._send_helper_cmd({"cmd": "pause"})
                        self._send_ws_json({"type": "status", "state": dstate, "message": desk.get("message") or "Tela protegida."})
                    else:
                        self._send_helper_cmd({"cmd": "resume"})
                        self._send_ws_json({"type": "status", "state": "active", "message": "Espelho retomado."})
                if not desk.get("capturable", True):
                    self._stop_event.wait(0.35)
                    continue

            if os.name == "nt" and self.helper_path.is_file():
                cr = geom.capture_rect
                cmd = [
                    str(self.helper_path),
                    "--rect", f"{cr.left},{cr.top},{cr.width},{cr.height}",
                    "--out-w", str(spec["out_w"]),
                    "--out-h", str(spec["out_h"]),
                    "--fps", str(spec["fps"]),
                    "--bitrate", str(spec["bitrate"]),
                    "--parent-pid", str(os.getpid()),
                ]
                if self._force_jpeg_mode:
                    cmd.extend(["--mode", "jpeg"])
                if s.get("audio"):
                    cmd.append("--audio")
                helper_ok_frame = False
                try:
                    proc = subprocess.Popen(
                        cmd,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        shell=False,
                        creationflags=CREATE_NO_WINDOW,
                    )
                    with self._lock:
                        if self._stop_event.is_set() or not self._session or self._session["id"] != session_id:
                            proc.terminate()
                            break
                        self._helper_proc = proc
                        self._diag["helper_iniciado"] = True
                    while not self._stop_event.is_set():
                        if self._check_expiry():
                            break
                        self.input_ctrl.check_drag_watchdog()
                        hdr = _read_exact_stream(proc.stdout, FRAME_HEADER_LEN)
                        if hdr is None or hdr[:2] not in (FRAME_HEADER_MAGIC, AUDIO_HEADER_MAGIC):
                            break
                        is_audio = hdr[:2] == AUDIO_HEADER_MAGIC
                        plen = struct.unpack("!I", hdr[20:24])[0]
                        if plen > (MAX_AUDIO_PAYLOAD if is_audio else 8 * 1024 * 1024):
                            break
                        payload = _read_exact_stream(proc.stdout, plen)
                        if payload is None:
                            break
                        if is_audio:
                            with self._lock:
                                send_a = bool(self._session and self._session.get("audio") and not self._session.get("audio_mudo"))
                            if send_a and self._active_ws is not None:
                                self._send_ws_binary(hdr + payload)
                            continue
                        helper_ok_frame = True
                        codec_id = hdr[2]
                        flags = hdr[3]
                        if codec_id == 1:
                            if flags & 1:
                                payload, self._sps_cache, self._pps_cache, cstr = ensure_sps_pps_on_keyframe(payload, self._sps_cache, self._pps_cache)
                                if cstr:
                                    self._diag["perfil_h264"] = cstr
                                hdr = hdr[:20] + struct.pack("!I", len(payload))
                            else:
                                _, _, cstr = extract_sps_pps_from_annexb(payload)
                                if cstr:
                                    self._diag["perfil_h264"] = cstr
                        with self._lock:
                            self._diag["captura_ok"] = True
                            self._diag["codificacao"] = "jpeg" if codec_id == 2 else "h264"
                            if codec_id == 2:
                                self._diag["fallback_ativo"] = True
                        if self._active_ws is not None:
                            if self._send_ws_binary(hdr + payload):
                                self._diag["quadros_enviados"] += 1
                        tee = self._frame_tee_cb
                        if callable(tee):
                            try:
                                ts_us = struct.unpack("!Q", hdr[8:16])[0]
                                fw, fh = struct.unpack("!HH", hdr[16:20])
                                tee(ts_us, bool(flags & 1), codec_id, fw, fh, payload)
                            except Exception:
                                pass
                        fps_count += 1
                        self._stats["frames"] += 1
                        t_now = self._clock()
                        if t_now - fps_t0 >= 1.0:
                            self._stats["fps"] = fps_count / (t_now - fps_t0)
                            fps_count = 0
                            fps_t0 = t_now
                        if t_now - last_desk_check >= 0.35:
                            last_desk_check = t_now
                            desk = self._desktop_state_fn()
                            dstate = desk.get("state", "default")
                            if dstate != self._last_desktop_state:
                                self._last_desktop_state = dstate
                                if not desk.get("capturable", True):
                                    self.input_ctrl.release_all_buttons()
                                    self._send_helper_cmd({"cmd": "pause"})
                                    self._send_ws_json({"type": "status", "state": dstate, "message": desk.get("message") or "Tela protegida."})
                                else:
                                    self._send_helper_cmd({"cmd": "resume"})
                                    self._send_ws_json({"type": "status", "state": "active", "message": "Espelho retomado."})
                except Exception as exc:
                    self._diag["ultimo_erro_helper"] = exc.__class__.__name__
                finally:
                    with self._lock:
                        p_ref = self._helper_proc
                        if p_ref is not None:
                            self._terminate_helper_locked()
                            try:
                                if p_ref.stderr:
                                    err_txt = p_ref.stderr.read(256).decode("utf-8", errors="ignore").strip()
                                    if err_txt:
                                        self._diag["ultimo_erro_helper"] = err_txt[:120]
                            except Exception:
                                pass
                if not helper_ok_frame and not self._stop_event.is_set():
                    self._stop_event.wait(0.5)
            else:
                self._stop_event.wait(0.25)

    def serve_websocket(self, sock: socket.socket, client_key: str = "local", prebuf: bytearray | None = None) -> None:
        """Executa sessao WebSocket apos upgrade 101: exige 1o frame JSON auth em 5s."""
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            sock.settimeout(5.0)
        except Exception:
            pass

        # 1) Exige frame auth em ate 5s (nunca aceita token em URL!)
        try:
            op, raw = ws_read_frame(sock, max_len=1024, prebuf=prebuf)
        except socket.timeout:
            op, raw = None, None
        if op != 0x1 or not raw:
            with self._lock:
                self._diag["ticket"] = "ausente"
                self._diag["ws_close_code"] = 1008
                self._diag["ws_close_reason"] = "auth_timeout"
            try:
                sock.close()
            except Exception:
                pass
            return
        try:
            auth_msg = json.loads(raw.decode("utf-8"))
        except Exception:
            try:
                sock.close()
            except Exception:
                pass
            return
        if not isinstance(auth_msg, dict) or auth_msg.get("type") != "auth":
            with self._lock:
                self._diag["ticket"] = "invalido"
                self._diag["ws_close_code"] = 1008
                self._diag["ws_close_reason"] = "auth_required"
            try:
                sock.sendall(ws_encode_frame(struct.pack("!H", 1008) + b"auth_required", opcode=0x8))
                sock.close()
            except Exception:
                pass
            return
        st, ok, res = self.consume_ticket(auth_msg.get("ticket", ""), auth_msg.get("session_id"), client_key=client_key)
        if not ok:
            with self._lock:
                self._diag["ticket"] = "recusado"
                self._diag["ws_close_code"] = 1008
                self._diag["ws_close_reason"] = res[:40]
                self._diag["ultimo_erro_amigavel"] = res
            try:
                sock.sendall(ws_encode_frame(struct.pack("!H", 1008) + res.encode("utf-8")[:40], opcode=0x8))
                sock.close()
            except Exception:
                pass
            return

        with self._lock:
            old_ws = self._active_ws
            self._active_ws = sock
            self._diag["ticket"] = "ok"
            self._diag["ws_conectado"] = True
            self._diag["ws_close_code"] = None
            self._diag["ws_close_reason"] = None
            if old_ws is not None and old_ws is not sock:
                try:
                    old_ws.close()
                except Exception:
                    pass
        try:
            sock.settimeout(20.0)
        except Exception:
            pass
        self._send_ws_json({"type": "ready", "session_id": res, "state": self._last_desktop_state, "fallback_ativo": bool(self._diag.get("fallback_ativo"))})
        self._send_helper_cmd({"cmd": "force_idr"})

        close_code = 1000
        close_reason = "fechado"
        idle_timeouts = 0
        try:
            while not self._stop_event.is_set():
                if self._check_expiry():
                    close_code = 4001
                    close_reason = "sessao_expirada"
                    break
                try:
                    op, data = ws_read_frame(sock, max_len=WS_MAX_CLIENT_PAYLOAD, prebuf=prebuf)
                    idle_timeouts = 0
                except socket.timeout:
                    idle_timeouts += 1
                    if idle_timeouts >= 2:
                        close_code = 1006
                        close_reason = "timeout"
                        break
                    with self._ws_send_lock:
                        try:
                            sock.sendall(ws_encode_frame(b"chu", opcode=0x9))
                        except Exception:
                            close_code = 1006
                            close_reason = "ping_failed"
                            break
                    continue
                if op is None:
                    close_code = 1006
                    close_reason = "eof"
                    break
                if op == -1:
                    close_code = 1009
                    close_reason = "too_big"
                    sock.sendall(ws_encode_frame(struct.pack("!H", 1009) + b"too_big", opcode=0x8))
                    break
                if op == 0x8:  # Close
                    if data and len(data) >= 2:
                        close_code = struct.unpack("!H", data[:2])[0]
                        close_reason = data[2:].decode("utf-8", errors="ignore")[:40] or "client_close"
                    break
                if op == 0x9:  # Ping
                    with self._ws_send_lock:
                        sock.sendall(ws_encode_frame(data or b"", opcode=0xA))
                    continue
                if op == 0xA:  # Pong
                    continue
                if op != 0x1 or not data:
                    continue
                try:
                    msg = json.loads(data.decode("utf-8"))
                except Exception:
                    continue
                if not isinstance(msg, dict):
                    continue
                mtype = str(msg.get("type") or "").strip().lower()
                if mtype == "ping":
                    self._send_ws_json({"type": "pong", "t": msg.get("t")})
                elif mtype == "force_idr":
                    self._send_helper_cmd({"cmd": "force_idr"})
                elif mtype == "fallback_jpeg":
                    self.switch_to_jpeg_fallback(str(msg.get("reason") or "decoder_error"))
                elif mtype == "audio":
                    if isinstance(msg.get("enabled"), bool):
                        self.toggle_audio({"ativo": msg["enabled"]})
                elif mtype == "telemetry":
                    self.record_telemetry(
                        rtt_ms=float(msg.get("rtt_ms") or 0.0),
                        decode_queue=int(msg.get("decode_queue") or 0),
                        dropped=int(msg.get("dropped") or 0),
                        decoded=int(msg.get("decoded") or 0),
                        ttff_ms=msg.get("ttff_ms"),
                        codec_used=str(msg.get("codec_used") or "") or None,
                        decoder_error=str(msg.get("decoder_error") or "") or None,
                    )
                elif mtype in ("move", "click", "drag", "scroll", "text", "key"):
                    st_i, res_i = self.handle_input(mtype, msg)
                    if st_i >= 400:
                        self._send_ws_json({"type": "input_error", "action": mtype, "error": res_i.get("error") or "Ação recusada."})
        except Exception:
            close_code = 1011
            close_reason = "ws_error"
        finally:
            self.input_ctrl.release_all_buttons()
            with self._lock:
                if self._active_ws is sock:
                    self._active_ws = None
                    self._diag["ws_conectado"] = False
                    self._diag["ws_close_code"] = close_code
                    self._diag["ws_close_reason"] = close_reason
            try:
                sock.close()
            except Exception:
                pass
