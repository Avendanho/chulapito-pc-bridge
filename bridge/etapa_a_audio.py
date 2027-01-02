"""Modulos multiplataforma da Etapa A (stdlib pura, zero Win32/COM no topo):
- EQ_PROFILES: 8 perfis acusticos Soundcore P40i verificados contra clipping (pico combinado + Preamp <= -0.5 dBFS)
- strip_mac_and_pnp: sanitizador de MACs Bluetooth e IDs crus PnP/MMDevice
- PeaceEqualizerManager: escrita segura em peace.txt com escopo P40i A2DP, backup write-once e som por contexto
- AudioSessionRegistry: mapeamento opaco out_<hex> / app_<hex> e validacao estrita
- build_batteries_report: relatorio unificado honesto (notebook, fone, controle, celular)
"""

import datetime
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import threading

EQ_PROFILE_ORDER = (
    "padrao",
    "grave_forte",
    "pagode_ao_vivo",
    "voz_podcast",
    "jogo",
    "cinema",
    "foco",
    "neutro",
)

EQ_PROFILES = {
    "padrao": {
        "id": "padrao",
        "label": "Padrão",
        "sub": "Equilibrado",
        "peace_name": "P40i - Padrao",
        "preamp_db": -4.1,
        "bands": (
            ("LSC", 85, -2.5, 0.70),
            ("PK", 60, -3.0, 0.80),
            ("PK", 140, -2.0, 1.10),
            ("PK", 250, 2.5, 1.10),
            ("PK", 550, 3.0, 1.00),
            ("PK", 1000, 1.0, 1.40),
            ("PK", 2200, -1.0, 1.50),
            ("PK", 3800, 2.0, 1.80),
            ("PK", 7500, -3.5, 1.40),
            ("HSC", 10000, -2.0, 0.70),
        ),
    },
    "grave_forte": {
        "id": "grave_forte",
        "label": "Grave forte",
        "sub": "Submundo e phonk",
        "peace_name": "P40i - Grave Forte",
        "preamp_db": -6.0,
        "bands": (
            ("LSC", 75, 3.5, 0.70),
            ("PK", 42, 2.5, 1.20),
            ("PK", 135, -2.5, 1.20),
            ("PK", 240, -2.0, 1.30),
            ("PK", 550, 1.5, 1.10),
            ("PK", 1200, 0.5, 1.40),
            ("PK", 2800, 2.0, 1.60),
            ("PK", 4800, 2.5, 1.80),
            ("PK", 8000, -2.5, 1.60),
            ("HSC", 11000, -1.5, 0.70),
        ),
    },
    "pagode_ao_vivo": {
        "id": "pagode_ao_vivo",
        "label": "Pagode ao vivo",
        "sub": "Percussão e palco",
        "peace_name": "P40i - Pagode ao Vivo",
        "preamp_db": -4.1,
        "bands": (
            ("LSC", 70, -3.0, 0.70),
            ("PK", 95, 1.5, 1.50),
            ("PK", 180, -1.5, 1.40),
            ("PK", 320, 2.5, 1.10),
            ("PK", 700, 2.0, 1.10),
            ("PK", 1500, 1.5, 1.30),
            ("PK", 3000, 3.0, 1.50),
            ("PK", 5200, 2.0, 1.80),
            ("PK", 8000, -3.0, 1.60),
            ("HSC", 11000, 0.5, 0.70),
        ),
    },
    "voz_podcast": {
        "id": "voz_podcast",
        "label": "Voz e podcast",
        "sub": "Diálogo nítido",
        "peace_name": "P40i - Voz e Podcast",
        "preamp_db": -5.0,
        "bands": (
            ("LSC", 110, -6.5, 0.70),
            ("PK", 160, -3.5, 1.20),
            ("PK", 300, 1.0, 1.20),
            ("PK", 650, 2.0, 1.10),
            ("PK", 1400, 2.5, 1.20),
            ("PK", 2800, 3.5, 1.40),
            ("PK", 4200, 2.0, 1.80),
            ("PK", 6800, -3.5, 2.20),
            ("PK", 8500, -3.5, 1.80),
            ("HSC", 10500, -4.0, 0.70),
        ),
    },
    "jogo": {
        "id": "jogo",
        "label": "Jogo",
        "sub": "Passos e espacial",
        "peace_name": "P40i - Jogo",
        "preamp_db": -5.2,
        "bands": (
            ("LSC", 100, -5.5, 0.70),
            ("PK", 65, -2.5, 1.00),
            ("PK", 220, -1.5, 1.20),
            ("PK", 500, 1.5, 1.10),
            ("PK", 1200, 1.5, 1.30),
            ("PK", 2600, 3.0, 1.50),
            ("PK", 4200, 3.5, 1.60),
            ("PK", 6200, 2.0, 2.00),
            ("PK", 8200, -3.5, 1.80),
            ("HSC", 11000, -2.0, 0.70),
        ),
    },
    "cinema": {
        "id": "cinema",
        "label": "Cinema",
        "sub": "Diálogo e impacto",
        "peace_name": "P40i - Cinema",
        "preamp_db": -3.6,
        "bands": (
            ("LSC", 65, 1.5, 0.70),
            ("PK", 45, 1.5, 1.20),
            ("PK", 140, -3.5, 1.10),
            ("PK", 300, 1.5, 1.10),
            ("PK", 700, 1.5, 1.10),
            ("PK", 1800, 2.5, 1.30),
            ("PK", 3400, 2.5, 1.60),
            ("PK", 6500, -1.5, 1.60),
            ("PK", 8200, -3.0, 1.60),
            ("HSC", 11000, -1.5, 0.70),
        ),
    },
    "foco": {
        "id": "foco",
        "label": "Foco",
        "sub": "Suave, sem fadiga",
        "peace_name": "P40i - Foco",
        "preamp_db": -2.9,
        "bands": (
            ("LSC", 95, -4.5, 0.70),
            ("PK", 70, -2.5, 0.90),
            ("PK", 220, 1.5, 1.00),
            ("PK", 550, 2.0, 1.00),
            ("PK", 1100, 1.0, 1.30),
            ("PK", 2400, -1.5, 1.40),
            ("PK", 4200, -1.5, 1.50),
            ("PK", 7500, -4.5, 1.40),
            ("PK", 9500, -3.0, 1.60),
            ("HSC", 11000, -3.5, 0.70),
        ),
    },
    "neutro": {
        "id": "neutro",
        "label": "Neutro",
        "sub": "Desligado / plano",
        "peace_name": "P40i - Neutro",
        "preamp_db": 0.0,
        "bands": (),
    },
}

CONTEXT_SCENES = frozenset({"modo_jogo", "modo_cinema", "modo_foco", "modo_ps5"})
DEFAULT_CONTEXT_MAP = {
    "modo_jogo": "jogo",
    "modo_cinema": "cinema",
    "modo_foco": "foco",
    "modo_ps5": "jogo",
}
OUTPUT_CATEGORIES = frozenset({"fone", "monitor", "notebook"})
APP_GROUPS = frozenset({"spotify", "discord", "jogo", "navegador"})
APP_GROUP_LABELS = {
    "spotify": "Spotify",
    "discord": "Discord",
    "jogo": "Jogo",
    "navegador": "Navegador",
}

OUT_ID_RE = re.compile(r"^out_[0-9a-f]{12}$")
APP_ID_RE = re.compile(r"^app_[0-9a-f]{12}$")
GUID_BRACE_RE = re.compile(r"\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}")
MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
DEV_HEX_RE = re.compile(r"DEV_[0-9A-Fa-f]{12}", re.IGNORECASE)
PNP_PREFIX_RE = re.compile(r"(?:BTHENUM|BTHLEDEVICE|BTHLE|SWD\\MMDEVAPI)\\[^\s,;\"']*", re.IGNORECASE)
MMDEV_ID_RE = re.compile(r"\{\d+\.\d+\.\d+\.\d+\}\.\{[0-9A-Fa-f-]+\}")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")

BACKUP_FILENAMES = ("peace.txt", "peace.ini", "Last Configuration.peace", "config.txt")
LOW_BATTERY_PCT = 20
CRITICAL_BATTERY_PCT = 10


def strip_mac_and_pnp(text, max_len=120):
    """Remove caracteres de controle, enderecos MAC e IDs crus PnP/MMDevice."""
    if text is None:
        return ""
    s = str(text)
    s = CTRL_RE.sub(" ", s)
    s = PNP_PREFIX_RE.sub("", s)
    s = MMDEV_ID_RE.sub("", s)
    s = DEV_HEX_RE.sub("", s)
    s = MAC_RE.sub("", s)
    s = GUID_BRACE_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip(" -·,;")
    return s[:max_len]


def _atomic_write_text(path, text, encoding="utf-8"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding=encoding)
    os.replace(tmp, path)


def _atomic_write_json(path, data):
    _atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _safe_child(parent_dir, filename):
    parent_res = Path(parent_dir).resolve()
    target = (parent_res / filename).resolve()
    if target.parent != parent_res:
        raise ValueError("caminho fora do diretorio permitido")
    return target


def list_eq_profiles_public():
    return [
        {
            "id": EQ_PROFILES[k]["id"],
            "label": EQ_PROFILES[k]["label"],
            "sub": EQ_PROFILES[k]["sub"],
            "preamp_db": EQ_PROFILES[k]["preamp_db"],
        }
        for k in EQ_PROFILE_ORDER
    ]


def validate_eq_slug(slug):
    if not isinstance(slug, str) or slug not in EQ_PROFILES:
        return None
    return slug


DEFAULT_P40I_SCOPE = "soundcore P40i Fones de ouvido; soundcore P40i Headphones"


def build_peace_txt(profile_spec, device_scope=DEFAULT_P40I_SCOPE):
    """Monta arquivo peace.txt (ASCII puro, CRLF, escopo restrito ao A2DP render para nao afetar o microfone)."""
    safe_scope = CTRL_RE.sub(" ", str(device_scope or DEFAULT_P40I_SCOPE)).strip()
    if not safe_scope or safe_scope.lower() == "all":
        safe_scope = DEFAULT_P40I_SCOPE
    lines = [
        f"Device: {safe_scope}",
        "Channel: all",
        f"Preamp: {profile_spec['preamp_db']:.1f} dB",
    ]
    for idx, (ftype, fc, gain, q) in enumerate(profile_spec["bands"], start=1):
        lines.append(f"Filter {idx}: ON {ftype} Fc {fc} Hz Gain {gain:.1f} dB Q {q:.2f}")
    return "\r\n".join(lines) + "\r\n"


def build_peace_ini_content(profile_spec, device_scope=DEFAULT_P40I_SCOPE):
    """Monta arquivo .peace compativel com Peace Equalizer (Filter2=14 LSC, Filter=15 HSC)."""
    safe_scope = CTRL_RE.sub(" ", str(device_scope or DEFAULT_P40I_SCOPE)).strip()
    bands = profile_spec["bands"]
    freqs = []
    gains = []
    quals = []
    filters = []
    for idx, (ftype, fc, gain, q) in enumerate(bands, start=1):
        freqs.append(f"Frequency{idx}={fc}")
        gains.append(f"Gain{idx}={gain}")
        quals.append(f"Quality{idx}={q}")
        if ftype == "LSC":
            filters.append(f"Filter{idx}=14")
        elif ftype == "HSC":
            filters.append(f"Filter{idx}=15")
    if not bands:
        freqs.append("Frequency1=1000")
        gains.append("Gain1=0")
        quals.append("Quality1=1.41")

    parts = ["[Frequencies]"] + freqs + ["[Gains]"] + gains + ["[Qualities]"] + quals
    if filters:
        parts.append("[Filters]")
        parts.extend(filters)
    parts.extend([
        "[General]",
        f"PreAmp={profile_spec['preamp_db']}",
        f"Device={safe_scope}",
        "[Speakers]",
        "SpeakerId0=0",
        "SpeakerTargets0=all",
        "SpeakerName0=All",
        "SpeakerId1=1",
        "SpeakerTargets1=L",
        "SpeakerName1=Left",
        "SpeakerId2=2",
        "SpeakerTargets2=R",
        "SpeakerName2=Right",
    ])
    return "\n".join(parts) + "\n"


def update_peace_ini_selection(existing_text, selected_name, on_off=1):
    """Atualiza apenas Selected Configuration e OnOff em peace.ini preservando todas as demais chaves."""
    lines = existing_text.splitlines() if existing_text else ["[General]"]
    found_sel = False
    found_onoff = False
    out = []
    in_general = False
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if in_general:
                if not found_sel:
                    out.append(f"Selected Configuration={selected_name}")
                    found_sel = True
                if not found_onoff:
                    out.append(f"OnOff={int(on_off)}")
                    found_onoff = True
            in_general = s.lower() == "[general]"
            out.append(line)
            continue
        if in_general and s.startswith("Selected Configuration="):
            out.append(f"Selected Configuration={selected_name}")
            found_sel = True
            continue
        if in_general and s.startswith("OnOff="):
            out.append(f"OnOff={int(on_off)}")
            found_onoff = True
            continue
        out.append(line)
    if in_general:
        if not found_sel:
            out.append(f"Selected Configuration={selected_name}")
        if not found_onoff:
            out.append(f"OnOff={int(on_off)}")
    elif not found_sel:
        out.extend(["[General]", f"Selected Configuration={selected_name}", f"OnOff={int(on_off)}"])
    return "\n".join(out) + "\n"


class PeaceEqualizerManager:
    """Gerencia perfis Soundcore P40i no Peace/Equalizer APO com backup original write-once."""

    def __init__(self, config_dir=None, backup_dir=None, state_path=None):
        self.config_dir = Path(config_dir) if config_dir else None
        self.backup_dir = Path(backup_dir) if backup_dir else None
        self.state_path = Path(state_path) if state_path else None
        self._lock = threading.RLock()
        self._state = {
            "perfil_ativo": "padrao",
            "contexto_ativo": False,
            "mapa": dict(DEFAULT_CONTEXT_MAP),
            "atualizado_em": "",
        }
        self._load_state()

    def _load_state(self):
        if not self.state_path or not self.state_path.exists():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            with self._lock:
                prof = validate_eq_slug(raw.get("perfil_ativo"))
                if prof:
                    self._state["perfil_ativo"] = prof
                if isinstance(raw.get("contexto_ativo"), bool):
                    self._state["contexto_ativo"] = raw["contexto_ativo"]
                raw_map = raw.get("mapa")
                if isinstance(raw_map, dict):
                    clean_map = dict(DEFAULT_CONTEXT_MAP)
                    for sc, sl in raw_map.items():
                        if sc in CONTEXT_SCENES and validate_eq_slug(sl):
                            clean_map[sc] = sl
                    self._state["mapa"] = clean_map
                if isinstance(raw.get("atualizado_em"), str):
                    self._state["atualizado_em"] = raw["atualizado_em"][:32]
        except Exception:
            pass

    def _save_state_locked(self):
        if not self.state_path:
            return
        try:
            _atomic_write_json(self.state_path, self._state)
        except Exception:
            pass

    def is_available(self):
        if not self.config_dir or not self.config_dir.is_dir():
            return False
        try:
            return _safe_child(self.config_dir, "config.txt").exists() or _safe_child(self.config_dir, "peace.txt").exists()
        except Exception:
            return False

    def has_original_backup(self):
        if not self.backup_dir:
            return False
        return (self.backup_dir / "original_backup.json").exists()

    def _ensure_first_backup_locked(self):
        if not self.backup_dir or not self.config_dir:
            return False, "diretorio de backup nao configurado"
        marker = self.backup_dir / "original_backup.json"
        if marker.exists():
            return True, "backup original ja existente"
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        copied = []
        for fname in BACKUP_FILENAMES:
            src = _safe_child(self.config_dir, fname)
            if src.exists() and src.is_file():
                dst = _safe_child(self.backup_dir, fname)
                shutil.copy2(src, dst)
                copied.append(fname)
        _atomic_write_json(
            marker,
            {
                "criado_em": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "arquivos": copied,
            },
        )
        return True, "backup original criado"

    def _format_device_scope(self, endpoint_raw_id=None, endpoint_name=None):
        """Usa exclusivamente {GUID} do endpoint A2DP render (oficial no Equalizer APO: imune a idioma/parenteses)."""
        if endpoint_raw_id:
            m = GUID_BRACE_RE.search(str(endpoint_raw_id))
            if m:
                guid = m.group(0).lower()
                if self._state.get("last_p40i_guid") != guid:
                    self._state["last_p40i_guid"] = guid
                    self._save_state_locked()
                return guid
        saved_guid = self._state.get("last_p40i_guid")
        if isinstance(saved_guid, str) and GUID_BRACE_RE.fullmatch(saved_guid.strip()):
            return saved_guid.strip().lower()
        return DEFAULT_P40I_SCOPE

    def apply_profile(self, slug, endpoint_raw_id=None, endpoint_name=None, p40i_connected=True, peace_gui_open=False):
        valid = validate_eq_slug(slug)
        if not valid:
            return 400, {"ok": False, "error": "perfil de equalizador invalido"}
        spec = EQ_PROFILES[valid]

        with self._lock:
            self._state["perfil_ativo"] = valid
            self._state["atualizado_em"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._save_state_locked()

            if not self.is_available():
                return 200, {
                    "ok": True,
                    "disponivel": False,
                    "aplicado_no_peace": False,
                    "perfil": valid,
                    "label": spec["label"],
                    "preamp_db": spec["preamp_db"],
                    "p40i_conectado": bool(p40i_connected),
                    "backup_existe": self.has_original_backup(),
                    "message": f"Perfil {spec['label']} salvo, mas o Equalizer APO/Peace nao foi encontrado neste computador.",
                }

            ok_bkp, bkp_msg = self._ensure_first_backup_locked()
            if not ok_bkp:
                return 500, {"ok": False, "error": f"falha ao criar backup de seguranca do Peace: {bkp_msg}"}

            try:
                scope = self._format_device_scope(endpoint_raw_id, endpoint_name)
                peace_txt = build_peace_txt(spec, device_scope=scope)
                peace_preset_txt = build_peace_ini_content(spec, device_scope=scope)

                # Escrita direta em peace.txt para disparar hot-reload imediato do Equalizer APO
                target_txt = _safe_child(self.config_dir, "peace.txt")
                target_txt.write_bytes(peace_txt.encode("ascii", errors="ignore"))

                preset_path = _safe_child(self.config_dir, f"{spec['peace_name']}.peace")
                _atomic_write_text(preset_path, peace_preset_txt, encoding="utf-8")

                last_cfg_path = _safe_child(self.config_dir, "Last Configuration.peace")
                _atomic_write_text(last_cfg_path, peace_preset_txt, encoding="utf-8")

                peace_ini_path = _safe_child(self.config_dir, "peace.ini")
                existing_ini = peace_ini_path.read_text(encoding="utf-8", errors="replace") if peace_ini_path.exists() else ""
                new_ini = update_peace_ini_selection(existing_ini, spec["peace_name"], on_off=(0 if valid == "neutro" else 1))
                _atomic_write_text(peace_ini_path, new_ini, encoding="utf-8")
            except Exception as exc:
                return 500, {"ok": False, "error": f"nao foi possivel aplicar perfil no Peace: {strip_mac_and_pnp(exc, 80)}"}

            msg = f"Perfil {spec['label']} aplicado com pré-amplificação segura ({spec['preamp_db']:.1f} dB)."
            if not p40i_connected:
                msg = f"Perfil {spec['label']} salvo. O Soundcore P40i está desconectado agora; fará efeito quando o fone conectar."
            elif peace_gui_open:
                msg += " A janela do Peace está aberta: o áudio já atualizou, mas os sliders só atualizam se você reabrir o Peace."

            return 200, {
                "ok": True,
                "disponivel": True,
                "aplicado_no_peace": True,
                "perfil": valid,
                "label": spec["label"],
                "preamp_db": spec["preamp_db"],
                "p40i_conectado": bool(p40i_connected),
                "peace_gui_open": bool(peace_gui_open),
                "backup_existe": self.has_original_backup(),
                "message": msg,
            }

    def restore_original_backup(self):
        with self._lock:
            if not self.has_original_backup():
                return 404, {"ok": False, "error": "nenhum backup original do Peace encontrado ainda"}
            if not self.config_dir or not self.config_dir.is_dir():
                return 404, {"ok": False, "error": "pasta do Equalizer APO/Peace nao encontrada"}
            try:
                marker = json.loads((self.backup_dir / "original_backup.json").read_text(encoding="utf-8"))
                arquivos = marker.get("arquivos", [])
                restored = []
                for fname in BACKUP_FILENAMES:
                    if fname not in arquivos:
                        continue
                    src = _safe_child(self.backup_dir, fname)
                    dst = _safe_child(self.config_dir, fname)
                    if src.exists() and src.is_file():
                        data = src.read_bytes()
                        if fname == "peace.txt":
                            dst.write_bytes(data)
                        else:
                            tmp = dst.with_suffix(dst.suffix + ".tmp")
                            tmp.write_bytes(data)
                            os.replace(tmp, dst)
                        restored.append(fname)
            except Exception as exc:
                return 500, {"ok": False, "error": f"falha ao restaurar backup do Peace: {strip_mac_and_pnp(exc, 80)}"}
            self._state["perfil_ativo"] = "padrao"
            self._state["atualizado_em"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._save_state_locked()
            return 200, {
                "ok": True,
                "restaurados": restored,
                "perfil_ativo": "padrao",
                "message": "Configuração original do Peace restaurada com sucesso.",
            }

    def configure_context(self, ativo, mapa=None):
        if not isinstance(ativo, bool):
            return 400, {"ok": False, "error": "campo ativo deve ser booleano"}
        new_map = None
        if mapa is not None:
            if not isinstance(mapa, dict):
                return 400, {"ok": False, "error": "campo mapa deve ser um objeto"}
            new_map = dict(self._state["mapa"])
            for scene, slug in mapa.items():
                if scene not in CONTEXT_SCENES:
                    return 400, {"ok": False, "error": f"cena invalida para som por contexto: {scene}"}
                if not validate_eq_slug(slug):
                    return 400, {"ok": False, "error": f"perfil EQ invalido para cena {scene}"}
                new_map[scene] = slug
        with self._lock:
            self._state["contexto_ativo"] = ativo
            if new_map is not None:
                self._state["mapa"] = new_map
            self._state["atualizado_em"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._save_state_locked()
            return 200, {
                "ok": True,
                "contexto": self.get_context_state(),
                "message": (
                    "Som por contexto ligado: Jogo, Cinema e Foco ajustam o perfil do P40i."
                    if ativo
                    else "Som por contexto desligado: o perfil do P40i só muda quando você escolher."
                ),
            }

    def get_profile_for_scene(self, scene_name):
        with self._lock:
            if not self._state.get("contexto_ativo"):
                return None
            return self._state["mapa"].get(scene_name)

    def get_context_state(self):
        with self._lock:
            return {
                "ativo": bool(self._state.get("contexto_ativo", False)),
                "mapa": dict(self._state.get("mapa", DEFAULT_CONTEXT_MAP)),
            }

    def get_public_state(self, p40i_connected=False, peace_gui_open=False):
        with self._lock:
            active_id = self._state.get("perfil_ativo", "padrao")
            spec = EQ_PROFILES.get(active_id, EQ_PROFILES["padrao"])
            return {
                "disponivel": self.is_available(),
                "perfil_ativo": active_id,
                "perfil_label": spec["label"],
                "preamp_db": spec["preamp_db"],
                "perfis": list_eq_profiles_public(),
                "p40i_conectado": bool(p40i_connected),
                "peace_gui_open": bool(peace_gui_open),
                "backup_existe": self.has_original_backup(),
                "contexto": self.get_context_state(),
            }


def classify_output_device(name):
    """Classifica saida real de audio em fone/monitor/notebook e sinaliza dispositivos virtuais."""
    low = str(name or "").lower()
    is_virtual = any(v in low for v in ("steam streaming", "transcreen", "vb-audio", "cable", "virtual"))
    if any(k in low for k in ("p40i", "p20i", "fone", "headphone", "earbud", "melobuds", "headset", "bluetooth", "tws", "airpods", "tune 520")):
        cat = "fone"
        is_hfp = "hands-free" in low
        prio = (2 if is_hfp else 0) + (0 if "p40i" in low else 1)
    elif any(k in low for k in ("nvidia", "amd high definition", "hdmi", "displayport", "u32j59", "monitor", "samsung", "lg ", "dell ")):
        cat = "monitor"
        prio = 0
    elif any(k in low for k in ("realtek", "alto-falantes", "speaker", "intel")):
        cat = "notebook"
        prio = 0 if not is_virtual else 5
    else:
        cat = "notebook"
        prio = 4
    return cat, is_virtual, prio


class AudioSessionRegistry:
    """Mantem IDs opacos temporarios (out_<12hex> / app_<12hex>) sem expor GUIDs ou MACs na API."""

    def __init__(self):
        self._lock = threading.Lock()
        self._out_by_raw = {}
        self._out_by_id = {}  # id -> {raw_id, name, categoria, virtual, prio, is_default}
        self._app_by_key = {}
        self._app_by_id = {}  # id -> {key, label, subtitle}

    def sync_outputs(self, raw_endpoints):
        items = []
        with self._lock:
            new_by_id = {}
            for ep in raw_endpoints or []:
                raw_id = str(ep.get("raw_id", ""))
                raw_name = str(ep.get("name", ""))
                clean_name = strip_mac_and_pnp(raw_name, 80) or "Saída de áudio"
                if not raw_id:
                    continue
                oid = self._out_by_raw.get(raw_id)
                if not oid:
                    oid = "out_" + secrets.token_hex(6)
                    self._out_by_raw[raw_id] = oid
                cat, is_virtual, prio = classify_output_device(raw_name)
                rec = {
                    "raw_id": raw_id,
                    "id": oid,
                    "name": clean_name,
                    "categoria": cat,
                    "virtual": is_virtual,
                    "prio": prio,
                    "is_default": bool(ep.get("is_default", False)),
                    "is_p40i_a2dp": ("p40i" in raw_name.lower() and "hands-free" not in raw_name.lower()),
                }
                new_by_id[oid] = rec
                items.append({
                    "id": oid,
                    "nome": clean_name,
                    "categoria": cat,
                    "virtual": is_virtual,
                    "ativo": rec["is_default"],
                })
            self._out_by_id = new_by_id
        # Ordenacao: nao-virtuais primeiro, P40i/fone -> monitor -> notebook
        cat_order = {"fone": 0, "monitor": 1, "notebook": 2}
        items.sort(key=lambda x: (1 if x["virtual"] else 0, cat_order.get(x["categoria"], 9), 0 if x["ativo"] else 1, x["nome"].lower()))
        return items

    def get_p40i_a2dp_endpoint(self):
        with self._lock:
            for rec in self._out_by_id.values():
                if rec.get("is_p40i_a2dp"):
                    return rec["raw_id"], rec["name"]
        return None, None

    def resolve_output_target(self, device_id=None, categoria=None):
        has_id = device_id is not None
        has_cat = categoria is not None
        if has_id == has_cat:
            return 400, None, "informe exatamente um campo: 'id' ou 'categoria'"
        if has_id:
            if not isinstance(device_id, str) or not OUT_ID_RE.match(device_id):
                return 400, None, "identificador de saida invalido"
            with self._lock:
                rec = self._out_by_id.get(device_id)
            if not rec:
                return 404, None, "saida de audio nao encontrada ou desconectada; atualize a lista"
            return 200, rec, ""
        if not isinstance(categoria, str) or categoria not in OUTPUT_CATEGORIES:
            return 400, None, "categoria deve ser fone, monitor ou notebook"
        with self._lock:
            cands = [r for r in self._out_by_id.values() if r["categoria"] == categoria and not r["virtual"]]
        if not cands:
            return 404, None, f"nenhuma saida da categoria '{categoria}' conectada agora"
        cands.sort(key=lambda r: (r["prio"], r["name"].lower()))
        return 200, cands[0], ""

    def sync_app_sessions(self, raw_sessions):
        items = []
        with self._lock:
            new_by_id = {}
            for s in raw_sessions or []:
                gkey = str(s.get("group", ""))
                if gkey not in APP_GROUPS:
                    continue
                aid = self._app_by_key.get(gkey)
                if not aid:
                    aid = "app_" + secrets.token_hex(6)
                    self._app_by_key[gkey] = aid
                label = APP_GROUP_LABELS.get(gkey, gkey.title())
                subtitle = strip_mac_and_pnp(s.get("subtitle", ""), 48)
                rec = {"id": aid, "key": gkey, "label": label, "subtitle": subtitle}
                new_by_id[aid] = rec
                items.append({
                    "id": aid,
                    "app": gkey,
                    "nome": label,
                    "subtitulo": subtitle,
                    "volume": max(0, min(100, int(round(s.get("volume", 100))))),
                    "mudo": bool(s.get("muted", False)),
                    "ativo": bool(s.get("active", False)),
                })
            self._app_by_id = new_by_id
        order = {"spotify": 0, "discord": 1, "jogo": 2, "navegador": 3}
        items.sort(key=lambda x: order.get(x["app"], 9))
        return items

    def resolve_app_target(self, app_group=None, app_id=None):
        has_app = app_group is not None
        has_id = app_id is not None
        if has_app == has_id:
            return 400, None, "informe exatamente um campo: 'app' ou 'id'"
        if has_id:
            if not isinstance(app_id, str) or not APP_ID_RE.match(app_id):
                return 400, None, "identificador de aplicativo invalido"
            with self._lock:
                rec = self._app_by_id.get(app_id)
            if not rec:
                return 404, None, "aplicativo sem sessao de audio ativa agora"
            return 200, rec["key"], ""
        if not isinstance(app_group, str) or app_group not in APP_GROUPS:
            return 400, None, "app deve ser spotify, discord, jogo ou navegador"
        return 200, app_group, ""


def validate_app_volume_fields(volume=None, mudo=None):
    if volume is None and mudo is None:
        return False, "informe 'volume' (0..100) ou 'mudo' (booleano)"
    if volume is not None:
        if not isinstance(volume, int) or isinstance(volume, bool) or not (0 <= volume <= 100):
            return False, "volume deve ser inteiro entre 0 e 100"
    if mudo is not None:
        if not isinstance(mudo, bool):
            return False, "mudo deve ser booleano"
    return True, ""


def _battery_level_status(pct, charging=False):
    if pct is None or charging:
        return "ok"
    if pct <= CRITICAL_BATTERY_PCT:
        return "critica"
    if pct <= LOW_BATTERY_PCT:
        return "baixa"
    return "ok"


def build_batteries_report(notebook_bat=None, bt_devices=None, xinput_controllers=None, dualsense_controllers=None):
    """Monta leitura unificada e honesta sem inventar nenhum numero e sem expor MAC/PnP."""
    nb = notebook_bat if isinstance(notebook_bat, dict) else {}
    bt = bt_devices if isinstance(bt_devices, list) else []
    xi = xinput_controllers if isinstance(xinput_controllers, list) else []
    ds_list = dualsense_controllers if isinstance(dualsense_controllers, list) else []

    avisos_baixos = []

    # 1. Notebook
    nb_pct = nb.get("percent")
    nb_ac = nb.get("ac_online")
    if isinstance(nb_pct, (int, float)):
        nb_pct_i = max(0, min(100, int(round(nb_pct))))
        nb_state = _battery_level_status(nb_pct_i, charging=bool(nb_ac))
        if nb_state != "ok":
            avisos_baixos.append({"aparelho": "Notebook", "percent": nb_pct_i, "nivel": nb_state})
        notebook_entry = {
            "disponivel": True,
            "percent": nb_pct_i,
            "carregando": bool(nb_ac),
            "status": str(nb.get("status") or ("Na tomada" if nb_ac else "Na bateria")),
            "nivel": nb_state,
            "motivo": "",
        }
    else:
        notebook_entry = {
            "disponivel": False,
            "percent": None,
            "carregando": False,
            "status": "Indisponível",
            "nivel": "indisponivel",
            "motivo": "O Windows não informou a bateria deste computador.",
        }

    # 2. Fone (prioriza Soundcore P40i, depois outros fones BT)
    fone_match = None
    ctrl_bt_match = None
    for dev in bt:
        name = strip_mac_and_pnp(dev.get("name", ""), 64)
        pct = dev.get("percent")
        if not isinstance(pct, (int, float)):
            continue
        pct_i = max(0, min(100, int(round(pct))))
        low = name.lower()
        if any(k in low for k in ("controller", "xbox", "dualsense", "gamepad")):
            if ctrl_bt_match is None or "xbox" in low:
                ctrl_bt_match = {"nome": name, "percent": pct_i}
        elif any(k in low for k in ("p40i", "p20i", "soundcore", "fone", "headphone", "earbud", "melobuds", "jbl", "tws", "airpods")):
            if fone_match is None or "p40i" in low:
                fone_match = {"nome": name, "percent": pct_i}

    if fone_match:
        st_f = _battery_level_status(fone_match["percent"], charging=False)
        if st_f != "ok":
            avisos_baixos.append({"aparelho": fone_match["nome"], "percent": fone_match["percent"], "nivel": st_f})
        fone_entry = {
            "disponivel": True,
            "nome": fone_match["nome"],
            "percent": fone_match["percent"],
            "status": "Conectado (passos de ~10%)",
            "nivel": st_f,
            "motivo": "",
        }
    else:
        fone_entry = {
            "disponivel": False,
            "nome": "Soundcore P40i",
            "percent": None,
            "status": "Indisponível",
            "nivel": "indisponivel",
            "motivo": "Fone desconectado ou sem leitura de bateria via Bluetooth.",
        }

    # 3. Controle (prefere % exata via BT; fallback para faixa XInput)
    if ctrl_bt_match:
        st_c = _battery_level_status(ctrl_bt_match["percent"], charging=False)
        if st_c != "ok":
            avisos_baixos.append({"aparelho": ctrl_bt_match["nome"], "percent": ctrl_bt_match["percent"], "nivel": st_c})
        controle_entry = {
            "disponivel": True,
            "nome": ctrl_bt_match["nome"],
            "percent": ctrl_bt_match["percent"],
            "status": "Conectado (Bluetooth)",
            "nivel": st_c,
            "motivo": "",
        }
    elif ds_list and ds_list[0].get("disponivel"):
        d0 = ds_list[0]
        pct = d0.get("percent")
        ch = bool(d0.get("carregando"))
        st_c = _battery_level_status(pct, charging=ch)
        if st_c != "ok" and pct is not None:
            avisos_baixos.append({"aparelho": d0.get("modelo", "DualSense"), "percent": pct, "nivel": st_c})
        controle_entry = {
            "disponivel": True,
            "nome": d0.get("modelo", "DualSense"),
            "percent": pct,
            "carregando": ch,
            "conexao": d0.get("conexao", "HID"),
            "status": f"Carregando ({d0.get('conexao', 'HID')})" if ch else f"Conectado ({d0.get('conexao', 'HID')})",
            "nivel": st_c,
            "motivo": "",
        }
    elif xi:
        c0 = xi[0]
        tier = str(c0.get("level_label", "Desconhecida"))
        btype = str(c0.get("type_label", ""))
        st_c = "baixa" if tier in ("Vazia", "Baixa") else "ok"
        if st_c != "ok":
            avisos_baixos.append({"aparelho": "Controle Xbox", "percent": None, "nivel": st_c})
        controle_entry = {
            "disponivel": True,
            "nome": "Controle Xbox",
            "percent": None,
            "tier": tier,
            "status": f"{tier}" + (f" ({btype})" if btype else ""),
            "nivel": st_c,
            "motivo": "XInput informa apenas nível aproximado (vazia/baixa/média/cheia).",
        }
    else:
        controle_entry = {
            "disponivel": False,
            "nome": "Controle",
            "percent": None,
            "status": "Indisponível",
            "nivel": "indisponivel",
            "motivo": "Sem controle conectado agora.",
        }

    # 4. Celular (Tailscale nao expoe bateria; o painel web le localmente via navigator.getBattery quando suportado)
    celular_entry = {
        "disponivel": False,
        "nome": "Celular",
        "percent": None,
        "status": "Indisponível",
        "nivel": "indisponivel",
        "motivo": "Tailscale não informa a bateria do celular.",
    }

    return {
        "ok": True,
        "verificado_em": datetime.datetime.now().strftime("%H:%M"),
        "notebook": notebook_entry,
        "fone": fone_entry,
        "controle": controle_entry,
        "celular": celular_entry,
        "avisos_baixos": avisos_baixos,
    }
