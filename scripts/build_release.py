"""Empacotador reproduzivel do Chulapito PC Bridge (ZIP portatil + Setup EXE nativo + SHA256SUMS.txt).

Zero dependencias externas: usa apenas Python stdlib + csc.exe nativo do Windows.
Embute o Python 3.12.10 Embeddable oficial (assinado pela PSF) com SHA-256 verificado.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
NORMALIZED_ZIP_DT = (2026, 1, 1, 0, 0, 0)

EMBED_PYTHON_VERSION = "3.12.10"
EMBED_PYTHON_URL = f"https://www.python.org/ftp/python/{EMBED_PYTHON_VERSION}/python-{EMBED_PYTHON_VERSION}-embed-amd64.zip"
EMBED_PYTHON_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"

ALLOWED_ZIP_DIRS = ("bridge", "web", "scripts")
ALLOWED_ZIP_FILES = ("VERSION", "config.example.json", "LICENSE", "README.md")
FORBIDDEN_NAMES = frozenset({
    "token.txt",
    "config.json",
    "historico.json",
    "debug.keystore",
    "release.keystore",
    ".env",
    "backups",
    "data",
})

_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


def read_repo_version() -> str:
    ver = (REPO_ROOT / "VERSION").read_text(encoding="utf-8-sig").strip().lstrip("vV")
    if not _SEMVER_RE.fullmatch(ver):
        raise SystemExit(f"VERSION invalido: {ver!r}")
    return ver


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            buf = f.read(65536)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest().lower()


def _iter_allowlisted_files() -> list[tuple[Path, str]]:
    items: list[tuple[Path, str]] = []
    for fname in ALLOWED_ZIP_FILES:
        p = REPO_ROOT / fname
        if p.is_file():
            items.append((p, fname))
    for dname in ALLOWED_ZIP_DIRS:
        dpath = REPO_ROOT / dname
        if not dpath.is_dir():
            continue
        for f in sorted(dpath.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(REPO_ROOT).as_posix()
            parts = rel.split("/")
            if "__pycache__" in parts or f.suffix.lower() in (".pyc", ".pyo", ".log", ".tmp"):
                continue
            if any(part.lower() in FORBIDDEN_NAMES for part in parts):
                raise SystemExit(f"Arquivo proibido encontrado durante empacotamento: {rel}")
            items.append((f, rel))
    items.sort(key=lambda t: t[1])
    return items


def _add_file_deterministic(zf: zipfile.ZipFile, src: Path, arcname: str) -> None:
    zi = zipfile.ZipInfo(arcname, date_time=NORMALIZED_ZIP_DT)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = 0o644 << 16
    zf.writestr(zi, src.read_bytes())


def build_mirror_helper(out_exe: Path) -> Path:
    csc = _find_csc_exe()
    if not csc:
        raise SystemExit("csc.exe (.NET Framework 4.x) nao encontrado neste Windows.")
    cs_src = REPO_ROOT / "installer" / "ChulapitoMirrorHelper.cs"
    if not cs_src.is_file():
        raise SystemExit("installer/ChulapitoMirrorHelper.cs ausente.")
    out_exe.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(csc),
        "/nologo",
        "/optimize+",
        "/unsafe",
        "/platform:x64",
        "/target:exe",
        f"/out:{out_exe}",
        "/r:System.dll",
        "/r:System.Core.dll",
        "/r:System.Drawing.dll",
        str(cs_src),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, shell=False)
    if res.returncode != 0:
        raise SystemExit(f"Falha ao compilar ChulapitoMirrorHelper.exe:\n{res.stdout}\n{res.stderr}")
    return out_exe


def build_portable_zip(out_zip: Path, extra_files: list[tuple[Path, str]] | None = None) -> Path:
    items = _iter_allowlisted_files()
    if extra_files:
        items.extend(extra_files)
    items.sort(key=lambda t: t[1])
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for src, arcname in items:
            _add_file_deterministic(zf, src, arcname)
    return out_zip


def _fetch_embed_python(cache_dir: Path) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"python-{EMBED_PYTHON_VERSION}-embed-amd64.zip"
    if cached.exists() and _sha256_file(cached) == EMBED_PYTHON_SHA256:
        return cached
    print(f"Baixando Python {EMBED_PYTHON_VERSION} Embeddable oficial...", flush=True)
    tmp = cached.with_suffix(".zip.tmp")
    req = urllib.request.Request(EMBED_PYTHON_URL, headers={"User-Agent": "ChulapitoPCBridge-Builder/2.0"})
    with urllib.request.urlopen(req, timeout=60) as resp, tmp.open("wb") as out:
        shutil.copyfileobj(resp, out)
    actual = _sha256_file(tmp)
    if actual != EMBED_PYTHON_SHA256:
        tmp.unlink(missing_ok=True)
        raise SystemExit(
            f"SHA-256 divergente para Python Embeddable!\n"
            f"  esperado: {EMBED_PYTHON_SHA256}\n"
            f"  obtido:   {actual}"
        )
    os.replace(str(tmp), str(cached))
    return cached


def _build_setup_payload_zip(base_zip: Path, out_payload: Path, embed_py_zip: Path | None) -> Path:
    with zipfile.ZipFile(out_payload, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as dst:
        with zipfile.ZipFile(base_zip, "r") as src:
            for info in sorted(src.infolist(), key=lambda i: i.filename):
                zi = zipfile.ZipInfo(info.filename, date_time=NORMALIZED_ZIP_DT)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = 0o644 << 16
                dst.writestr(zi, src.read(info.filename))
        if embed_py_zip is not None:
            with zipfile.ZipFile(embed_py_zip, "r") as pyz:
                for info in sorted(pyz.infolist(), key=lambda i: i.filename):
                    if info.is_dir():
                        continue
                    data = pyz.read(info.filename)
                    # Configura python312._pth para enxergar ..\bridge mantendo isolamento
                    if info.filename.lower().endswith("._pth"):
                        lines = [ln.strip() for ln in data.decode("utf-8", errors="replace").splitlines() if ln.strip()]
                        if "..\\bridge" not in lines:
                            lines.append("..\\bridge")
                        data = ("\r\n".join(lines) + "\r\n").encode("utf-8")
                    zi = zipfile.ZipInfo(f"python/{info.filename}", date_time=NORMALIZED_ZIP_DT)
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    zi.external_attr = 0o644 << 16
                    dst.writestr(zi, data)
    return out_payload


def _png_to_ico(png_path: Path, ico_path: Path) -> bool:
    """Empacota PNG 192x192 em container .ico valido (suportado pelo Windows Vista+)."""
    if not png_path.is_file():
        return False
    png_bytes = png_path.read_bytes()
    header = struct.pack("<HHH", 0, 1, 1)  # reserved, type=ICO, count=1
    entry = struct.pack("<BBBBHHII", 192, 192, 0, 0, 1, 32, len(png_bytes), 22)
    ico_path.write_bytes(header + entry + png_bytes)
    return True


def _find_csc_exe() -> Path | None:
    if os.name != "nt":
        return None
    fw_root = Path(r"C:\Windows\Microsoft.NET\Framework64")
    if fw_root.exists():
        cands = sorted(fw_root.glob("v4.0*/csc.exe"), reverse=True)
        if cands:
            return cands[0]
    w = shutil.which("csc.exe")
    return Path(w) if w else None


def build_setup_exe(base_zip: Path, out_exe: Path, embed_py_zip: Path | None) -> Path:
    csc = _find_csc_exe()
    if not csc:
        raise SystemExit("csc.exe (.NET Framework 4.x) nao encontrado neste Windows.")
    cs_src = REPO_ROOT / "installer" / "ChulapitoSetup.cs"
    manifest = REPO_ROOT / "installer" / "app.manifest"
    with tempfile.TemporaryDirectory(prefix="chu_build_") as td:
        tmp = Path(td)
        payload = tmp / "payload.zip"
        _build_setup_payload_zip(base_zip, payload, embed_py_zip)
        hash_file = tmp / "payload.sha256"
        hash_file.write_text(_sha256_file(payload), encoding="ascii")
        ico_file = tmp / "chulapito.ico"
        has_ico = _png_to_ico(REPO_ROOT / "web" / "icons" / "icon-192.png", ico_file)

        cmd = [
            str(csc),
            "/nologo",
            "/optimize+",
            "/target:winexe",
            "/platform:x64",
            f"/out:{out_exe}",
            f"/win32manifest:{manifest}",
            "/r:System.dll",
            "/r:System.Core.dll",
            "/r:System.Drawing.dll",
            "/r:System.Windows.Forms.dll",
            "/r:System.IO.Compression.dll",
            "/r:System.IO.Compression.FileSystem.dll",
            f"/resource:{payload},payload.zip",
            f"/resource:{hash_file},payload.sha256",
        ]
        if has_ico:
            cmd.append(f"/win32icon:{ico_file}")
        cmd.append(str(cs_src))

        res = subprocess.run(cmd, capture_output=True, text=True, shell=False)
        if res.returncode != 0:
            raise SystemExit(f"Falha ao compilar ChulapitoSetup.exe:\n{res.stdout}\n{res.stderr}")
    return out_exe


def write_and_verify_sums(out_dir: Path, files: list[Path]) -> Path:
    sums_path = out_dir / "SHA256SUMS.txt"
    lines = [f"{_sha256_file(f)}  {f.name}" for f in sorted(files, key=lambda p: p.name)]
    sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return sums_path


def verify_artifacts(out_dir: Path, ver: str) -> None:
    sums_path = out_dir / "SHA256SUMS.txt"
    if not sums_path.is_file():
        raise SystemExit("SHA256SUMS.txt ausente.")
    expected = {}
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, fname = line.split(None, 1)
        expected[fname.strip()] = digest.strip().lower()
    if not expected:
        raise SystemExit("SHA256SUMS.txt vazio.")
    for fname, exp_sha in expected.items():
        fp = out_dir / fname
        if not fp.is_file():
            raise SystemExit(f"Artefato listado ausente: {fname}")
        act = _sha256_file(fp)
        if act != exp_sha:
            raise SystemExit(f"SHA-256 invalido para {fname}: {act} != {exp_sha}")

    # Audita ZIP contra segredos/proibidos
    zip_path = out_dir / f"ChulapitoPCBridge-{ver}-Windows-x64.zip"
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        required = (
            "VERSION",
            "bridge/server.py",
            "bridge/onboarding.py",
            "bridge/updater.py",
            "bridge/mirror_geometry.py",
            "bridge/mirror_system.py",
            "bridge/mirror_stream.py",
            "bridge/ps5_bridge.py",
            "bridge/dualsense_hid.py",
            "bridge/clipboard_image.py",
            "bridge/upload_manager.py",
            "bridge/window_layouts.py",
            "bridge/monitor_ddc.py",
            "bridge/mp4_muxer.py",
            "bridge/replay_buffer.py",
            "bridge/phone_cam.py",
            "bridge/travel_tab.py",
            "bridge/screen_summary.py",
            "bridge/physical_triggers.py",
            "web/painel.html",
            "web/sw.js",
        )
        for req in required:
            if req not in names:
                raise SystemExit(f"Arquivo obrigatorio ausente no ZIP: {req}")
        if os.name == "nt" and "bridge/bin/ChulapitoMirrorHelper.exe" not in names:
            raise SystemExit("Helper nativo bridge/bin/ChulapitoMirrorHelper.exe ausente no ZIP!")
        for n in names:
            parts = n.replace("\\", "/").split("/")
            if any(p.lower() in FORBIDDEN_NAMES for p in parts):
                raise SystemExit(f"Arquivo proibido dentro do ZIP: {n}")
            if ".." in parts or n.startswith("/"):
                raise SystemExit(f"Caminho inseguro no ZIP: {n}")
    print(f"VERIFICACAO OK: {len(expected)} artefatos validos em {out_dir}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Empacotador Chulapito PC Bridge")
    parser.add_argument("--out", default=str(REPO_ROOT / "dist"))
    parser.add_argument("--skip-python-download", action="store_true")
    parser.add_argument("--skip-exe", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args(argv)

    ver = read_repo_version()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    zip_path = out_dir / f"ChulapitoPCBridge-{ver}-Windows-x64.zip"
    with tempfile.TemporaryDirectory(prefix="chu_helper_") as htd:
        extra_files: list[tuple[Path, str]] = []
        if os.name == "nt" and _find_csc_exe() is not None:
            helper_exe = Path(htd) / "ChulapitoMirrorHelper.exe"
            build_mirror_helper(helper_exe)
            extra_files.append((helper_exe, "bridge/bin/ChulapitoMirrorHelper.exe"))
        build_portable_zip(zip_path, extra_files=extra_files)
    artifacts = [zip_path]

    if not args.skip_exe and os.name == "nt":
        embed_zip = None
        if not args.skip_python_download:
            cache_dir = Path(tempfile.gettempdir()) / "chulapito-py-cache"
            embed_zip = _fetch_embed_python(cache_dir)
        exe_path = out_dir / f"ChulapitoPCBridge-Setup-{ver}-Windows-x64.exe"
        build_setup_exe(zip_path, exe_path, embed_zip)
        artifacts.append(exe_path)

    write_and_verify_sums(out_dir, artifacts)
    if args.verify:
        verify_artifacts(out_dir, ver)
    for a in artifacts:
        print(f"BUILT {a.name} ({a.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
