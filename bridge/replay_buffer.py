"""Buffer circular H.264 em RAM para clipe instantaneo (30s ou 60s).

Zero ffmpeg, zero gravacao continua em disco, limite rigido de 48 MB RAM,
indicador visivel excluido da captura e limpeza imediata ao encerrar/expirar.
"""

from __future__ import annotations

import collections
import os
import struct
import subprocess
import threading
import time
from pathlib import Path

from mp4_muxer import mux_h264_to_mp4

MAX_RING_BYTES = 48 * 1024 * 1024
ALLOWED_CLIP_SECONDS = frozenset({30, 60})
MIN_TTL_MIN = 5
MAX_TTL_MIN = 60
DEFAULT_TTL_MIN = 30
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FRAME_HEADER_MAGIC = b"CM"
FRAME_HEADER_LEN = 24


def _read_exact(stream, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


class ReplayBufferManager:
    def __init__(
        self,
        base_dir: Path,
        capture_manager,
        get_monitors_fn,
        indicator_overlay=None,
        sensitive_check_fn=None,
        clock_fn=None,
    ):
        self.base_dir = Path(base_dir).resolve()
        self.helper_path = self.base_dir / "bridge" / "bin" / "ChulapitoMirrorHelper.exe"
        self.capture_manager = capture_manager
        self._get_monitors = get_monitors_fn
        self.indicator = indicator_overlay
        self._sensitive_check = sensitive_check_fn
        self._clock = clock_fn or time.monotonic

        self._lock = threading.RLock()
        self._ring: collections.deque[tuple[int, bool, int, int, bytes]] = collections.deque()
        self._ring_bytes = 0
        self._active = False
        self._monitor = "interno"
        self._target_sec = 30
        self._expires_at = 0.0
        self._width = 1280
        self._height = 720
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._helper_proc: subprocess.Popen | None = None

    def is_active(self) -> bool:
        self._check_expiry()
        with self._lock:
            return self._active

    def _check_expiry(self) -> None:
        should_stop = False
        with self._lock:
            if self._active and self._clock() >= self._expires_at:
                should_stop = True
        if should_stop:
            self.stop(reason="expirado")

    def push_frame(self, ts_us: int, is_key: bool, codec: int, width: int, height: int, payload: bytes) -> None:
        """Alimenta o buffer circular (somente H.264 codec=1) com poda por tempo e limite 48 MB."""
        if codec != 1 or not payload:
            return
        with self._lock:
            if not self._active:
                return
            self._ring.append((int(ts_us), bool(is_key), int(width), int(height), payload))
            self._ring_bytes += len(payload)
            self._width = int(width)
            self._height = int(height)
            self._prune_locked()

    def _prune_locked(self) -> None:
        if not self._ring:
            self._ring_bytes = 0
            return
        max_span_us = (self._target_sec + 4) * 1_000_000
        newest_ts = self._ring[-1][0]
        # Remove quadros antigos preservando alinhamento em keyframe sempre que possivel
        while len(self._ring) > 1 and (
            self._ring_bytes > MAX_RING_BYTES or (newest_ts - self._ring[0][0]) > max_span_us
        ):
            removed = self._ring.popleft()
            self._ring_bytes -= len(removed[4])
        while len(self._ring) > 1 and not self._ring[0][1]:
            removed = self._ring.popleft()
            self._ring_bytes -= len(removed[4])
        if self._ring_bytes < 0:
            self._ring_bytes = sum(len(x[4]) for x in self._ring)

    def get_status(self) -> dict:
        self._check_expiry()
        with self._lock:
            rem = max(0, int(self._expires_at - self._clock())) if self._active else 0
            dur = 0.0
            if len(self._ring) >= 2:
                dur = max(0.0, (self._ring[-1][0] - self._ring[0][0]) / 1_000_000.0)
            return {
                "ok": True,
                "ativo": self._active,
                "monitor": self._monitor,
                "duracao_alvo_seg": self._target_sec,
                "duracao_buffer_seg": round(dur, 1),
                "quadros_buffer": len(self._ring),
                "memoria_mb": round(self._ring_bytes / (1024 * 1024), 2),
                "limite_mb": MAX_RING_BYTES // (1024 * 1024),
                "expira_em_seg": rem,
            }

    def start(self, payload: dict | None = None, spawn_helper: bool = True) -> tuple[int, dict]:
        data = payload if isinstance(payload, dict) else {}
        extra = set(data.keys()) - {"command", "monitor", "duracao", "segundos", "minutos", "confirmado"}
        if extra:
            return 400, {"ok": False, "error": "Campos nao permitidos para replay."}
        if data.get("confirmado") is False:
            return 400, {"ok": False, "error": "Ative o buffer de clipe explicitamente."}
        mon = str(data.get("monitor", "interno")).strip().lower()
        if mon not in ("interno", "secundario"):
            return 400, {"ok": False, "error": "Escolha monitor interno ou secundario para o buffer."}
        sec = int(data.get("duracao", data.get("segundos", 30)))
        if sec not in ALLOWED_CLIP_SECONDS:
            return 400, {"ok": False, "error": "Escolha 30 ou 60 segundos para o clipe."}
        mins = data.get("minutos", DEFAULT_TTL_MIN)
        if not isinstance(mins, int) or isinstance(mins, bool) or not (MIN_TTL_MIN <= mins <= MAX_TTL_MIN):
            return 400, {"ok": False, "error": f"Tempo maximo do buffer deve ficar entre {MIN_TTL_MIN} e {MAX_TTL_MIN} minutos."}

        with self._lock:
            self._ring.clear()
            self._ring_bytes = 0
            self._active = True
            self._monitor = mon
            self._target_sec = sec
            self._expires_at = self._clock() + (mins * 60)
            self._stop_event.clear()

        if self.indicator:
            try:
                self.indicator.show("replay")
            except Exception:
                pass

        if spawn_helper and os.name == "nt" and self.helper_path.is_file() and os.environ.get("CHULAPITO_DISABLE_MIRROR") != "1":
            self._thread = threading.Thread(target=self._capture_loop, args=(mon,), name="chulapito-replay", daemon=True)
            self._thread.start()

        return 200, {
            "ok": True,
            "ativo": True,
            "monitor": mon,
            "duracao_alvo_seg": sec,
            "expira_em_seg": mins * 60,
            "message": f"Buffer de clipe de {sec}s ativado em memória.",
        }

    def _capture_loop(self, monitor: str) -> None:
        mons = self._get_monitors() or []
        target = next((m for m in mons if ((not m.get("primary")) if monitor == "secundario" else m.get("primary"))), mons[0] if mons else None)
        if not target:
            return
        left, top = int(target.get("left", 0)), int(target.get("top", 0))
        w = max(16, int(target.get("width", target.get("right", 1920) - left)))
        h = max(16, int(target.get("height", target.get("bottom", 1080) - top)))
        out_w, out_h = (1280, 720) if w >= 1280 else (w & ~1, h & ~1)
        cmd = [
            str(self.helper_path),
            "--rect", f"{left},{top},{w},{h}",
            "--out-w", str(out_w),
            "--out-h", str(out_h),
            "--fps", "20",
            "--bitrate", "1800000",
            "--parent-pid", str(os.getpid()),
        ]
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False, creationflags=CREATE_NO_WINDOW)
            with self._lock:
                if self._stop_event.is_set() or not self._active:
                    proc.terminate()
                    return
                self._helper_proc = proc
            while not self._stop_event.is_set():
                self._check_expiry()
                hdr = _read_exact(proc.stdout, FRAME_HEADER_LEN)
                if hdr is None or hdr[:2] not in (FRAME_HEADER_MAGIC, b"CA"):
                    break
                plen = struct.unpack("!I", hdr[20:24])[0]
                if plen > 8 * 1024 * 1024:
                    break
                payload = _read_exact(proc.stdout, plen)
                if payload is None:
                    break
                if hdr[:2] == FRAME_HEADER_MAGIC:
                    ts_us = struct.unpack("!Q", hdr[8:16])[0]
                    fw, fh = struct.unpack("!HH", hdr[16:20])
                    self.push_frame(ts_us, bool(hdr[3] & 1), hdr[2], fw, fh, payload)
        except Exception:
            pass
        finally:
            self._terminate_helper()

    def _terminate_helper(self) -> None:
        with self._lock:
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
                proc.kill()
            except Exception:
                pass

    def save_clip(self, payload: dict | None = None) -> tuple[int, dict]:
        data = payload if isinstance(payload, dict) else {}
        if callable(self._sensitive_check) and not data.get("confirmado"):
            sens = self._sensitive_check()
            if sens:
                return 409, {
                    "ok": False,
                    "needs_confirmation": True,
                    "message": "Parece haver uma janela sensível aberta agora. Confirme se deseja salvar o clipe mesmo assim.",
                }
        sec = int(data.get("ultimos_seg", self._target_sec))
        if sec not in ALLOWED_CLIP_SECONDS:
            sec = self._target_sec

        with self._lock:
            if not self._ring:
                return 409, {"ok": False, "error": "O buffer de replay esta vazio. Ligue o buffer e aguarde alguns segundos."}
            newest_ts = self._ring[-1][0]
            cutoff_ts = newest_ts - sec * 1_000_000
            frames = [(t, k, p) for (t, k, _w, _h, p) in self._ring if t >= cutoff_ts]
            # Recua ate o keyframe anterior se o primeiro quadro nao for IDR
            if frames and not frames[0][1]:
                full = list(self._ring)
                idx = len(full) - len(frames)
                while idx > 0 and not full[idx][1]:
                    idx -= 1
                frames = [(t, k, p) for (t, k, _w, _h, p) in full[idx:]]
            w, h = self._width, self._height

        try:
            mp4_bytes = mux_h264_to_mp4(frames, width=w, height=h)
        except ValueError as exc:
            return 422, {"ok": False, "error": str(exc)}

        out_dir = Path(self.capture_manager.captures_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        fname = f"clipe_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
        dest = out_dir / fname
        tmp = dest.with_suffix(".mp4.tmp")
        tmp.write_bytes(mp4_bytes)
        os.replace(str(tmp), str(dest))

        cap_entry = None
        if hasattr(self.capture_manager, "register_external_clip"):
            cap_entry = self.capture_manager.register_external_clip(dest, monitor_label=self._monitor, duration_sec=sec)
        return 200, {
            "ok": True,
            "filename": dest.name,
            "size_bytes": len(mp4_bytes),
            "duracao_seg": sec,
            "captura": cap_entry,
            "message": f"Clipe dos últimos {sec}s salvo em Downloads\\Chulapito\\Capturas.",
        }

    def stop(self, reason: str = "manual") -> tuple[int, dict]:
        with self._lock:
            was_active = self._active
            self._active = False
            self._stop_event.set()
            freed_bytes = self._ring_bytes
            self._ring.clear()
            self._ring_bytes = 0
        self._terminate_helper()
        if self.indicator:
            try:
                self.indicator.hide()
            except Exception:
                pass
        return 200, {
            "ok": True,
            "stopped": was_active,
            "freed_bytes": freed_bytes,
            "motivo": reason,
            "message": "Buffer de clipe encerrado e memória liberada." if was_active else "Buffer de clipe já estava desligado.",
        }
