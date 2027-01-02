"""Single source of truth for Chulapito PC Bridge version and release metadata."""

from pathlib import Path

VERSION = "2.0.0"
GITHUB_REPO = "Avendanho/chulapito-pc-bridge"


def read_version(base_dir: Path | None = None) -> str:
    """Lê o arquivo VERSION na raiz do projeto quando disponível."""
    if base_dir is None:
        base_dir = Path(__file__).resolve().parent.parent
    ver_file = Path(base_dir) / "VERSION"
    if ver_file.exists():
        try:
            text = ver_file.read_text(encoding="utf-8-sig").strip()
            if text:
                return text.lstrip("vV")
        except OSError:
            pass
    return VERSION
