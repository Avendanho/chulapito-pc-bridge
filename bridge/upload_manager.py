"""Gerenciador seguro de destino de arquivos enviados pelo celular + desfazer da sessao.

100% Python stdlib. Bloqueia executaveis/scripts/dupla extensao, confina pasta_marcada
dentro de %USERPROFILE%, valida magic bytes em abrir_agora e so desfaz arquivos
enviados nesta sessao com SHA-256 intacto.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import secrets
import threading
import time
from pathlib import Path

UPLOAD_DESTINATIONS = frozenset({"downloads", "desktop", "pasta_marcada", "abrir_agora"})
OPEN_NOW_SAFE_EXTENSIONS = frozenset({
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".txt", ".mp4", ".mp3", ".wav",
})
ACTIVE_UNSAFE_EXTENSIONS = frozenset({
    ".svg", ".html", ".htm", ".mht", ".mhtml", ".xml", ".chm", ".iso", ".img", ".vhd", ".vhdx",
})
_UNSAFE_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_UPLOAD_ID_RE = re.compile(r"^upl_[0-9a-f]{12}$")
_MAX_SESSION_UPLOADS = 30
FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

_MAGIC_CHECKS = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".pdf": (b"%PDF-",),
    ".wav": (b"RIFF",),
    ".mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"),
}


def get_windows_desktop_dir() -> Path:
    """Resolve a Area de Trabalho real do Windows (inclui redirecionamento OneDrive)."""
    if os.name == "nt":
        try:
            class _GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", ctypes.c_ulong),
                    ("Data2", ctypes.c_ushort),
                    ("Data3", ctypes.c_ushort),
                    ("Data4", ctypes.c_ubyte * 8),
                ]
            # FOLDERID_Desktop {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
            fid = _GUID(0xB4BFCC3A, 0xDB2C, 0x424C, (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41))
            shell32 = ctypes.WinDLL("shell32")
            ole32 = ctypes.WinDLL("ole32")
            path_ptr = ctypes.c_wchar_p()
            hr = shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(path_ptr))
            if hr == 0 and path_ptr.value:
                res = Path(path_ptr.value)
                ole32.CoTaskMemFree(path_ptr)
                if res.is_dir():
                    return res
        except Exception:
            pass
    home = Path.home()
    for cand in (home / "OneDrive" / "Área de Trabalho", home / "OneDrive" / "Desktop", home / "Desktop"):
        if cand.is_dir():
            return cand
    return home / "Downloads"


def _is_reparse_point(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        if os.name == "nt":
            attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
            if attrs != 0xFFFFFFFF and (attrs & FILE_ATTRIBUTE_REPARSE_POINT):
                return True
    except Exception:
        pass
    return False


def scrub_display_path(path: Path | str | None) -> str:
    if not path:
        return ""
    s = str(path)
    s = re.sub(r"(?i)[A-Z]:\\Users\\[^\\/\s]+", "%USERPROFILE%", s)
    return s[:120]


def validate_marked_folder(raw_path: str, bridge_dirs: list[Path], home_dir: Path | None = None) -> tuple[bool, str, Path | None]:
    """Confina pasta_marcada estritamente dentro de %USERPROFILE%, sem links/pastas de sistema."""
    text = str(raw_path or "").strip()
    if not text or len(text) > 260 or "\x00" in text:
        return False, "Informe um caminho de pasta valido.", None
    if ".." in text.replace("\\", "/").split("/"):
        return False, "O caminho nao pode conter '..'.", None

    expanded = os.path.expandvars(text)
    target = Path(expanded)
    if not target.is_absolute():
        return False, "Use o caminho completo da pasta.", None
    if not target.exists() or not target.is_dir():
        return False, "Essa pasta nao existe neste notebook.", None

    if _is_reparse_point(target):
        return False, "Por seguranca, atalhos e links simbolicos nao sao permitidos como destino.", None

    try:
        resolved = target.resolve(strict=True)
    except OSError:
        return False, "Nao foi possivel validar a pasta escolhida.", None

    user_home = (home_dir or Path.home()).resolve()
    try:
        resolved.relative_to(user_home)
    except ValueError:
        return False, "Por seguranca, a pasta marcada deve ficar dentro da sua pasta pessoal do Windows.", None

    # Bloqueia pastas sensiveis e a propria pasta da ponte
    low = str(resolved).lower()
    banned_fragments = (
        "\\windows\\", "\\program files", "\\programdata",
        "\\appdata\\local\\microsoft\\windows\\start menu",
        "\\appdata\\roaming\\microsoft\\windows\\start menu",
        "\\.ssh", "\\.gemini",
    )
    if any(b in low for b in banned_fragments):
        return False, "Essa pasta e protegida pelo sistema e nao pode receber envios.", None
    for bdir in bridge_dirs:
        try:
            bd = Path(bdir).resolve()
            if resolved == bd or bd in resolved.parents or resolved in bd.parents:
                return False, "Nao e permitido usar a pasta interna da ponte como destino.", None
        except Exception:
            pass

    return True, "", resolved


def validate_safe_open_bytes(ext: str, content: bytes) -> tuple[bool, str]:
    """Confere se o conteudo corresponde a um formato seguro nao executavel."""
    ext_low = ext.lower()
    if ext_low not in OPEN_NOW_SAFE_EXTENSIONS:
        return False, "Esse tipo de arquivo pode ser salvo, mas nao aberto automaticamente por seguranca."
    if content.startswith(b"MZ") or content.startswith(b"\x7fELF"):
        return False, "Conteudo executavel detectado e bloqueado."
    head = content[:64].lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html", b"<script", b"<svg")):
        return False, "Conteudo ativo (HTML/SVG/script) bloqueado para abertura automatica."
    if ext_low == ".webp":
        if not (len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"):
            return False, "Arquivo WebP invalido."
    elif ext_low == ".mp4":
        if not (len(content) >= 12 and content[4:8] == b"ftyp"):
            return False, "Arquivo MP4 invalido."
    elif ext_low == ".txt":
        try:
            content[:4096].decode("utf-8")
        except UnicodeDecodeError:
            return False, "Arquivo de texto com codificacao invalida."
    elif ext_low in _MAGIC_CHECKS:
        if not any(content.startswith(sig) for sig in _MAGIC_CHECKS[ext_low]):
            return False, f"O conteudo do arquivo nao corresponde ao formato {ext_low}."
    return True, ""


def sanitize_filename(raw_name: str, blocked_exts: frozenset[str] | set[str]) -> tuple[bool, str, str]:
    base = Path(str(raw_name or "").replace("\\", "/")).name.strip()
    if not base or base in (".", ".."):
        return False, "Nome de arquivo invalido.", ""
    safe = _UNSAFE_NAME_RE.sub("_", base).strip(". ")
    if not safe:
        return False, "Nome de arquivo invalido.", ""
    suffixes = [s.lower() for s in Path(safe).suffixes]
    for sfx in suffixes:
        if sfx in blocked_exts:
            return False, f"Extensao bloqueada por seguranca ({sfx}).", ""
    return True, "", safe


class UploadDestinationManager:
    """Resolve destinos seguros, valida abrir_agora e gerencia desfazer da sessao."""

    def __init__(
        self,
        downloads_dir: Path,
        blocked_exts: frozenset[str] | set[str],
        bridge_dirs: list[Path],
        marked_dir: str = "",
        desktop_dir_fn=None,
        open_file_fn=None,
    ):
        self.downloads_dir = Path(downloads_dir)
        self.blocked_exts = frozenset(e.lower() for e in blocked_exts)
        self.bridge_dirs = list(bridge_dirs)
        self._desktop_dir_fn = desktop_dir_fn or get_windows_desktop_dir
        self._open_file_fn = open_file_fn or (lambda p: os.startfile(str(p)))
        self._marked_dir_raw = str(marked_dir or "").strip()
        self._lock = threading.Lock()
        self._session_uploads: dict[str, dict] = {}

    def set_marked_dir(self, raw_path: str, home_dir: Path | None = None) -> tuple[int, dict]:
        if not str(raw_path or "").strip():
            self._marked_dir_raw = ""
            return 200, {"ok": True, "pasta_marcada": "", "message": "Pasta marcada removida."}
        ok, err, resolved = validate_marked_folder(raw_path, self.bridge_dirs, home_dir=home_dir)
        if not ok or resolved is None:
            return 400, {"ok": False, "error": err}
        self._marked_dir_raw = str(resolved)
        return 200, {
            "ok": True,
            "pasta_marcada": scrub_display_path(resolved),
            "pasta_marcada_abs": str(resolved),
            "message": "Pasta marcada configurada com segurança.",
        }

    def get_destinations_info(self) -> dict:
        marked_ok = False
        marked_label = ""
        if self._marked_dir_raw:
            ok, _, resolved = validate_marked_folder(self._marked_dir_raw, self.bridge_dirs)
            if ok and resolved:
                marked_ok = True
                marked_label = scrub_display_path(resolved)
        with self._lock:
            undoable = [
                {
                    "upload_id": uid,
                    "nome": rec["name"],
                    "destino": rec["dest_id"],
                    "size_bytes": rec["size"],
                }
                for uid, rec in list(self._session_uploads.items())[-10:]
            ]
        return {
            "ok": True,
            "destinos": [
                {"id": "downloads", "label": "Downloads\\Chulapito", "disponivel": True},
                {"id": "desktop", "label": "Área de trabalho", "disponivel": True},
                {"id": "pasta_marcada", "label": marked_label or "Pasta marcada", "disponivel": marked_ok},
                {"id": "abrir_agora", "label": "Abrir agora (seguro)", "disponivel": True},
            ],
            "pasta_marcada_configurada": marked_ok,
            "pasta_marcada": marked_label,
            "extensoes_abrir_agora": sorted(OPEN_NOW_SAFE_EXTENSIONS),
            "recentes_desfazer": undoable,
        }

    def _choose_root(self, dest_id: str) -> tuple[bool, str, Path | None]:
        if dest_id == "downloads" or dest_id == "abrir_agora":
            self.downloads_dir.mkdir(parents=True, exist_ok=True)
            return True, "", self.downloads_dir
        if dest_id == "desktop":
            d = Path(self._desktop_dir_fn())
            d.mkdir(parents=True, exist_ok=True)
            return True, "", d
        if dest_id == "pasta_marcada":
            if not self._marked_dir_raw:
                return False, "Nenhuma pasta marcada foi configurada ainda.", None
            return validate_marked_folder(self._marked_dir_raw, self.bridge_dirs)
        return False, "Destino de arquivo invalido.", None

    def save_upload(
        self,
        raw_filename: str,
        content: bytes,
        destination: str = "downloads",
        confirm_open: bool = False,
    ) -> tuple[int, dict]:
        dest_id = str(destination or "downloads").strip().lower()
        if dest_id not in UPLOAD_DESTINATIONS:
            return 400, {"ok": False, "error": "Destino de envio nao permitido."}

        ok_n, err_n, safe_name = sanitize_filename(raw_filename, self.blocked_exts)
        if not ok_n:
            return 400, {"ok": False, "error": err_n}

        suffixes = [s.lower() for s in Path(safe_name).suffixes]
        final_ext = suffixes[-1] if suffixes else ""
        if dest_id == "abrir_agora":
            if len(suffixes) > 1 or final_ext in ACTIVE_UNSAFE_EXTENSIONS:
                return 400, {"ok": False, "error": "Por seguranca, este arquivo nao pode ser aberto automaticamente."}
            ok_m, err_m = validate_safe_open_bytes(final_ext, content)
            if not ok_m:
                return 400, {"ok": False, "error": err_m}
            if not confirm_open:
                return 409, {
                    "ok": False,
                    "needs_confirmation": True,
                    "nome": safe_name,
                    "message": f"Confirmar abertura de {safe_name} no notebook?",
                }

        ok_r, err_r, root = self._choose_root(dest_id)
        if not ok_r or root is None:
            return 400, {"ok": False, "error": err_r}

        target = root / safe_name
        stem = target.stem
        suf = target.suffix
        counter = 1
        while target.exists():
            target = root / f"{stem}_{counter}{suf}"
            counter += 1

        tmp = target.with_name(f".{target.name}.tmp")
        try:
            tmp.write_bytes(content)
            os.replace(str(tmp), str(target))
        except OSError:
            tmp.unlink(missing_ok=True)
            return 500, {"ok": False, "error": "Nao consegui salvar o arquivo no destino escolhido."}

        digest = hashlib.sha256(content).hexdigest()
        upl_id = "upl_" + secrets.token_hex(6)
        with self._lock:
            self._session_uploads[upl_id] = {
                "path": target.resolve(),
                "allowed_root": root.resolve(),
                "sha256": digest,
                "size": len(content),
                "name": target.name,
                "dest_id": dest_id,
                "created_at": time.monotonic(),
            }
            while len(self._session_uploads) > _MAX_SESSION_UPLOADS:
                oldest = next(iter(self._session_uploads))
                self._session_uploads.pop(oldest, None)

        opened = False
        if dest_id == "abrir_agora":
            try:
                self._open_file_fn(target)
                opened = True
            except Exception:
                opened = False

        label_map = {
            "downloads": "Downloads\\Chulapito",
            "desktop": "Área de trabalho",
            "pasta_marcada": "pasta marcada",
            "abrir_agora": "Downloads\\Chulapito",
        }
        msg = f"Arquivo salvo em {label_map[dest_id]}."
        if dest_id == "abrir_agora":
            msg = f"Arquivo salvo e aberto no notebook." if opened else "Arquivo salvo, mas o Windows nao abriu automaticamente."
        return 200, {
            "ok": True,
            "upload_id": upl_id,
            "filename": target.name,
            "destino": dest_id,
            "size_bytes": len(content),
            "aberto": opened,
            "pode_desfazer": True,
            "message": msg,
        }

    def open_uploaded_safe(self, upload_id: str) -> tuple[int, dict]:
        uid = str(upload_id or "").strip()
        if not _UPLOAD_ID_RE.fullmatch(uid):
            return 400, {"ok": False, "error": "Identificador de arquivo invalido."}
        with self._lock:
            rec = self._session_uploads.get(uid)
        if not rec:
            return 404, {"ok": False, "error": "Arquivo nao encontrado nesta sessao."}
        path: Path = rec["path"]
        if not path.is_file() or _is_reparse_point(path):
            return 404, {"ok": False, "error": "Arquivo indisponivel."}
        suffixes = [s.lower() for s in path.suffixes]
        if len(suffixes) > 1 or not suffixes or suffixes[-1] not in OPEN_NOW_SAFE_EXTENSIONS:
            return 400, {"ok": False, "error": "Por seguranca, este tipo de arquivo nao pode ser aberto pela ponte."}
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != rec["sha256"]:
            return 409, {"ok": False, "error": "O arquivo foi modificado depois do envio."}
        ok_m, err_m = validate_safe_open_bytes(suffixes[-1], data)
        if not ok_m:
            return 400, {"ok": False, "error": err_m}
        try:
            self._open_file_fn(path)
        except Exception:
            return 500, {"ok": False, "error": "Nao foi possivel abrir o arquivo agora."}
        return 200, {"ok": True, "message": f"{path.name} aberto no notebook."}

    def undo_upload(self, upload_id: str) -> tuple[int, dict]:
        uid = str(upload_id or "").strip()
        if not _UPLOAD_ID_RE.fullmatch(uid):
            return 400, {"ok": False, "error": "Identificador de envio invalido."}
        with self._lock:
            rec = self._session_uploads.get(uid)
        if not rec:
            return 404, {"ok": False, "error": "Este envio nao esta disponivel para desfazer."}

        path: Path = rec["path"]
        root: Path = rec["allowed_root"]
        try:
            path.resolve().relative_to(root.resolve())
        except ValueError:
            return 403, {"ok": False, "error": "Caminho fora da pasta permitida."}
        if _is_reparse_point(path):
            return 403, {"ok": False, "error": "Nao e permitido apagar links simbolicos."}
        if not path.is_file():
            with self._lock:
                self._session_uploads.pop(uid, None)
            return 404, {"ok": False, "error": "O arquivo ja foi movido ou apagado."}

        try:
            cur_bytes = path.read_bytes()
        except OSError:
            return 500, {"ok": False, "error": "Nao foi possivel conferir o arquivo antes de desfazer."}
        if len(cur_bytes) != rec["size"] or hashlib.sha256(cur_bytes).hexdigest() != rec["sha256"]:
            return 409, {"ok": False, "error": "O arquivo foi alterado depois do envio e nao sera apagado automaticamente."}

        try:
            path.unlink()
        except OSError:
            return 500, {"ok": False, "error": "Nao foi possivel apagar o arquivo (talvez ele esteja aberto em algum app)."}
        with self._lock:
            self._session_uploads.pop(uid, None)
        return 200, {"ok": True, "message": f"Envio desfeito: {rec['name']} foi removido."}
