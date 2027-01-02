"""Atualizador unificado com origens fixas, SHA-256 obrigatorio, backup e rollback automatico.

100% Python stdlib. Nunca toca em token.txt, config.json, data/, backups/ ou logs/.
"""

from __future__ import annotations

import ast
import datetime
import hashlib
import hmac
import ipaddress
import json
import os
import py_compile
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from version import GITHUB_REPO, read_version

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

RELEASE_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASE_DOWNLOAD_PREFIX = f"https://github.com/{GITHUB_REPO}/releases/download/"
ALLOWED_UPDATE_HOSTS = frozenset({
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
})

MAX_METADATA_BYTES = 256 * 1024
MAX_CHECKSUMS_BYTES = 64 * 1024
MAX_PACKAGE_BYTES = 60 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 160 * 1024 * 1024
MAX_ZIP_ENTRIES = 600
MAX_REDIRECTS = 5

UPDATABLE_DIRS = ("bridge", "web", "scripts")
UPDATABLE_FILES = ("VERSION", "config.example.json")

PROTECTED_TOP_NAMES = frozenset({
    "token.txt",
    "config.json",
    "data",
    "logs",
    "backups",
    "peace_backup_original",
    "historico.json",
    "rotinas.json",
    "avisos_config.json",
    "avisos_state.json",
    "convidado_sessoes.json",
    "tela_viva_config.json",
    "jogos_perfis.json",
    "foco_state.json",
    "audio_contexto.json",
    "despertares.json",
    "downloads_state.json",
    "capturas_index.json",
    ".bootstrap_pending",
})

_SEMVER_RE = re.compile(r"^[vV]?(\d+)\.(\d+)\.(\d+)$")
_SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?([^\s]+)$")
_TAILSCALE_IPV4_NET = ipaddress.ip_network("100.64.0.0/10")


def parse_semver(tag: str | None) -> tuple[int, int, int] | None:
    if not tag:
        return None
    m = _SEMVER_RE.fullmatch(str(tag).strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _is_public_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_reserved or addr.is_unspecified:
        return False
    if isinstance(addr, ipaddress.IPv4Address) and addr in _TAILSCALE_IPV4_NET:
        return False
    return True


def validate_update_url(url: str, require_download_prefix: bool = False) -> tuple[bool, str]:
    """Somente HTTPS porta 443 para hosts oficiais do GitHub (anti-SSRF)."""
    raw = str(url or "").strip()
    if not raw or any(ord(c) < 32 for c in raw):
        return False, "URL de atualização inválida."
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme.lower() != "https":
        return False, "A atualização aceita somente conexões HTTPS."
    if parsed.username or parsed.password:
        return False, "URL com credenciais não é permitida."
    if parsed.port not in (None, 443):
        return False, "Somente a porta HTTPS padrão (443) é permitida."
    host = (parsed.hostname or "").lower().rstrip(".")
    if host not in ALLOWED_UPDATE_HOSTS:
        return False, f"Origem não autorizada para atualização ({host})."
    if require_download_prefix and not raw.startswith(RELEASE_DOWNLOAD_PREFIX):
        return False, "Endereço de pacote fora do repositório oficial."
    return True, ""


def _resolve_public_host(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ips = []
    for item in infos:
        ip_str = item[4][0]
        if not _is_public_ip(ip_str):
            raise ValueError(f"Endereco nao publico bloqueado: {ip_str}")
        if ip_str not in ips:
            ips.append(ip_str)
    if not ips:
        raise ValueError("Nao foi possivel resolver o host oficial de atualizacao")
    return ips


class _PinnedUpdateRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, max_redirects: int = MAX_REDIRECTS):
        self._count = 0
        self._max = max_redirects

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._count += 1
        if self._count > self._max:
            raise urllib.error.URLError("Muitos redirecionamentos na atualização.")
        ok, err = validate_update_url(newurl, require_download_prefix=False)
        if not ok:
            raise urllib.error.URLError(err)
        host = (urllib.parse.urlsplit(newurl).hostname or "").lower().rstrip(".")
        _resolve_public_host(host)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_bytes(url: str, max_bytes: int, timeout: float = 12.0, require_download_prefix: bool = False) -> bytes:
    ok, err = validate_update_url(url, require_download_prefix=require_download_prefix)
    if not ok:
        raise ValueError(err)
    host = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
    _resolve_public_host(host)

    ctx = ssl.create_default_context()
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ctx),
        _PinnedUpdateRedirectHandler(MAX_REDIRECTS),
    )
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "ChulapitoPCBridge-Updater/2.0",
            "Accept": "application/vnd.github+json" if host == "api.github.com" else "*/*",
        },
    )
    with opener.open(req, timeout=timeout) as resp:
        final_url = resp.geturl()
        ok_final, err_final = validate_update_url(final_url, require_download_prefix=False)
        if not ok_final:
            raise ValueError(err_final)
        chunks = []
        total = 0
        while True:
            buf = resp.read(65536)
            if not buf:
                break
            total += len(buf)
            if total > max_bytes:
                raise ValueError("Arquivo de atualização acima do limite de segurança.")
            chunks.append(buf)
        return b"".join(chunks)


def parse_sha256sums(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in str(text or "").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = _SHA256_LINE_RE.fullmatch(s)
        if not m:
            continue
        digest, fname = m.group(1).lower(), Path(m.group(2)).name
        out[fname] = digest
    return out


def _sha256_file(path: Path) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            buf = f.read(65536)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0o170000
    return mode == 0o120000


def _validate_zip_member_rel(raw_name: str) -> str:
    if "\x00" in raw_name or any(ord(c) < 32 for c in raw_name):
        raise ValueError("Nome de arquivo inválido dentro do pacote.")
    norm = raw_name.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise ValueError("Caminho absoluto bloqueado dentro do pacote.")
    parts = [p for p in norm.split("/") if p != ""]
    if any(p == ".." for p in parts):
        raise ValueError("Tentativa de sair da pasta (zip-slip) bloqueada.")
    if not parts:
        return ""
    top = parts[0]
    if top.lower() in {n.lower() for n in PROTECTED_TOP_NAMES}:
        raise ValueError(f"Pacote bloqueado por tentar alterar arquivo protegido: {top}")
    if top not in UPDATABLE_DIRS and top not in UPDATABLE_FILES:
        # Ignora arquivos extras de documentacao na raiz (ex.: LICENSE, README.md) ou bloqueia se forem desconhecidos perigosos
        if len(parts) == 1 and top in ("LICENSE", "README.md", "README.en.md"):
            return ""
        raise ValueError(f"Caminho fora da lista permitida no pacote: {top}")
    return "/".join(parts)


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> Path:
    """Extrai zip com protecao contra zip-slip, symlinks, zip-bomb e arquivos protegidos."""
    dest_dir = Path(dest_dir).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    total_bytes = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ValueError("Pacote excede o limite de arquivos permitidos.")
        for info in infos:
            if _is_zip_symlink(info):
                raise ValueError("Links simbólicos não são permitidos no pacote de atualização.")
            rel = _validate_zip_member_rel(info.filename)
            if not rel:
                continue
            if info.is_dir():
                target = (dest_dir / rel).resolve()
                if not target.is_relative_to(dest_dir):
                    raise ValueError("Caminho fora do staging bloqueado.")
                target.mkdir(parents=True, exist_ok=True)
                continue
            total_bytes += info.file_size
            if total_bytes > MAX_UNCOMPRESSED_BYTES:
                raise ValueError("Tamanho descomprimido excede o limite de segurança.")
            target = (dest_dir / rel).resolve()
            if not target.is_relative_to(dest_dir):
                raise ValueError("Caminho fora do staging bloqueado.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    return dest_dir


def _copy_allowlisted_tree(src_root: Path, dst_root: Path) -> None:
    for d in UPDATABLE_DIRS:
        sdir = src_root / d
        if sdir.is_dir():
            ddir = dst_root / d
            if ddir.exists():
                shutil.rmtree(ddir, ignore_errors=False)
            shutil.copytree(sdir, ddir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for fname in UPDATABLE_FILES:
        sf = src_root / fname
        if sf.is_file():
            df = dst_root / fname
            tmp = df.with_suffix(df.suffix + ".upd_tmp")
            shutil.copy2(sf, tmp)
            os.replace(str(tmp), str(df))


def _validate_staged_tree(staged_root: Path) -> None:
    for req in ("VERSION", "bridge/server.py", "web/painel.html", "web/sw.js"):
        if not (staged_root / req).is_file():
            raise ValueError(f"Pacote incompleto: faltando {req}.")
    bridge_dir = staged_root / "bridge"
    for py_file in bridge_dir.glob("*.py"):
        src = py_file.read_text(encoding="utf-8-sig")
        ast.parse(src, filename=str(py_file))


def _default_self_verify(base_dir: Path) -> tuple[bool, str]:
    """Compila bridge/*.py e executa server.py --self-check em porta efemera isolada."""
    bridge_dir = base_dir / "bridge"
    try:
        for py_file in bridge_dir.glob("*.py"):
            py_compile.compile(str(py_file), doraise=True)
        server_py = bridge_dir / "server.py"
        env = os.environ.copy()
        env["CHULAPITO_DISABLE_WAKE_HOOKS"] = "1"
        env["CHULAPITO_DISABLE_AMBIENT"] = "1"
        env["CHULAPITO_DISABLE_UPDATE_CHECK"] = "1"
        res = subprocess.run(
            [sys.executable, str(server_py), "--self-check"],
            cwd=str(base_dir),
            capture_output=True,
            text=True,
            timeout=15,
            shell=False,
            stdin=subprocess.DEVNULL,
            env=env,
            creationflags=CREATE_NO_WINDOW,
        )
        if res.returncode == 0:
            return True, "ok"
        return False, "A verificação automática pós-atualização falhou."
    except Exception:
        return False, "Erro ao verificar os arquivos após a atualização."


class BridgeUpdater:
    def __init__(
        self,
        base_dir: Path,
        current_version: str | None = None,
        data_dir: Path | None = None,
        backups_dir: Path | None = None,
        on_restart_fn=None,
    ):
        self.base_dir = Path(base_dir).resolve()
        self.data_dir = Path(data_dir).resolve() if data_dir else self.base_dir
        self.backups_dir = Path(backups_dir).resolve() if backups_dir else (self.data_dir / "backups")
        self.current_version = str(current_version or read_version(self.base_dir)).lstrip("vV")
        self._on_restart_fn = on_restart_fn
        self._lock = threading.Lock()
        self._updating = False
        self._cache: dict | None = None
        self._cache_at = 0.0
        self._cache_ttl = 900.0

    def _select_release_assets(self, rel_json: dict) -> tuple[dict | None, dict | None]:
        assets = rel_json.get("assets") or []
        zip_asset = None
        sums_asset = None
        for a in assets:
            name = str(a.get("name") or "")
            low = name.lower()
            if low == "sha256sums.txt":
                sums_asset = a
            elif low.endswith(".zip") and "windows" in low and "setup" not in low:
                zip_asset = a
        if not zip_asset:
            for a in assets:
                name = str(a.get("name") or "").lower()
                if name.endswith(".zip") and "setup" not in name:
                    zip_asset = a
                    break
        return zip_asset, sums_asset

    def get_cached_summary(self) -> dict:
        c = self._cache or {}
        return {
            "versao_atual": self.current_version,
            "versao_mais_nova": c.get("versao_mais_nova"),
            "disponivel": bool(c.get("disponivel", False)),
            "verificado_em": c.get("verificado_em"),
            "atualizando": self._updating,
        }

    def check_for_update(self, force: bool = False, fetch_json_fn=None) -> dict:
        now = time.monotonic()
        if not force and self._cache and (now - self._cache_at) < self._cache_ttl:
            return dict(self._cache)

        if os.environ.get("CHULAPITO_DISABLE_UPDATE_CHECK") == "1" and fetch_json_fn is None:
            res = {
                "ok": True,
                "disponivel": False,
                "versao_atual": self.current_version,
                "versao_mais_nova": self.current_version,
                "notas": "",
                "verificado_em": datetime.datetime.now().strftime("%H:%M"),
                "mensagem": "Verificação automática desativada neste ambiente.",
            }
            self._cache = res
            self._cache_at = now
            return dict(res)

        try:
            if fetch_json_fn is not None:
                rel = fetch_json_fn()
            else:
                raw = _fetch_bytes(RELEASE_API_URL, MAX_METADATA_BYTES, timeout=8.0)
                rel = json.loads(raw.decode("utf-8"))
        except Exception:
            return {
                "ok": True,
                "disponivel": False,
                "offline": True,
                "versao_atual": self.current_version,
                "versao_mais_nova": None,
                "notas": "",
                "verificado_em": datetime.datetime.now().strftime("%H:%M"),
                "mensagem": "Não foi possível verificar novidades agora. Confira sua conexão e tente mais tarde.",
            }

        tag = str(rel.get("tag_name") or "").strip()
        cur_sv = parse_semver(self.current_version)
        lat_sv = parse_semver(tag)
        zip_asset, sums_asset = self._select_release_assets(rel)
        disponivel = bool(cur_sv and lat_sv and lat_sv > cur_sv and zip_asset and sums_asset)
        notas = str(rel.get("body") or "").strip()[:600]
        latest_clean = tag.lstrip("vV") if lat_sv else None

        res = {
            "ok": True,
            "disponivel": disponivel,
            "versao_atual": self.current_version,
            "versao_mais_nova": latest_clean,
            "tem_pacote": bool(zip_asset and sums_asset),
            "pacote_nome": str(zip_asset.get("name")) if zip_asset else None,
            "pacote_url": str(zip_asset.get("browser_download_url")) if zip_asset else None,
            "sums_url": str(sums_asset.get("browser_download_url")) if sums_asset else None,
            "notas": notas,
            "release_url": str(rel.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases"),
            "verificado_em": datetime.datetime.now().strftime("%H:%M"),
            "mensagem": (
                f"Nova versão v{latest_clean} disponível! A atualização faz backup automático antes de aplicar."
                if disponivel
                else f"Você já está na versão mais recente (v{self.current_version})."
            ),
        }
        self._cache = res
        self._cache_at = now
        return dict(res)

    def start_background_check(self, delay_sec: float = 10.0) -> None:
        if os.environ.get("CHULAPITO_DISABLE_UPDATE_CHECK") == "1":
            return

        def _worker():
            time.sleep(max(1.0, float(delay_sec)))
            try:
                self.check_for_update(force=True)
            except Exception:
                pass

        t = threading.Thread(target=_worker, name="chulapito-update-check", daemon=True)
        t.start()

    def _prune_old_update_backups(self, keep: int = 3) -> None:
        if not self.backups_dir.exists():
            return
        dirs = sorted(
            [p for p in self.backups_dir.iterdir() if p.is_dir() and p.name.startswith("pre-update-")],
            key=lambda p: p.name,
            reverse=True,
        )
        for old in dirs[keep:]:
            shutil.rmtree(old, ignore_errors=True)

    def apply_update(
        self,
        release_info: dict | None = None,
        fetch_bytes_fn=None,
        verify_fn=None,
    ) -> tuple[int, dict]:
        """Baixa, valida SHA-256, faz backup, troca arquivos, verifica e faz rollback automatico se falhar."""
        with self._lock:
            if self._updating:
                return 409, {"ok": False, "error": "Já existe uma atualização em andamento."}
            self._updating = True

        staging_root = self.base_dir / ".update_staging"
        backup_dir = None
        swapped = False
        try:
            info = release_info if release_info is not None else self.check_for_update(force=True)
            if not info.get("disponivel"):
                return 400, {"ok": False, "error": info.get("mensagem") or "Nenhuma atualização disponível agora."}

            pkg_name = str(info.get("pacote_nome") or "")
            pkg_url = str(info.get("pacote_url") or "")
            sums_url = str(info.get("sums_url") or "")
            target_ver = str(info.get("versao_mais_nova") or "").lstrip("vV")

            if not pkg_name or not pkg_url or not sums_url:
                return 409, {"ok": False, "error": "A nova versão ainda não possui pacote verificável publicado."}

            if fetch_bytes_fn is None:
                ok_p, err_p = validate_update_url(pkg_url, require_download_prefix=True)
                ok_s, err_s = validate_update_url(sums_url, require_download_prefix=True)
                if not ok_p or not ok_s:
                    return 400, {"ok": False, "error": err_p or err_s}
                sums_bytes = _fetch_bytes(sums_url, MAX_CHECKSUMS_BYTES, timeout=12.0, require_download_prefix=True)
                zip_bytes = _fetch_bytes(pkg_url, MAX_PACKAGE_BYTES, timeout=60.0, require_download_prefix=True)
            else:
                sums_bytes = fetch_bytes_fn(sums_url)
                zip_bytes = fetch_bytes_fn(pkg_url)

            sums_map = parse_sha256sums(sums_bytes.decode("utf-8", errors="replace"))
            expected_sha = sums_map.get(Path(pkg_name).name)
            if not expected_sha:
                return 400, {"ok": False, "error": "Não encontrei a assinatura de integridade para este pacote. Atualização cancelada por segurança."}

            actual_sha = hashlib.sha256(zip_bytes).hexdigest().lower()
            if not hmac.compare_digest(actual_sha, expected_sha.lower()):
                return 400, {"ok": False, "error": "O pacote baixado não bate com a assinatura oficial. Atualização cancelada por segurança."}

            if staging_root.exists():
                shutil.rmtree(staging_root, ignore_errors=True)
            staging_root.mkdir(parents=True, exist_ok=True)
            zip_path = staging_root / "update.zip"
            zip_path.write_bytes(zip_bytes)

            extracted_dir = staging_root / "extracted"
            safe_extract_zip(zip_path, extracted_dir)
            _validate_staged_tree(extracted_dir)

            # Protege token.txt e config.json verificando hash antes e depois
            tok_candidates = [self.data_dir / "token.txt", self.base_dir / "token.txt"]
            cfg_candidates = [self.data_dir / "config.json", self.base_dir / "config.json"]
            pre_hashes = {str(p): _sha256_file(p) for p in tok_candidates + cfg_candidates if p.exists()}

            # Backup pre-atualizacao (NUNCA inclui token.txt nem config.json)
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            backup_dir = self.backups_dir / f"pre-update-{self.current_version}-{stamp}"
            backup_dir.mkdir(parents=True, exist_ok=True)
            _copy_allowlisted_tree(self.base_dir, backup_dir)

            # Troca arquivos permitidos
            swapped = True
            _copy_allowlisted_tree(extracted_dir, self.base_dir)

            # Confere VERSION, integridade de token/config e executa auto-checagem
            new_ver = read_version(self.base_dir)
            if target_ver and new_ver != target_ver:
                raise ValueError("A versão após extrair não confere com a versão esperada.")
            for path_str, old_hash in pre_hashes.items():
                if _sha256_file(Path(path_str)) != old_hash:
                    raise ValueError("Arquivo de configuração/chave sofreu alteração indevida.")

            verifier = verify_fn or _default_self_verify
            ok_ver, ver_msg = verifier(self.base_dir)
            if not ok_ver:
                raise ValueError(ver_msg or "Verificação pós-atualização falhou.")

            self.current_version = new_ver
            self._prune_old_update_backups(keep=3)
            if staging_root.exists():
                shutil.rmtree(staging_root, ignore_errors=True)
            self._cache = {
                "ok": True,
                "disponivel": False,
                "versao_atual": new_ver,
                "versao_mais_nova": new_ver,
                "verificado_em": datetime.datetime.now().strftime("%H:%M"),
                "mensagem": f"Atualizado para v{new_ver} com sucesso.",
            }
            self._cache_at = time.monotonic()

            if callable(self._on_restart_fn):
                threading.Thread(target=self._on_restart_fn, daemon=True).start()

            return 200, {
                "ok": True,
                "atualizado": True,
                "nova_versao": new_ver,
                "backup_nome": backup_dir.name,
                "reiniciando": bool(callable(self._on_restart_fn)),
                "message": f"Atualizado para a versão v{new_ver}! O painel vai reconectar sozinho em alguns segundos.",
            }
        except Exception as exc:
            rollback_ok = False
            if swapped and backup_dir and backup_dir.exists():
                try:
                    _copy_allowlisted_tree(backup_dir, self.base_dir)
                    rollback_ok = True
                except Exception:
                    rollback_ok = False
            if staging_root.exists():
                shutil.rmtree(staging_root, ignore_errors=True)
            if swapped:
                msg = (
                    "A atualização falhou, mas voltei automaticamente para a versão anterior com segurança."
                    if rollback_ok
                    else "A atualização falhou e precisará ser conferida manualmente."
                )
                return 500, {
                    "ok": False,
                    "rolled_back": rollback_ok,
                    "versao_atual": read_version(self.base_dir),
                    "error": msg,
                }
            return 400, {
                "ok": False,
                "rolled_back": False,
                "error": str(exc) if isinstance(exc, ValueError) else "Não foi possível baixar ou validar a atualização agora. Nada foi alterado.",
            }
        finally:
            with self._lock:
                self._updating = False
