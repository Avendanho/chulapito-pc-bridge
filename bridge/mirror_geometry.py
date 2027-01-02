"""Geometria multi-monitor, mapeamento exato de toque->SendInput e validacao de entrada do Espelho.

100% Python puro (zero Win32/ctypes) para testes deterministicos em qualquer ambiente.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

MIRROR_TARGETS = frozenset({"interno", "secundario", "ambos"})
TARGET_ALIASES = {"principal": "interno", "todos": "ambos"}
MIRROR_MODES = frozenset({"olhar", "controlar"})
MODE_ALIASES = {"assistir": "olhar"}
MIRROR_QUALITIES = frozenset({"automatico", "leve", "equilibrado", "nitido"})
QUALITY_ALIASES = {"auto": "automatico"}

MIRROR_MIN_MINUTES = 5
MIRROR_MAX_MINUTES = 60
MIRROR_DEFAULT_MINUTES = 30
MIRROR_MAX_SCROLL_STEP = 12
MIRROR_MAX_SCROLL_DELTA = 600

# Lista fechada de teclas fixas permitidas no teclado do espelho (nunca Win+R, Alt+F4 ou Ctrl+Alt+Del).
MIRROR_ALLOWED_KEYS = {
    "esc": (0x1B,),
    "enter": (0x0D,),
    "tab": (0x09,),
    "space": (0x20,),
    "f5": (0x74,),
    "backspace": (0x08,),
    "delete": (0x2E,),
    "home": (0x24,),
    "end": (0x23,),
    "page_up": (0x21,),
    "page_down": (0x22,),
    "left": (0x25,),
    "up": (0x26,),
    "right": (0x27,),
    "down": (0x28,),
    "browser_back": (0x12, 0x25),  # Alt+Left
}

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    def contains_pixel(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def clamp_pixel(self, x: int, y: int) -> tuple[int, int]:
        if self.width <= 0 or self.height <= 0:
            return (self.left, self.top)
        return (
            max(self.left, min(self.right - 1, int(x))),
            max(self.top, min(self.bottom - 1, int(y))),
        )

    def to_dict(self) -> dict:
        return {
            "left": int(self.left),
            "top": int(self.top),
            "right": int(self.right),
            "bottom": int(self.bottom),
            "width": int(self.width),
            "height": int(self.height),
        }


@dataclass(frozen=True)
class MirrorGeometry:
    target: str
    capture_rect: Rect
    virtual_screen: Rect
    active_monitors: tuple[dict, ...]


def normalize_mirror_target(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    s = raw.strip().lower()
    s = TARGET_ALIASES.get(s, s)
    return s if s in MIRROR_TARGETS else None


def normalize_mirror_mode(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    s = raw.strip().lower()
    s = MODE_ALIASES.get(s, s)
    return s if s in MIRROR_MODES else None


def normalize_mirror_quality(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    s = raw.strip().lower()
    s = QUALITY_ALIASES.get(s, s)
    return s if s in MIRROR_QUALITIES else None


def _rect_from_monitor(mon: dict) -> Rect:
    r = mon.get("rect") if isinstance(mon.get("rect"), dict) else mon
    left = int(r.get("left", 0))
    top = int(r.get("top", 0))
    if "right" in r and "bottom" in r:
        right = int(r["right"])
        bottom = int(r["bottom"])
    else:
        right = left + int(r.get("width", 0))
        bottom = top + int(r.get("height", 0))
    return Rect(left, top, right, bottom)


def resolve_mirror_geometry(
    monitors: list[dict],
    target: str = "interno",
    virtual_screen: dict | None = None,
) -> tuple[MirrorGeometry | None, str | None]:
    """Resolve retangulo de captura, tela virtual e metadados dos monitores ativos."""
    norm_t = normalize_mirror_target(target)
    if not norm_t:
        return None, "Escolha de monitor invalida."
    if not monitors:
        return None, "Nenhum monitor ativo foi detectado neste computador."

    parsed = []
    for idx, m in enumerate(monitors):
        rc = _rect_from_monitor(m)
        if rc.width <= 0 or rc.height <= 0:
            continue
        is_prim = bool(m.get("primary", False))
        parsed.append({
            "index": idx,
            "id": "interno" if is_prim else f"secundario",
            "label": "Tela do notebook" if is_prim else "2º monitor",
            "primary": is_prim,
            "rect": rc.to_dict(),
            "resolution": f"{rc.width}x{rc.height}",
            "scale_pct": int(m.get("scale_pct") or 100),
            "_rc": rc,
        })
    if not parsed:
        return None, "Nenhum monitor com resolucao valida foi detectado."

    # Garante exatamente um rotulo primario
    primary = next((m for m in parsed if m["primary"]), parsed[0])
    primary["primary"] = True
    primary["id"] = "interno"
    primary["label"] = "Tela do notebook"
    secondaries = [m for m in parsed if m is not primary]
    for s_idx, sm in enumerate(secondaries, start=2):
        sm["id"] = "secundario" if s_idx == 2 else f"secundario_{s_idx}"
        sm["label"] = "2º monitor" if s_idx == 2 else f"{s_idx}º monitor"

    if isinstance(virtual_screen, dict) and virtual_screen.get("width", 0) > 0 and virtual_screen.get("height", 0) > 0:
        vx = int(virtual_screen.get("left", 0))
        vy = int(virtual_screen.get("top", 0))
        vs = Rect(vx, vy, vx + int(virtual_screen["width"]), vy + int(virtual_screen["height"]))
    else:
        vs = Rect(
            min(m["_rc"].left for m in parsed),
            min(m["_rc"].top for m in parsed),
            max(m["_rc"].right for m in parsed),
            max(m["_rc"].bottom for m in parsed),
        )

    if norm_t == "interno":
        cap = primary["_rc"]
        chosen = [primary]
    elif norm_t == "secundario":
        if not secondaries:
            return None, "Apenas a tela do notebook foi detectada agora."
        cap = secondaries[0]["_rc"]
        chosen = [secondaries[0]]
    else:  # "ambos"
        if not secondaries:
            return None, "Apenas a tela do notebook foi detectada agora."
        chosen = sorted(parsed, key=lambda m: (m["_rc"].left, m["_rc"].top))
        cap = Rect(
            min(m["_rc"].left for m in chosen),
            min(m["_rc"].top for m in chosen),
            max(m["_rc"].right for m in chosen),
            max(m["_rc"].bottom for m in chosen),
        )

    clean_chosen = []
    cw = max(1, cap.width)
    ch = max(1, cap.height)
    for m in chosen:
        rc = m["_rc"]
        clean_chosen.append({
            "id": m["id"],
            "label": m["label"],
            "primary": m["primary"],
            "rect": dict(m["rect"]),
            "resolution": m["resolution"],
            "scale_pct": m["scale_pct"],
            "rel_rect": {
                "x": (rc.left - cap.left) / cw,
                "y": (rc.top - cap.top) / ch,
                "w": rc.width / cw,
                "h": rc.height / ch,
            },
        })

    return MirrorGeometry(
        target=norm_t,
        capture_rect=cap,
        virtual_screen=vs,
        active_monitors=tuple(clean_chosen),
    ), None


def is_valid_norm_coord(v: object) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    fv = float(v)
    return math.isfinite(fv) and 0.0 <= fv <= 1.0


def normalized_to_physical_pixel(
    geom: MirrorGeometry,
    nx: float,
    ny: float,
    clamp_dead_zone: bool = True,
) -> tuple[int, int, bool]:
    """Converte [0..1] da captura para pixel fisico exato no espaco Windows (incluindo X/Y negativos)."""
    if not is_valid_norm_coord(nx) or not is_valid_norm_coord(ny):
        raise ValueError("Coordenadas fora do intervalo permitido (0.0 a 1.0).")
    fnx = float(nx)
    fny = float(ny)
    cr = geom.capture_rect
    px = cr.left + int(round(fnx * max(0, cr.width - 1)))
    py = cr.top + int(round(fny * max(0, cr.height - 1)))

    rects = [_rect_from_monitor(m) for m in geom.active_monitors]
    if any(r.contains_pixel(px, py) for r in rects):
        return px, py, False

    if not clamp_dead_zone or not rects:
        return px, py, True

    best_pt = rects[0].clamp_pixel(px, py)
    best_dist = (best_pt[0] - px) ** 2 + (best_pt[1] - py) ** 2
    for r in rects[1:]:
        cand = r.clamp_pixel(px, py)
        d = (cand[0] - px) ** 2 + (cand[1] - py) ** 2
        if d < best_dist:
            best_dist = d
            best_pt = cand
    return best_pt[0], best_pt[1], True


def physical_pixel_to_sendinput_abs(px: int, py: int, virtual_screen: Rect) -> tuple[int, int]:
    """Converte pixel fisico para coordenadas absolutas [0..65535] de SendInput VIRTUALDESK."""
    px_c, py_c = virtual_screen.clamp_pixel(px, py)
    vx, vy = virtual_screen.left, virtual_screen.top
    vw, vh = virtual_screen.width, virtual_screen.height
    abs_x = max(0, min(65535, int(round((px_c - vx) * 65535 / max(1, vw - 1)))))
    abs_y = max(0, min(65535, int(round((py_c - vy) * 65535 / max(1, vh - 1)))))
    return abs_x, abs_y


def _is_strict_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def validate_mirror_input_payload(action: str, payload: dict, max_text_chars: int = 2000) -> tuple[bool, str, dict]:
    """Valida estritamente cada acao de mouse/toque/teclado do Espelho."""
    if not isinstance(payload, dict):
        return False, "Dados de entrada invalidos.", {}

    # Remove campo 'command' se vier de POST /command
    clean_in = {k: v for k, v in payload.items() if k not in ("command", "type")}

    if action == "move":
        if set(clean_in.keys()) - {"x", "y"}:
            return False, "Campos extras nao permitidos.", {}
        if not is_valid_norm_coord(clean_in.get("x")) or not is_valid_norm_coord(clean_in.get("y")):
            return False, "Coordenadas invalidas (use valores entre 0 e 1).", {}
        return True, "", {"x": float(clean_in["x"]), "y": float(clean_in["y"])}

    if action == "click":
        if set(clean_in.keys()) - {"x", "y", "botao", "button", "duplo", "double"}:
            return False, "Campos extras nao permitidos.", {}
        if not is_valid_norm_coord(clean_in.get("x")) or not is_valid_norm_coord(clean_in.get("y")):
            return False, "Coordenadas invalidas (use valores entre 0 e 1).", {}
        btn = str(clean_in.get("botao", clean_in.get("button", "left"))).strip().lower()
        if btn not in ("left", "right"):
            return False, "Botao do mouse invalido.", {}
        duplo = clean_in.get("duplo", clean_in.get("double", False))
        if not isinstance(duplo, bool):
            return False, "Campo duplo deve ser verdadeiro ou falso.", {}
        return True, "", {"x": float(clean_in["x"]), "y": float(clean_in["y"]), "botao": btn, "duplo": duplo}

    if action == "drag":
        if set(clean_in.keys()) - {"x", "y", "fase", "phase", "botao", "button"}:
            return False, "Campos extras nao permitidos.", {}
        fase = str(clean_in.get("fase", clean_in.get("phase", ""))).strip().lower()
        if fase not in ("start", "move", "end"):
            return False, "Fase de arrasto invalida.", {}
        btn = str(clean_in.get("botao", clean_in.get("button", "left"))).strip().lower()
        if btn not in ("left", "right"):
            return False, "Botao do mouse invalido.", {}
        out: dict = {"fase": fase, "botao": btn}
        if fase in ("start", "move") or ("x" in clean_in or "y" in clean_in):
            if not is_valid_norm_coord(clean_in.get("x")) or not is_valid_norm_coord(clean_in.get("y")):
                return False, "Coordenadas invalidas para arrastar.", {}
            out["x"] = float(clean_in["x"])
            out["y"] = float(clean_in["y"])
        return True, "", out

    if action == "scroll":
        if set(clean_in.keys()) - {"x", "y", "delta", "dx", "dy"}:
            return False, "Campos extras nao permitidos.", {}
        out = {}
        if "x" in clean_in or "y" in clean_in:
            if not is_valid_norm_coord(clean_in.get("x")) or not is_valid_norm_coord(clean_in.get("y")):
                return False, "Coordenadas invalidas para rolagem.", {}
            out["x"] = float(clean_in["x"])
            out["y"] = float(clean_in["y"])
        if "delta" in clean_in:
            d = clean_in["delta"]
            if not _is_strict_int(d) or d == 0 or not (-MIRROR_MAX_SCROLL_STEP <= d <= MIRROR_MAX_SCROLL_STEP):
                return False, f"Rolagem deve ser inteiro entre -{MIRROR_MAX_SCROLL_STEP} e {MIRROR_MAX_SCROLL_STEP}.", {}
            out["dy"] = d * 120
            out["dx"] = 0
        else:
            dy = clean_in.get("dy", 0)
            dx = clean_in.get("dx", 0)
            if not _is_strict_int(dy) or not _is_strict_int(dx):
                return False, "Rolagem deve usar numeros inteiros.", {}
            if dy == 0 and dx == 0:
                return False, "Informe o valor da rolagem.", {}
            if abs(dy) > MIRROR_MAX_SCROLL_DELTA or abs(dx) > MIRROR_MAX_SCROLL_DELTA:
                return False, "Valor de rolagem acima do limite seguro.", {}
            out["dy"] = dy
            out["dx"] = dx
        return True, "", out

    if action == "text":
        if set(clean_in.keys()) - {"texto", "enviar_enter"}:
            return False, "Campos extras nao permitidos.", {}
        txt = clean_in.get("texto")
        if not isinstance(txt, str) or not txt:
            return False, "Digite um texto antes de enviar.", {}
        if len(txt) > max_text_chars:
            return False, f"Texto acima do limite de {max_text_chars} caracteres.", {}
        if _CTRL_RE.search(txt):
            return False, "Texto contem caracteres de controle nao permitidos.", {}
        enter = clean_in.get("enviar_enter", False)
        if not isinstance(enter, bool):
            return False, "Campo enviar_enter deve ser verdadeiro ou falso.", {}
        return True, "", {"texto": txt, "enviar_enter": enter}

    if action == "key":
        if set(clean_in.keys()) - {"tecla", "key"}:
            return False, "Campos extras nao permitidos.", {}
        k = str(clean_in.get("tecla", clean_in.get("key", ""))).strip().lower()
        if k not in MIRROR_ALLOWED_KEYS:
            return False, "Tecla nao permitida pelo teclado seguro do espelho.", {}
        return True, "", {"tecla": k, "vks": MIRROR_ALLOWED_KEYS[k]}

    return False, "Acao de controle desconhecida.", {}
