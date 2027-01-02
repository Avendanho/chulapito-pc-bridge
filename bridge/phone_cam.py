"""Ponte opcional de camera e microfone do celular (sem driver kernel nao assinado).

Entrega transparente:
- Navegador do celular envia JPEG (PC) e audio opcional (PA) via WebSocket /phonecam/ws
  autenticado por ticket de uso unico (60s) no 1o frame JSON.
- Servidor entrega feed MJPEG e pagina de previa SOMENTE em 127.0.0.1 (localhost)
  com chave efemera da sessao, compativel com OBS Virtual Camera (opcional).
- Indicador visivel no PC e encerramento imediato com TTL e liberacao total de recursos.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import socket
import struct
import threading
import time

from mirror_stream import WS_MAX_CLIENT_PAYLOAD, ws_encode_frame, ws_read_frame

TICKET_TTL_SEC = 60.0
MIN_TTL_MIN = 5
MAX_TTL_MIN = 60
PRESETS = {
    "480p": {"w": 640, "h": 480, "fps": 15, "label": "Leve (480p)"},
    "720p": {"w": 1280, "h": 720, "fps": 24, "label": "Equilibrado (720p)"},
    "1080p": {"w": 1920, "h": 1080, "fps": 30, "label": "Nítido (1080p)"},
}


def _sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


class PhoneCamManager:
    def __init__(self, indicator_overlay=None, clock_fn=None):
        self.indicator = indicator_overlay
        self._clock = clock_fn or time.monotonic
        self._lock = threading.RLock()
        self._active = False
        self._session_id: str | None = None
        self._tipo = "webcam"
        self._preset = "720p"
        self._mic_enabled = False
        self._expires_at = 0.0
        self._ticket_digest: str | None = None
        self._ticket_exp = 0.0
        self._feed_key: str | None = None
        self._last_jpeg: bytes | None = None
        self._last_frame_at = 0.0
        self._frames = 0
        self._ws: socket.socket | None = None
        self._frame_cond = threading.Condition()

    def _check_expiry(self) -> bool:
        expired = False
        with self._lock:
            if self._active and self._clock() >= self._expires_at:
                expired = True
        if expired:
            self.stop(reason="expirado")
            return True
        return False

    def get_status(self, port: int = 8765) -> dict:
        self._check_expiry()
        with self._lock:
            rem = max(0, int(self._expires_at - self._clock())) if self._active else 0
            local_url = f"http://127.0.0.1:{int(port)}/phonecam/feed.mjpeg?k={self._feed_key}" if (self._active and self._feed_key) else None
            return {
                "ok": True,
                "ativo": self._active,
                "tipo": self._tipo,
                "qualidade": self._preset,
                "mic_ativo": self._mic_enabled,
                "quadros": self._frames,
                "expira_em_seg": rem,
                "obs_feed_local_url": local_url,
                "nota_windows": (
                    "O Windows exige driver assinado para criar uma webcam virtual nativa do sistema. "
                    "Use a prévia local ou adicione o link local acima como Browser/Media Source no OBS Virtual Camera (opcional)."
                ),
            }

    def start(self, payload: dict | None = None, port: int = 8765) -> tuple[int, dict]:
        data = payload if isinstance(payload, dict) else {}
        extra = set(data.keys()) - {"command", "tipo", "qualidade", "mic", "minutos", "confirmado"}
        if extra:
            return 400, {"ok": False, "error": "Campos nao permitidos."}
        if data.get("confirmado") is not True:
            return 400, {"ok": False, "error": "A camera/microfone do celular so inicia com confirmacao explicita."}
        tipo = str(data.get("tipo", "webcam")).strip().lower()
        if tipo not in ("webcam", "mic", "ambos"):
            return 400, {"ok": False, "error": "Tipo invalido (use webcam, mic ou ambos)."}
        preset = str(data.get("qualidade", "720p")).strip().lower()
        if preset not in PRESETS:
            return 400, {"ok": False, "error": "Qualidade invalida (use 480p, 720p ou 1080p)."}
        mic = data.get("mic", tipo in ("mic", "ambos"))
        if not isinstance(mic, bool):
            return 400, {"ok": False, "error": "Campo mic invalido."}
        mins = data.get("minutos", 15)
        if not isinstance(mins, int) or isinstance(mins, bool) or not (MIN_TTL_MIN <= mins <= MAX_TTL_MIN):
            return 400, {"ok": False, "error": f"Duracao deve ficar entre {MIN_TTL_MIN} e {MAX_TTL_MIN} minutos."}

        raw_ticket = secrets.token_urlsafe(32)
        feed_key = secrets.token_urlsafe(24)
        sid = "pcam_" + secrets.token_hex(6)
        with self._lock:
            self._stop_locked(reason="reiniciado")
            self._active = True
            self._session_id = sid
            self._tipo = tipo
            self._preset = preset
            self._mic_enabled = bool(mic)
            self._expires_at = self._clock() + (mins * 60)
            self._ticket_digest = _sha256_hex(raw_ticket)
            self._ticket_exp = self._clock() + TICKET_TTL_SEC
            self._feed_key = feed_key
            self._frames = 0
            self._last_jpeg = None

        if self.indicator:
            try:
                self.indicator.show("webcam")
            except Exception:
                pass

        return 200, {
            "ok": True,
            "session_id": sid,
            "stream_ticket": raw_ticket,
            "ws_path": "/phonecam/ws",
            "feed_local_url": f"http://127.0.0.1:{int(port)}/phonecam/feed.mjpeg?k={feed_key}",
            "preview_local_url": f"http://127.0.0.1:{int(port)}/phonecam/local-preview?k={feed_key}",
            "qualidade": PRESETS[preset],
            "mic_ativo": bool(mic),
            "expira_em_seg": mins * 60,
            "message": "Câmera/mic do celular pronto. Indicador ativo no notebook.",
        }

    def consume_ticket(self, raw_ticket: str) -> tuple[bool, str]:
        with self._lock:
            if not self._active or not self._ticket_digest:
                return False, "nenhuma_sessao"
            if self._clock() >= self._ticket_exp:
                self._ticket_digest = None
                return False, "ticket_expirado"
            dig = _sha256_hex(str(raw_ticket or "").strip())
            import hmac
            if not hmac.compare_digest(dig, self._ticket_digest):
                return False, "ticket_invalido"
            self._ticket_digest = None  # uso unico
            return True, self._session_id or ""

    def validate_feed_key(self, raw_key: str) -> bool:
        if self._check_expiry():
            return False
        import hmac
        with self._lock:
            if not self._active or not self._feed_key:
                return False
            return hmac.compare_digest(str(raw_key or ""), self._feed_key)

    def push_jpeg_frame(self, jpeg_bytes: bytes) -> None:
        if not jpeg_bytes or jpeg_bytes[:3] != b"\xff\xd8\xff":
            return
        with self._frame_cond:
            self._last_jpeg = jpeg_bytes
            self._last_frame_at = self._clock()
            self._frames += 1
            self._frame_cond.notify_all()

    def get_latest_jpeg(self, wait_timeout: float = 1.0) -> bytes | None:
        with self._frame_cond:
            if self._last_jpeg is None:
                self._frame_cond.wait(timeout=wait_timeout)
            return self._last_jpeg

    def _stop_locked(self, reason: str = "manual") -> bool:
        was = self._active
        self._active = False
        self._session_id = None
        self._ticket_digest = None
        self._feed_key = None
        self._last_jpeg = None
        self._mic_enabled = False
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                ws.sendall(ws_encode_frame(struct.pack("!H", 1000) + reason.encode("utf-8")[:32], opcode=0x8))
            except Exception:
                pass
            try:
                ws.close()
            except Exception:
                pass
        with self._frame_cond:
            self._frame_cond.notify_all()
        if self.indicator:
            try:
                self.indicator.hide()
            except Exception:
                pass
        return was

    def stop(self, reason: str = "manual") -> tuple[int, dict]:
        with self._lock:
            was = self._stop_locked(reason=reason)
        return 200, {
            "ok": True,
            "stopped": was,
            "motivo": reason,
            "message": "Câmera e microfone do celular encerrados." if was else "Câmera do celular já estava desligada.",
        }

    def serve_websocket(self, sock: socket.socket) -> None:
        try:
            sock.settimeout(5.0)
            op, raw = ws_read_frame(sock, max_len=1024)
            if op != 0x1 or not raw:
                sock.close()
                return
            msg = json.loads(raw.decode("utf-8"))
            if not isinstance(msg, dict) or msg.get("type") != "auth":
                sock.close()
                return
            ok, sid = self.consume_ticket(msg.get("ticket", ""))
            if not ok:
                sock.sendall(ws_encode_frame(struct.pack("!H", 1008) + b"auth_failed", opcode=0x8))
                sock.close()
                return
            with self._lock:
                self._ws = sock
            sock.settimeout(15.0)
            sock.sendall(ws_encode_frame(json.dumps({"type": "ready", "session_id": sid}).encode("utf-8"), opcode=0x1))
            while True:
                if self._check_expiry():
                    break
                op, data = ws_read_frame(sock, max_len=1024 * 1024)
                if op is None or op == -1 or op == 0x8:
                    break
                if op == 0x2 and data and data[:2] == b"PC":
                    self.push_jpeg_frame(data[2:])
                elif op == 0x9:
                    sock.sendall(ws_encode_frame(data or b"", opcode=0xA))
        except Exception:
            pass
        finally:
            self.stop(reason="ws_desconectado")
