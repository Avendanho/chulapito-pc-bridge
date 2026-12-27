"""Gerenciador de downloads seguros (stdlib pura) com protecao anti-SSRF, Range pause/resume e bloqueio de executaveis."""

import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.parse

MAX_URL_LENGTH = 2048
MAX_REDIRECTS = 5
MAX_CONCURRENT_DOWNLOADS = 3
MAX_JOBS_STORED = 40
DEFAULT_MAX_MB = 250
MIN_MAX_MB = 10
HARD_MAX_MB = 4096
CHUNK_SIZE = 65536
SOCKET_TIMEOUT = 20

TAILSCALE_IPV4_NET = ipaddress.ip_network("100.64.0.0/10")
TAILSCALE_IPV6_NET = ipaddress.ip_network("fd7a:115c:a1e0::/48")
DL_ID_RE = re.compile(r"^dl_[0-9a-f]{12}$")

BLOCKED_MIMES = frozenset({
    "application/x-msdownload",
    "application/x-dosexec",
    "application/vnd.microsoft.portable-executable",
    "application/x-msdos-program",
    "application/x-msi",
    "application/x-sh",
    "application/x-bat",
    "application/x-csh",
    "application/x-powershell",
    "text/javascript",
    "application/javascript",
})

RESERVED_WIN_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
})


def _is_public_routable_ip(raw_ip):
    """Retorna False para IPs privados, loopback, link-local, Tailscale/CGNAT, multicast, reservados."""
    try:
        ip = ipaddress.ip_address(str(raw_ip).split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    ):
        return False
    if isinstance(ip, ipaddress.IPv4Address) and ip in TAILSCALE_IPV4_NET:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip in TAILSCALE_IPV6_NET:
        return False
    return True


def validate_download_url(raw_url):
    if not isinstance(raw_url, str):
        return None, "link invalido: informe um endereco https://"
    url = raw_url.strip()
    if not url or len(url) > MAX_URL_LENGTH:
        return None, "link vazio ou acima do limite de tamanho"
    if any(ord(c) < 32 or ord(c) == 127 for c in url) or "\\" in url or any(c.isspace() for c in url):
        return None, "link contem caracteres invalidos"
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return None, "link malformado"
    if parsed.scheme.lower() != "https":
        return None, "apenas links https:// sao permitidos para download"
    if parsed.username is not None or parsed.password is not None:
        return None, "links com credenciais (usuario:senha@) nao sao permitidos"
    try:
        port = parsed.port
    except ValueError:
        return None, "porta invalida no link"
    if port is not None and port != 443:
        return None, "apenas a porta padrao https (443) e permitida"
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return None, "dominio ausente no link"
    if hostname in ("localhost", "localhost.localdomain") or hostname.endswith(".local"):
        return None, "endereco local nao permitido por seguranca"
    if parsed.netloc.lower() not in (hostname, f"{hostname}:443"):
        return None, "host invalido no link"
    # Se for literal IP, bloqueia imediatamente se nao for global/publico.
    try:
        ipaddress.ip_address(hostname.strip("[]"))
        if not _is_public_routable_ip(hostname.strip("[]")):
            return None, "IP privado, local ou da rede interna bloqueado por seguranca"
    except ValueError:
        pass
    return url, None


def resolve_and_validate_public_ips(hostname):
    """Resolve DNS e exige que TODOS os IPs retornados sejam publicos/roteaveis (anti-SSRF)."""
    try:
        infos = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return None, f"nao consegui resolver o dominio ({hostname})"
    except Exception:
        return None, "falha ao validar o endereco do servidor"
    if not infos:
        return None, f"nenhum endereco IP encontrado para {hostname}"
    ips = []
    for _fam, _type, _proto, _canon, sockaddr in infos:
        ip_str = sockaddr[0]
        if not _is_public_routable_ip(ip_str):
            return None, "destino bloqueado por seguranca (IP privado, local ou rede privada)"
        if ip_str not in ips:
            ips.append(ip_str)
    return ips, None


def _parse_content_disposition_filename(header_val):
    if not header_val:
        return ""
    m_ext = re.search(r"filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;\r\n]+)", header_val)
    if m_ext:
        return urllib.parse.unquote(m_ext.group(1).strip().strip('"'))
    m = re.search(r'filename\s*=\s*"([^"]+)"', header_val, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    m2 = re.search(r"filename\s*=\s*([^;\r\n]+)", header_val, re.IGNORECASE)
    if m2:
        return m2.group(1).strip().strip('"')
    return ""


def sanitize_download_filename(raw_name, fallback_id="arquivo"):
    decoded = urllib.parse.unquote(str(raw_name or "")).strip()
    base = Path(decoded.replace("\\", "/")).name.strip(" .")
    if not base:
        base = f"download_{fallback_id}.bin"
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", base)
    safe = re.sub(r"\s+", " ", safe).strip(" .")
    if not safe:
        safe = f"download_{fallback_id}.bin"
    if len(safe) > 160:
        suffix = "".join(Path(safe).suffixes[-2:])
        if len(suffix) > 20:
            suffix = suffix[-20:]
        safe = safe[: max(1, 160 - len(suffix))].rstrip(" .") + suffix
    first_seg = safe.split(".", 1)[0].upper()
    if first_seg in RESERVED_WIN_NAMES:
        safe = f"arquivo_{safe}"
    return safe


def find_blocked_extension(filename, blocked_extensions, content_type=""):
    if filename:
        raw = urllib.parse.unquote(str(filename)).replace("\\", "/")
        base = Path(raw).name.strip(" .")
        for sfx in Path(base).suffixes:
            clean_sfx = sfx.lower().rstrip(" .")
            if clean_sfx in blocked_extensions:
                return clean_sfx
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype in BLOCKED_MIMES:
        return ctype
    return None


def _unique_dest_path(downloads_dir, filename):
    downloads_dir.mkdir(parents=True, exist_ok=True)
    base_resolved = downloads_dir.resolve()
    dest = base_resolved / filename
    if dest.exists() or dest.is_symlink():
        stem = Path(filename).stem
        suffix = "".join(Path(filename).suffixes)
        if suffix and filename.endswith(suffix):
            stem = filename[: -len(suffix)] or "arquivo"
        for idx in range(1, 1000):
            cand = base_resolved / f"{stem}_{idx}{suffix}"
            if not cand.exists() and not cand.is_symlink():
                dest = cand
                break
        else:
            dest = base_resolved / f"arquivo_{secrets.token_hex(4)}{suffix}"
    if dest.resolve().parent != base_resolved:
        raise ValueError("caminho de destino invalido")
    return dest


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Conecta diretamente no IP publico ja validado mantendo SNI e verificacao TLS pelo hostname original."""

    def __init__(self, orig_host, pinned_ip, port=443, timeout=SOCKET_TIMEOUT, context=None):
        super().__init__(orig_host, port=port, timeout=timeout, context=context)
        self._orig_host = orig_host
        self._pinned_ip = pinned_ip

    def connect(self):
        sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)
        try:
            peer_ip = sock.getpeername()[0]
            if not _is_public_routable_ip(peer_ip):
                raise OSError("destino bloqueado por seguranca apos conexao")
            if self._tunnel_host:
                self.sock = sock
                self._tunnel()
            ctx = self._context or ssl.create_default_context()
            self.sock = ctx.wrap_socket(sock, server_hostname=self._orig_host)
        except Exception:
            sock.close()
            raise


class DownloadManager:
    def __init__(self, downloads_dir, blocked_extensions, state_path=None, alert_manager=None, default_max_mb=DEFAULT_MAX_MB):
        self.downloads_dir = Path(downloads_dir)
        self.blocked_extensions = frozenset(s.lower() for s in blocked_extensions)
        self.state_path = Path(state_path) if state_path else (Path(__file__).resolve().parent / "downloads_state.json")
        self.alert_manager = alert_manager
        self.default_max_mb = max(MIN_MAX_MB, min(int(default_max_mb), HARD_MAX_MB))
        self._lock = threading.Lock()
        self._jobs = {}
        self._controls = {}  # id -> {"pause": Event, "cancel": Event, "conn": [HTTPSConnection|None], "thread": Thread|None}
        self._load_state()

    def _load_state(self):
        if not self.state_path.exists():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return
            for item in raw[-MAX_JOBS_STORED:]:
                if not isinstance(item, dict) or not DL_ID_RE.match(str(item.get("id", ""))):
                    continue
                if item.get("status") == "baixando":
                    part = self._part_path(item["id"])
                    if part.exists():
                        item["status"] = "pausado"
                        item["downloaded_bytes"] = part.stat().st_size
                    else:
                        item["status"] = "erro"
                        item["error"] = "interrompido ao reiniciar a ponte"
                self._jobs[item["id"]] = item
        except Exception:
            pass

    def _save_state_locked(self):
        try:
            ordered = sorted(self._jobs.values(), key=lambda x: x.get("created_ts", 0))[-MAX_JOBS_STORED:]
            # Nao salva query string sensivel no disco alem do necessario para retomada? Mantem apenas campos seguros;
            # url_resume fica so em memoria para evitar vazar tokens de download assinados em disco.
            persisted = []
            for j in ordered:
                copy = {k: v for k, v in j.items() if k not in ("_url", "_confirmar_bloqueado")}
                persisted.append(copy)
            self.state_path.write_text(json.dumps(persisted, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _part_path(self, dl_id):
        return self.downloads_dir / f".chulapito_{dl_id}.part"

    def _public_job(self, j):
        total = j.get("total_bytes")
        done = int(j.get("downloaded_bytes") or 0)
        pct = round(min(100.0, (done / total) * 100.0), 1) if (total and total > 0) else None
        return {
            "id": j["id"],
            "filename": j.get("filename", ""),
            "host": j.get("host", ""),
            "status": j.get("status", "erro"),
            "downloaded_bytes": done,
            "total_bytes": total,
            "percent": pct,
            "speed_bps": int(j.get("speed_bps") or 0),
            "max_mb": int(j.get("max_mb") or self.default_max_mb),
            "error": j.get("error", ""),
            "note": j.get("note", ""),
            "can_resume": bool(j.get("status") == "pausado" and j.get("_url")),
            "created_at": j.get("created_at", ""),
        }

    def list_downloads(self):
        with self._lock:
            items = sorted(self._jobs.values(), key=lambda x: x.get("created_ts", 0), reverse=True)
            active = sum(1 for j in items if j.get("status") == "baixando")
            return {
                "ok": True,
                "ativos": active,
                "default_max_mb": self.default_max_mb,
                "hard_max_mb": HARD_MAX_MB,
                "downloads": [self._public_job(j) for j in items],
            }

    def active_count(self):
        with self._lock:
            return sum(1 for j in self._jobs.values() if j.get("status") == "baixando")

    def start_download(self, raw_url, max_mb=None, confirmar_bloqueado=False):
        if not isinstance(confirmar_bloqueado, bool):
            return 400, {"ok": False, "error": "confirmar_bloqueado deve ser booleano"}
        if max_mb is None:
            limit_mb = self.default_max_mb
        elif not isinstance(max_mb, int) or isinstance(max_mb, bool) or not (MIN_MAX_MB <= max_mb <= HARD_MAX_MB):
            return 400, {"ok": False, "error": f"max_mb deve ser inteiro entre {MIN_MAX_MB} e {HARD_MAX_MB}"}
        else:
            limit_mb = max_mb

        valid_url, err = validate_download_url(raw_url)
        if err:
            return 400, {"ok": False, "error": err}

        parsed = urllib.parse.urlsplit(valid_url)
        hostname = (parsed.hostname or "").lower()
        ips, ip_err = resolve_and_validate_public_ips(hostname)
        if ip_err:
            return 400, {"ok": False, "error": ip_err}

        url_name = Path(urllib.parse.unquote(parsed.path)).name
        blocked = find_blocked_extension(url_name, self.blocked_extensions)
        if blocked and not confirmar_bloqueado:
            return 400, {
                "ok": False,
                "blocked_extension": True,
                "requires_override_confirm": True,
                "extension": blocked,
                "filename": sanitize_download_filename(url_name, "preview"),
                "host": hostname,
                "error": f"tipo de arquivo bloqueado por seguranca ({blocked})",
            }

        dl_id = "dl_" + secrets.token_hex(6)
        initial_name = sanitize_download_filename(url_name, dl_id)
        with self._lock:
            active = sum(1 for j in self._jobs.values() if j.get("status") == "baixando")
            if active >= MAX_CONCURRENT_DOWNLOADS:
                return 429, {
                    "ok": False,
                    "error": f"limite de {MAX_CONCURRENT_DOWNLOADS} downloads simultaneos atingido",
                }
            job = {
                "id": dl_id,
                "filename": initial_name,
                "host": hostname,
                "status": "baixando",
                "downloaded_bytes": 0,
                "total_bytes": None,
                "speed_bps": 0,
                "max_mb": limit_mb,
                "error": "",
                "note": "",
                "created_ts": time.time(),
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "_url": valid_url,
                "_confirmar_bloqueado": confirmar_bloqueado,
            }
            self._jobs[dl_id] = job
            ctrl = {
                "pause": threading.Event(),
                "cancel": threading.Event(),
                "conn": [None],
                "thread": None,
            }
            self._controls[dl_id] = ctrl
            # Limpa historico antigo mantendo ativos
            if len(self._jobs) > MAX_JOBS_STORED:
                removable = sorted(
                    [j for j in self._jobs.values() if j.get("status") != "baixando"],
                    key=lambda x: x.get("created_ts", 0),
                )
                for old in removable[: len(self._jobs) - MAX_JOBS_STORED]:
                    self._jobs.pop(old["id"], None)
                    self._controls.pop(old["id"], None)
            self._save_state_locked()
            pub = self._public_job(job)

        t = threading.Thread(target=self._run_worker, args=(dl_id, False), name=f"dl-{dl_id}", daemon=True)
        ctrl["thread"] = t
        t.start()
        return 200, {
            "ok": True,
            "download": pub,
            "message": f"Download iniciado: {initial_name}",
        }

    def pause(self, dl_id):
        if not isinstance(dl_id, str) or not DL_ID_RE.match(dl_id.strip()):
            return 400, {"ok": False, "error": "id de download invalido"}
        key = dl_id.strip()
        with self._lock:
            job = self._jobs.get(key)
            ctrl = self._controls.get(key)
            if not job:
                return 404, {"ok": False, "error": "download nao encontrado"}
            if job.get("status") != "baixando" or not ctrl:
                return 409, {"ok": False, "error": "esse download nao esta em andamento"}
            ctrl["pause"].set()
            conn = ctrl["conn"][0]
        if conn:
            try:
                conn.close()
            except Exception:
                pass
        return 200, {"ok": True, "message": f"Download pausado: {job.get('filename', '')}"}

    def resume(self, dl_id):
        if not isinstance(dl_id, str) or not DL_ID_RE.match(dl_id.strip()):
            return 400, {"ok": False, "error": "id de download invalido"}
        key = dl_id.strip()
        with self._lock:
            job = self._jobs.get(key)
            if not job:
                return 404, {"ok": False, "error": "download nao encontrado"}
            if job.get("status") != "pausado":
                return 409, {"ok": False, "error": "somente downloads pausados podem ser retomados"}
            if not job.get("_url"):
                return 409, {"ok": False, "error": "o link temporario expirou ao reiniciar a ponte; inicie novamente"}
            active = sum(1 for j in self._jobs.values() if j.get("status") == "baixando")
            if active >= MAX_CONCURRENT_DOWNLOADS:
                return 429, {"ok": False, "error": f"limite de {MAX_CONCURRENT_DOWNLOADS} downloads simultaneos atingido"}
            job["status"] = "baixando"
            job["error"] = ""
            job["note"] = ""
            ctrl = {
                "pause": threading.Event(),
                "cancel": threading.Event(),
                "conn": [None],
                "thread": None,
            }
            self._controls[key] = ctrl
            self._save_state_locked()
            pub = self._public_job(job)
        t = threading.Thread(target=self._run_worker, args=(key, True), name=f"dl-{key}", daemon=True)
        ctrl["thread"] = t
        t.start()
        return 200, {"ok": True, "download": pub, "message": f"Download retomado: {pub['filename']}"}

    def cancel(self, dl_id):
        if not isinstance(dl_id, str) or not DL_ID_RE.match(dl_id.strip()):
            return 400, {"ok": False, "error": "id de download invalido"}
        key = dl_id.strip()
        with self._lock:
            job = self._jobs.get(key)
            ctrl = self._controls.get(key)
            if not job:
                return 404, {"ok": False, "error": "download nao encontrado"}
            if ctrl:
                ctrl["cancel"].set()
                conn = ctrl["conn"][0]
            else:
                conn = None
            was_active = job.get("status") == "baixando"
            job["status"] = "cancelado"
            job["speed_bps"] = 0
            job["error"] = ""
            job["_url"] = ""
            self._save_state_locked()
        if conn:
            try:
                conn.close()
            except Exception:
                pass
        if not was_active:
            try:
                self._part_path(key).unlink(missing_ok=True)
            except Exception:
                pass
        return 200, {"ok": True, "message": f"Download cancelado: {job.get('filename', '')}"}

    def remove(self, dl_id):
        if not isinstance(dl_id, str) or not DL_ID_RE.match(dl_id.strip()):
            return 400, {"ok": False, "error": "id de download invalido"}
        key = dl_id.strip()
        with self._lock:
            job = self._jobs.get(key)
            if not job:
                return 404, {"ok": False, "error": "download nao encontrado"}
            if job.get("status") == "baixando":
                return 409, {"ok": False, "error": "cancele o download antes de remover da lista"}
            self._jobs.pop(key, None)
            self._controls.pop(key, None)
            self._save_state_locked()
        try:
            self._part_path(key).unlink(missing_ok=True)
        except Exception:
            pass
        return 200, {"ok": True, "message": "Item removido da lista de downloads."}

    def _open_safe_response(self, start_url, ctrl, resume_offset=0, etag="", last_mod=""):
        cur_url = start_url
        ssl_ctx = ssl.create_default_context()
        for _hop in range(MAX_REDIRECTS + 1):
            valid_url, err = validate_download_url(cur_url)
            if err:
                raise ValueError(err)
            parsed = urllib.parse.urlsplit(valid_url)
            host = (parsed.hostname or "").lower()
            ips, ip_err = resolve_and_validate_public_ips(host)
            if ip_err:
                raise ValueError(ip_err)
            path = parsed.path or "/"
            if parsed.query:
                path = f"{path}?{parsed.query}"

            conn = _PinnedHTTPSConnection(host, ips[0], port=443, timeout=SOCKET_TIMEOUT, context=ssl_ctx)
            ctrl["conn"][0] = conn
            headers = {
                "Host": host,
                "User-Agent": "ChulapitoPCBridge/1.0",
                "Accept": "*/*",
            }
            if resume_offset > 0:
                headers["Range"] = f"bytes={resume_offset}-"
                if etag:
                    headers["If-Range"] = etag
                elif last_mod:
                    headers["If-Range"] = last_mod
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location")
                resp.read(1024)
                conn.close()
                ctrl["conn"][0] = None
                if not loc:
                    raise ValueError("redirecionamento sem destino")
                cur_url = urllib.parse.urljoin(valid_url, loc.strip())
                continue
            return conn, resp, cur_url
        raise ValueError("excesso de redirecionamentos (limite de 5)")

    def _run_worker(self, dl_id, is_resume):
        with self._lock:
            job = self._jobs.get(dl_id)
            ctrl = self._controls.get(dl_id)
            if not job or not ctrl:
                return
            url = job.get("_url", "")
            max_bytes = int(job.get("max_mb", self.default_max_mb)) * 1024 * 1024
            confirmar_bloqueado = bool(job.get("_confirmar_bloqueado", False))
            etag = job.get("etag", "")
            last_mod = job.get("last_modified", "")

        part_path = self._part_path(dl_id)
        conn = None
        f = None
        completed = False
        try:
            self.downloads_dir.mkdir(parents=True, exist_ok=True)
            offset = part_path.stat().st_size if (is_resume and part_path.exists()) else 0
            conn, resp, final_url = self._open_safe_response(url, ctrl, resume_offset=offset, etag=etag, last_mod=last_mod)

            if resp.status not in (200, 206):
                raise ValueError(f"servidor respondeu HTTP {resp.status}")

            cd_header = resp.getheader("Content-Disposition") or ""
            ctype = resp.getheader("Content-Type") or ""
            cd_name = _parse_content_disposition_filename(cd_header)
            url_name = Path(urllib.parse.unquote(urllib.parse.urlsplit(final_url).path)).name
            chosen_raw = cd_name or url_name

            blocked = find_blocked_extension(cd_name, self.blocked_extensions, ctype) or find_blocked_extension(
                url_name, self.blocked_extensions, ctype
            )
            if blocked and not confirmar_bloqueado:
                raise ValueError(f"tipo de arquivo bloqueado por seguranca ({blocked})")

            final_name = sanitize_download_filename(chosen_raw, dl_id)
            append_mode = False
            note = ""
            if offset > 0:
                cr = resp.getheader("Content-Range") or ""
                if resp.status == 206 and cr.lower().startswith(f"bytes {offset}-"):
                    append_mode = True
                else:
                    offset = 0
                    note = "servidor nao suporta retomada; download reiniciado"

            cl_raw = resp.getheader("Content-Length")
            total_bytes = None
            if cl_raw and cl_raw.strip().isdigit():
                cl_int = int(cl_raw.strip())
                total_bytes = (offset + cl_int) if append_mode else cl_int
                if total_bytes > max_bytes:
                    raise ValueError(f"arquivo excede o limite configurado ({max_bytes // (1024 * 1024)} MB)")

            with self._lock:
                job["filename"] = final_name
                job["host"] = (urllib.parse.urlsplit(final_url).hostname or "").lower()
                job["total_bytes"] = total_bytes
                job["downloaded_bytes"] = offset
                job["etag"] = resp.getheader("ETag") or ""
                job["last_modified"] = resp.getheader("Last-Modified") or ""
                if note:
                    job["note"] = note
                self._save_state_locked()

            f = open(part_path, "ab" if append_mode else "wb")
            downloaded = offset
            win_start = time.monotonic()
            win_bytes = 0
            last_save = win_start

            while True:
                if ctrl["cancel"].is_set() or ctrl["pause"].is_set():
                    break
                chunk = resp.read(CHUNK_SIZE)
                if not chunk:
                    completed = True
                    break
                downloaded += len(chunk)
                if downloaded > max_bytes:
                    raise ValueError(f"arquivo ultrapassou o limite configurado ({max_bytes // (1024 * 1024)} MB)")
                f.write(chunk)
                win_bytes += len(chunk)
                now = time.monotonic()
                dt = now - win_start
                speed = int(win_bytes / dt) if dt >= 0.3 else int(job.get("speed_bps") or 0)
                if dt >= 0.8:
                    win_start = now
                    win_bytes = 0
                with self._lock:
                    job["downloaded_bytes"] = downloaded
                    job["speed_bps"] = speed
                    if (now - last_save) >= 2.0:
                        self._save_state_locked()
                        last_save = now

            if f:
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass
                f.close()
                f = None

            if ctrl["cancel"].is_set():
                part_path.unlink(missing_ok=True)
                with self._lock:
                    job["status"] = "cancelado"
                    job["speed_bps"] = 0
                    job["_url"] = ""
                    self._save_state_locked()
                return

            if ctrl["pause"].is_set():
                with self._lock:
                    job["status"] = "pausado"
                    job["speed_bps"] = 0
                    job["downloaded_bytes"] = downloaded
                    self._save_state_locked()
                return

            if completed:
                dest = _unique_dest_path(self.downloads_dir, final_name)
                os.replace(part_path, dest)
                with self._lock:
                    job["filename"] = dest.name
                    job["status"] = "concluido"
                    job["speed_bps"] = 0
                    job["downloaded_bytes"] = downloaded
                    job["total_bytes"] = downloaded
                    job["_url"] = ""
                    self._save_state_locked()
                if self.alert_manager:
                    self.alert_manager.emit("download_concluido", f"Download concluido: {dest.name}")
        except Exception as exc:
            if f:
                try:
                    f.close()
                except Exception:
                    pass
            if ctrl["cancel"].is_set():
                part_path.unlink(missing_ok=True)
                with self._lock:
                    job["status"] = "cancelado"
                    job["speed_bps"] = 0
                    job["_url"] = ""
                    self._save_state_locked()
            elif ctrl["pause"].is_set():
                with self._lock:
                    job["status"] = "pausado"
                    job["speed_bps"] = 0
                    if part_path.exists():
                        job["downloaded_bytes"] = part_path.stat().st_size
                    self._save_state_locked()
            else:
                part_path.unlink(missing_ok=True)
                with self._lock:
                    job["status"] = "erro"
                    job["speed_bps"] = 0
                    job["error"] = str(exc)[:180]
                    job["_url"] = ""
                    self._save_state_locked()
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
            ctrl["conn"][0] = None
