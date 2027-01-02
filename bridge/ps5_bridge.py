"""Integracao pratica e honesta com PlayStation 5 (SEM automacao do switch HDMI Anker).

Regras estritas:
- Zero senha da PSN, zero cookie, zero token NPSSO, zero bypass de 2FA.
- Credencial numerica local opcional do Remote Play em ps5_credential.txt (ACL exclusiva,
  nunca logada, nunca retornada, fora de backups).
- Nunca tenta trocar entrada HDMI do monitor (switch Anker e fisico/manual).
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import threading
import time
from pathlib import Path

DDP_PORT = 9302
DDP_VERSION = "00030010"
DDP_SRCH = f"SRCH * HTTP/1.1\r\ndevice-discovery-protocol-version:{DDP_VERSION}\r\n\r\n".encode("ascii")
TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
BANNED_CRED_KEYS = frozenset({"password", "senha", "cookie", "npsso", "steam_token", "api_key", "bearer"})
PS5_MEDIA_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".webm", ".mp4"})
_MEDIA_ID_RE = re.compile(r"^ps5m_[0-9a-f]{12}$")
_TRACKER_ID_RE = re.compile(r"^ps5d_[0-9a-f]{8}$")
_PS5_REMOTE_PLAY_PATHS = (
    r"C:\Program Files (x86)\Sony\PS Remote Play\RemotePlay.exe",
    r"C:\Program Files\Sony\PS Remote Play\RemotePlay.exe",
)
PS_REMOTE_PLAY_ANDROID_INTENT = (
    "intent://#Intent;package=com.playstation.remoteplay;scheme=playstation;"
    "S.browser_fallback_url=https%3A%2F%2Fplay.google.com%2Fstore%2Fapps%2Fdetails%3Fid%3Dcom.playstation.remoteplay;end;"
)
PS_APP_ANDROID_INTENT = (
    "intent://#Intent;package=com.scee.psxandroid;scheme=playstation;"
    "S.browser_fallback_url=https%3A%2F%2Fplay.google.com%2Fstore%2Fapps%2Fdetails%3Fid%3Dcom.scee.psxandroid;end;"
)
PS5_HDMI_SWITCH_ENTER_MSG = "Modo PS5 ativo. Aperte o botão físico do switch HDMI Anker para mudar o 2º monitor para o PS5."
PS5_HDMI_SWITCH_EXIT_MSG = "Voltando para o PC: brilho, volume, EQ e avisos restaurados. Aperte o botão físico do switch HDMI Anker para voltar o 2º monitor para o notebook."
PS5_MONITOR_HINT_MSG = "O 2º monitor pode estar exibindo o PS5 no switch HDMI Anker. Se não vir a tela do notebook lá, aperte o botão físico do switch."


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(path))


def validate_lan_ipv4(raw_ip: str) -> tuple[bool, str, str]:
    s = str(raw_ip or "").strip()
    if not s:
        return True, "", ""
    try:
        ip = ipaddress.ip_address(s)
    except ValueError:
        return False, "Informe um endereco IPv4 local valido (ex.: 192.168.0.50).", ""
    if ip.version != 4 or not ip.is_private or ip.is_loopback or ip.is_link_local or ip in TAILSCALE_NET:
        return False, "Por seguranca, informe apenas o IP da rede local de casa (RFC1918).", ""
    return True, "", str(ip)


def reject_forbidden_cred_keys(payload: dict | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    for k in payload.keys():
        if str(k).strip().lower() in BANNED_CRED_KEYS:
            return "Por seguranca, a ponte nunca aceita nem guarda senha, cookie ou token NPSSO da PSN."
    return None


def parse_ddp_response(raw: bytes) -> dict | None:
    """Interpreta resposta DDP real do PS5 (200 Ok = ligado, 620 = repouso)."""
    try:
        lines = raw.decode("utf-8", errors="ignore").splitlines()
    except Exception:
        return None
    if not lines:
        return None
    status_line = lines[0].strip().upper()
    if " 200 " in status_line:
        estado = "ligado"
    elif " 620 " in status_line:
        estado = "repouso"
    else:
        return None
    headers = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    raw_id = headers.get("host-id", "")
    safe_id = "ps5_" + hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:12] if raw_id else ""
    name = re.sub(r"[\x00-\x1f\x7f]", "", headers.get("host-name", "PlayStation 5"))[:40]
    ver = re.sub(r"[^0-9.]", "", headers.get("system-version", ""))[:16]
    return {
        "estado": estado,
        "host_type": headers.get("host-type", "PS5"),
        "nome_console": name or "PlayStation 5",
        "console_id": safe_id,
        "versao_sistema": ver,
    }


def probe_ps5_ddp_lan(target_ip: str = "", timeout: float = 1.4) -> dict:
    """Executa busca UDP 9302 DDP somente na rede local."""
    targets = ["255.255.255.255"]
    if target_ip:
        ok, _, clean = validate_lan_ipv4(target_ip)
        if ok and clean:
            targets.insert(0, clean)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(timeout)
        for t in targets:
            try:
                sock.sendto(DDP_SRCH, (t, DDP_PORT))
            except OSError:
                pass
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                data, addr = sock.recvfrom(2048)
            except socket.timeout:
                break
            except OSError:
                break
            parsed = parse_ddp_response(data)
            if parsed:
                parsed["lan_respondeu"] = True
                parsed["ip_detectado_privado"] = str(addr[0])
                return parsed
    finally:
        sock.close()
    return {"estado": "offline", "lan_respondeu": False}


def send_ps5_wakeup_packet(credential_digits: str, target_ip: str = "") -> tuple[bool, str]:
    cred = str(credential_digits or "").strip()
    if not cred.isdigit() or not (1 <= len(cred) <= 24):
        return False, "Credencial local de Remote Play invalida (apenas digitos)."
    pkt = (
        "WAKEUP * HTTP/1.1\r\n"
        "client-type:vr\r\n"
        "auth-type:R\r\n"
        "model:m\r\n"
        "app-type:r\n"
        f"user-credential:{cred}\r\n"
        f"device-discovery-protocol-version:{DDP_VERSION}\r\n\r\n"
    ).encode("ascii")
    dest = target_ip if target_ip else "255.255.255.255"
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(pkt, (dest, DDP_PORT))
        return True, ""
    except OSError:
        return False, "Nao foi possivel enviar o pacote de despertar na rede local."
    finally:
        sock.close()


def detect_usb_ps5_media_drives() -> list[dict]:
    """Detecta pendrives com pasta PS5\\CREATE sem expor arquivos pessoais fora dela."""
    if os.name != "nt":
        return []
    import ctypes
    drives = []
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if bitmask & (1 << i):
            root = Path(f"{chr(65 + i)}:\\")
            if ctypes.windll.kernel32.GetDriveTypeW(str(root)) == 2:  # DRIVE_REMOVABLE
                base = root / "PS5" / "CREATE"
                if base.is_dir():
                    shots = list((base / "Screenshots").glob("*")) if (base / "Screenshots").is_dir() else []
                    clips = list((base / "Video Clips").glob("*")) if (base / "Video Clips").is_dir() else []
                    n_s = sum(1 for p in shots if p.suffix.lower() in PS5_MEDIA_EXTS)
                    n_c = sum(1 for p in clips if p.suffix.lower() in PS5_MEDIA_EXTS)
                    if n_s or n_c:
                        drives.append({"drive": f"{chr(65 + i)}:", "root": str(base), "screenshots": n_s, "clips": n_c})
    return drives


class PS5Manager:
    def __init__(
        self,
        data_dir: Path,
        downloads_dir: Path,
        ddp_probe_fn=None,
        wakeup_fn=None,
        usb_drives_fn=None,
        dualsense_fn=None,
        restrict_acl_fn=None,
        clock_fn=None,
    ):
        self.data_dir = Path(data_dir)
        self.media_dir = Path(downloads_dir) / "PS5"
        self.state_path = self.data_dir / "ps5_state.json"
        self.tracker_path = self.data_dir / "ps5_tracker.json"
        self.cred_path = self.data_dir / "ps5_credential.txt"
        self._ddp_probe = ddp_probe_fn or probe_ps5_ddp_lan
        self._wakeup = wakeup_fn or send_ps5_wakeup_packet
        self._usb_drives = usb_drives_fn or detect_usb_ps5_media_drives
        self._dualsense = dualsense_fn or (lambda: [])
        self._restrict_acl = restrict_acl_fn
        self._clock = clock_fn or time.monotonic

        self._lock = threading.RLock()
        self._state = self._load_json(self.state_path, {
            "ip_local": "",
            "estado": "offline",
            "ultimo_estado_conhecido": "desconhecido",
            "nome_console": "PlayStation 5",
            "versao_sistema": "",
            "ultimo_contato_em": "",
            "ps5_monitor_hint": False,
            "restore_snapshot": None,
        })
        self._tracker = self._load_json(self.tracker_path, {
            "ssd_livre_gb": None,
            "ssd_total_gb": None,
            "atualizado_em": "",
            "downloads": [],
        })
        self._last_probe_at = 0.0
        self._media_index: dict[str, Path] = {}

    def _load_json(self, path: Path, default: dict) -> dict:
        if not path.is_file():
            return dict(default)
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                out = dict(default)
                out.update(data)
                return out
        except Exception:
            pass
        return dict(default)

    def _save_state(self) -> None:
        _atomic_write(self.state_path, self._state)

    def _save_tracker(self) -> None:
        _atomic_write(self.tracker_path, self._tracker)

    def _has_cred(self) -> bool:
        try:
            return self.cred_path.is_file() and bool(self.cred_path.read_text(encoding="utf-8-sig").strip())
        except OSError:
            return False

    def is_monitor_hint_active(self) -> bool:
        with self._lock:
            return bool(self._state.get("ps5_monitor_hint", False))

    def set_monitor_hint(self, active: bool) -> None:
        with self._lock:
            self._state["ps5_monitor_hint"] = bool(active)
            self._save_state()

    def set_restore_snapshot(self, snap: dict | None) -> None:
        with self._lock:
            self._state["restore_snapshot"] = snap
            self._save_state()

    def pop_restore_snapshot(self) -> dict | None:
        with self._lock:
            snap = self._state.get("restore_snapshot")
            self._state["restore_snapshot"] = None
            self._state["ps5_monitor_hint"] = False
            self._save_state()
            return snap

    def refresh_probe(self, force: bool = False) -> dict:
        now = self._clock()
        with self._lock:
            if not force and (now - self._last_probe_at) < 5.0 and self._last_probe_at > 0:
                return dict(self._state)
            ip_cfg = str(self._state.get("ip_local") or "")
        res = self._ddp_probe(ip_cfg)
        with self._lock:
            self._last_probe_at = self._clock()
            estado = res.get("estado", "offline")
            self._state["estado"] = estado
            if estado in ("ligado", "repouso"):
                self._state["ultimo_estado_conhecido"] = estado
                self._state["ultimo_contato_em"] = time.strftime("%Y-%m-%d %H:%M")
                if res.get("nome_console"):
                    self._state["nome_console"] = res["nome_console"]
                if res.get("versao_sistema"):
                    self._state["versao_sistema"] = res["versao_sistema"]
                if not ip_cfg and res.get("ip_detectado_privado"):
                    ok, _, cip = validate_lan_ipv4(res["ip_detectado_privado"])
                    if ok and cip:
                        self._state["ip_local"] = cip
            self._save_state()
            return dict(self._state)

    def get_compact_state(self) -> dict:
        with self._lock:
            return {
                "estado": self._state.get("estado", "offline"),
                "ultimo_estado_conhecido": self._state.get("ultimo_estado_conhecido", "desconhecido"),
                "nome_console": self._state.get("nome_console", "PlayStation 5"),
                "ps5_monitor_hint": bool(self._state.get("ps5_monitor_hint", False)),
            }

    def get_full_status(self, force: bool = False) -> dict:
        st = self.refresh_probe(force=force)
        ds = self._dualsense() or []
        rp_pc = any(Path(p).exists() for p in _PS5_REMOTE_PLAY_PATHS)
        usb = self._usb_drives() or []
        return {
            "ok": True,
            "opcional": True,
            "estado": st.get("estado", "offline"),
            "ultimo_estado_conhecido": st.get("ultimo_estado_conhecido", "desconhecido"),
            "ultimo_contato_em": st.get("ultimo_contato_em", ""),
            "nome_console": st.get("nome_console", "PlayStation 5"),
            "versao_sistema": st.get("versao_sistema", ""),
            "ip_configurado": bool(st.get("ip_local")),
            "credencial_local_salva": self._has_cred(),
            "ps5_monitor_hint": bool(st.get("ps5_monitor_hint", False)),
            "aviso_monitor_ps5": PS5_MONITOR_HINT_MSG if st.get("ps5_monitor_hint") else "",
            "jogo_atual": None,
            "jogo_atual_nota": "O firmware do PS5 não informa o jogo atual pela rede local (DDP).",
            "remote_play_pc_instalado": rp_pc,
            "remote_play_android_intent": PS_REMOTE_PLAY_ANDROID_INTENT,
            "remote_play_ios_url": "https://apps.apple.com/app/id1436192460",
            "ps_app_android_intent": PS_APP_ANDROID_INTENT,
            "ps_app_ios_url": "https://apps.apple.com/app/id410896080",
            "dualsense": ds[0] if ds else {
                "disponivel": False,
                "percent": None,
                "motivo": "DualSense não conectado ao PC agora. Quando pareado direto no PS5, veja a bateria na tela do console.",
            },
            "tracker_manual": dict(self._tracker, origem="manual"),
            "usb_detectado": [{"drive": d["drive"], "screenshots": d["screenshots"], "clips": d["clips"]} for d in usb],
            "amigos_nota": "Sem API oficial pública sem login da PSN. A ponte nunca pede senha nem token NPSSO — use o atalho do PlayStation App.",
            "downloads_nota": "Sem API local de fila de downloads ou espaço do SSD. Use o PlayStation App ou o registro manual abaixo.",
            "switch_hdmi_nota": "O switch HDMI Anker tem troca física manual. Nenhuma automação tenta trocar a entrada do monitor.",
        }

    def configure(self, payload: dict | None = None) -> tuple[int, dict]:
        bad = reject_forbidden_cred_keys(payload)
        if bad:
            return 400, {"ok": False, "error": bad}
        data = payload if isinstance(payload, dict) else {}
        extra = set(data.keys()) - {"command", "ip_local", "nome"}
        if extra:
            return 400, {"ok": False, "error": "Campos nao permitidos."}
        with self._lock:
            if "ip_local" in data:
                ok, err, cip = validate_lan_ipv4(str(data["ip_local"]))
                if not ok:
                    return 400, {"ok": False, "error": err}
                self._state["ip_local"] = cip
            if "nome" in data:
                nm = re.sub(r"[\x00-\x1f\x7f]", "", str(data["nome"]).strip())[:40]
                if nm:
                    self._state["nome_console"] = nm
            self._save_state()
        return 200, {"ok": True, "ip_configurado": bool(self._state.get("ip_local")), "message": "Ajustes locais do PS5 salvos."}

    def save_local_credential(self, payload: dict | None = None) -> tuple[int, dict]:
        bad = reject_forbidden_cred_keys(payload)
        if bad:
            return 400, {"ok": False, "error": bad}
        cred = str((payload or {}).get("credencial") or "").strip()
        if not cred.isdigit() or not (1 <= len(cred) <= 24):
            return 400, {"ok": False, "error": "Informe apenas o numero da credencial local de Remote Play (nunca sua senha da PSN)."}
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.cred_path.with_suffix(".txt.tmp")
        tmp.write_text(cred, encoding="utf-8")
        os.replace(str(tmp), str(self.cred_path))
        if callable(self._restrict_acl):
            try:
                self._restrict_acl(self.cred_path)
            except Exception:
                pass
        return 200, {"ok": True, "credencial_local_salva": True, "message": "Credencial local salva com proteção do usuário."}

    def remove_local_credential(self) -> tuple[int, dict]:
        try:
            self.cred_path.unlink(missing_ok=True)
        except OSError:
            pass
        return 200, {"ok": True, "credencial_local_salva": False, "message": "Credencial local removida."}

    def wake(self) -> tuple[int, dict]:
        st = self.refresh_probe(force=True)
        if st.get("estado") == "ligado":
            return 200, {"ok": True, "executado": False, "estado": "ligado", "message": "O PS5 já está ligado na rede local."}
        if not self._has_cred():
            return 200, {
                "ok": True,
                "executado": False,
                "motivo": "credencial_local_ausente",
                "message": "Para acordar direto pelo painel, configure sua credencial local de Remote Play (sem senha da PSN) ou acorde pelo botão PS no DualSense / app PS Remote Play.",
            }
        cred = self.cred_path.read_text(encoding="utf-8-sig").strip()
        ok, err = self._wakeup(cred, str(st.get("ip_local") or ""))
        if not ok:
            return 500, {"ok": False, "error": err}
        return 200, {"ok": True, "executado": True, "message": "Sinal de despertar enviado ao PS5 na rede local. Aguarde alguns segundos."}

    def save_tracker(self, payload: dict | None = None) -> tuple[int, dict]:
        data = payload if isinstance(payload, dict) else {}
        with self._lock:
            if "ssd_livre_gb" in data or "ssd_total_gb" in data:
                lv = data.get("ssd_livre_gb")
                tt = data.get("ssd_total_gb")
                if lv is not None and (not isinstance(lv, (int, float)) or isinstance(lv, bool) or not (0 <= lv <= 10000)):
                    return 400, {"ok": False, "error": "Espaco livre invalido."}
                if tt is not None and (not isinstance(tt, (int, float)) or isinstance(tt, bool) or not (0 <= tt <= 10000)):
                    return 400, {"ok": False, "error": "Espaco total invalido."}
                self._tracker["ssd_livre_gb"] = lv
                self._tracker["ssd_total_gb"] = tt
                self._tracker["atualizado_em"] = time.strftime("%Y-%m-%d %H:%M")
            if data.get("titulo"):
                titulo = re.sub(r"[\x00-\x1f\x7f]", "", str(data["titulo"]).strip())[:60]
                status = str(data.get("status", "na_fila")).strip().lower()
                if status not in ("na_fila", "baixando", "concluido"):
                    return 400, {"ok": False, "error": "Status de download invalido."}
                dls = list(self._tracker.get("downloads") or [])
                if len(dls) >= 20:
                    return 400, {"ok": False, "error": "Limite de 20 itens no registro manual."}
                dls.append({
                    "id": "ps5d_" + secrets.token_hex(4),
                    "titulo": titulo,
                    "status": status,
                    "atualizado_em": time.strftime("%Y-%m-%d %H:%M"),
                })
                self._tracker["downloads"] = dls
            self._save_tracker()
        return 200, {"ok": True, "tracker_manual": dict(self._tracker, origem="manual"), "message": "Registro manual do PS5 atualizado."}

    def delete_tracker_item(self, item_id: str) -> tuple[int, dict]:
        iid = str(item_id or "").strip()
        if not _TRACKER_ID_RE.fullmatch(iid):
            return 400, {"ok": False, "error": "Identificador invalido."}
        with self._lock:
            before = len(self._tracker.get("downloads") or [])
            self._tracker["downloads"] = [d for d in (self._tracker.get("downloads") or []) if d.get("id") != iid]
            if len(self._tracker["downloads"]) == before:
                return 404, {"ok": False, "error": "Item nao encontrado."}
            self._save_tracker()
        return 200, {"ok": True, "message": "Item removido do registro manual."}

    def list_media(self) -> dict:
        items = []
        self._media_index.clear()
        for sub, kind in ((self.media_dir / "Capturas", "imagem"), (self.media_dir / "Clipes", "video")):
            if not sub.is_dir():
                continue
            for f in sorted(sub.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[:40]:
                if not f.is_file() or f.suffix.lower() not in PS5_MEDIA_EXTS:
                    continue
                mid = "ps5m_" + hashlib.sha256(str(f).encode("utf-8")).hexdigest()[:12]
                self._media_index[mid] = f.resolve()
                items.append({
                    "id": mid,
                    "nome": f.name,
                    "tipo": kind,
                    "size_bytes": f.stat().st_size,
                })
        usb = self._usb_drives() or []
        return {
            "ok": True,
            "items": items,
            "usb_detectado": [{"drive": d["drive"], "screenshots": d["screenshots"], "clips": d["clips"]} for d in usb],
        }

    def resolve_media_path(self, media_id: str) -> Path | None:
        mid = str(media_id or "").strip()
        if not _MEDIA_ID_RE.fullmatch(mid):
            return None
        p = self._media_index.get(mid)
        if not p or not p.is_file():
            self.list_media()
            p = self._media_index.get(mid)
        if not p or not p.is_file():
            return None
        try:
            p.resolve().relative_to(self.media_dir.resolve())
        except ValueError:
            return None
        return p

    def import_usb_media(self) -> tuple[int, dict]:
        usb = self._usb_drives() or []
        if not usb:
            return 200, {"ok": True, "importados": 0, "message": "Nenhum pendrive com pasta PS5\\CREATE detectado agora."}
        copied = 0
        for drv in usb:
            base = Path(drv["root"])
            for src_name, dst_name in (("Screenshots", "Capturas"), ("Video Clips", "Clipes")):
                src_dir = base / src_name
                if not src_dir.is_dir():
                    continue
                dst_dir = self.media_dir / dst_name
                dst_dir.mkdir(parents=True, exist_ok=True)
                for f in src_dir.iterdir():
                    if not f.is_file() or f.suffix.lower() not in PS5_MEDIA_EXTS or copied >= 50:
                        continue
                    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", f.name)
                    dest = dst_dir / safe_name
                    if dest.exists() and dest.stat().st_size == f.stat().st_size:
                        continue
                    tmp = dest.with_suffix(dest.suffix + ".tmp")
                    try:
                        shutil.copy2(f, tmp)
                        os.replace(str(tmp), str(dest))
                        copied += 1
                    except OSError:
                        tmp.unlink(missing_ok=True)
        return 200, {"ok": True, "importados": copied, "message": f"{copied} arquivo(s) do PS5 importado(s) para Downloads\\Chulapito\\PS5."}
