"""Onboarding guiado, deteccao segura, pareamento em RAM, rede privada e diagnostico.

100% Python stdlib (imports winreg/ctypes de forma preguicosa no Windows).
Nunca usa shell=True, nunca expoe token em logs/URLs e nunca aceita caminhos livres da rede.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

ALLOWED_ONBOARDING_APP_IDS = frozenset({
    "chrome",
    "edge",
    "vscode",
    "discord",
    "steam",
    "spotify",
    "prime_video",
    "crunchyroll",
    "nitrosense",
})
ALLOWED_CINEMA_SERVICES = frozenset({"youtube", "prime_video", "crunchyroll"})
ALLOWED_BROWSERS = frozenset({"chrome", "edge"})
ALLOWED_DIAG_FIX_IDS = frozenset({
    "ativar_tailscale_serve",
    "abrir_assistente_apps",
    "instalar_inicializacao",
    "limpar_cache_painel",
    "trocar_chave",
    "abrir_link_tailscale",
    "abrir_espelho",
})

PROXY_AND_TS_HEADERS = (
    "x-forwarded-for",
    "x-forwarded-host",
    "x-forwarded-proto",
    "x-real-ip",
    "forwarded",
    "via",
    "tailscale-user-login",
    "tailscale-user-name",
    "tailscale-user-profile-pic",
    "tailscale-caps",
    "tailscale-headers-info",
    "tailscale-funnel-request",
)

BUILTIN_SYSTEM_COMMANDS = {
    "onboarding_salvar": {"action": "onboarding_salvar"},
    "pareamento_criar": {"action": "pareamento_criar"},
    "pareamento_cancelar": {"action": "pareamento_cancelar"},
    "rede_privada_configurar": {"action": "rede_privada_configurar"},
    "atualizar_ponte": {"action": "atualizar_ponte"},
    "diagnostico_resolver": {"action": "diagnostico_resolver"},
    "espelho_iniciar": {"action": "espelho_iniciar"},
    "espelho_parar": {"action": "espelho_parar"},
    "espelho_pausar": {"action": "espelho_pausar"},
    "espelho_retomar": {"action": "espelho_retomar"},
    "espelho_configurar": {"action": "espelho_configurar"},
    "espelho_ticket": {"action": "espelho_ticket"},
    "espelho_audio_alternar": {"action": "espelho_audio_alternar"},
    "espelho_mover": {"action": "espelho_mover"},
    "espelho_clicar": {"action": "espelho_clicar"},
    "espelho_arrastar": {"action": "espelho_arrastar"},
    "espelho_rolar": {"action": "espelho_rolar"},
    "espelho_digitar": {"action": "espelho_digitar"},
    "espelho_tecla": {"action": "espelho_tecla"},
    "clipboard_imagem_limpar": {"action": "clipboard_imagem_limpar"},
    "upload_pasta_marcada_definir": {"action": "upload_pasta_marcada_definir"},
    "upload_abrir_seguro": {"action": "upload_abrir_seguro"},
    "desfazer_upload": {"action": "desfazer_upload"},
    "layout_salvar": {"action": "layout_salvar"},
    "layout_restaurar": {"action": "layout_restaurar"},
    "layout_excluir": {"action": "layout_excluir"},
    "monitor_externo_brilho": {"action": "monitor_externo_brilho"},
    "monitor_externo_contraste": {"action": "monitor_externo_contraste"},
    "monitor_externo_energia": {"action": "monitor_externo_energia"},
    "monitor_externo_restaurar": {"action": "monitor_externo_restaurar"},
    "replay_iniciar": {"action": "replay_iniciar"},
    "replay_salvar": {"action": "replay_salvar"},
    "replay_parar": {"action": "replay_parar"},
    "phone_cam_iniciar": {"action": "phone_cam_iniciar"},
    "phone_cam_parar": {"action": "phone_cam_parar"},
    "steam_instalar": {"action": "steam_instalar"},
    "steam_validar": {"action": "steam_validar"},
    "steam_jogar": {"action": "steam_jogar"},
    "fechar_jogo_steam": {"action": "fechar_jogo_steam"},
    "aba_viajante_enviar": {"action": "aba_viajante_enviar"},
    "aba_viajante_ler": {"action": "aba_viajante_ler"},
    "resumir_tela_local": {"action": "resumir_tela_local"},
    "saude_limites_configurar": {"action": "saude_limites_configurar"},
    "presenca_dispensar_sugestao": {"action": "presenca_dispensar_sugestao"},
    "gatilho_salvar": {"action": "gatilho_salvar"},
    "gatilho_executar": {"action": "gatilho_executar"},
    "gatilho_excluir": {"action": "gatilho_excluir"},
    "ps5_atualizar": {"action": "ps5_atualizar"},
    "ps5_configurar": {"action": "ps5_configurar"},
    "ps5_credencial_salvar": {"action": "ps5_credencial_salvar"},
    "ps5_credencial_remover": {"action": "ps5_credencial_remover"},
    "ps5_acordar": {"action": "ps5_acordar"},
    "ps5_repouso": {"action": "ps5_repouso"},
    "ps5_abrir_jogo": {"action": "ps5_abrir_jogo"},
    "ps5_tracker_salvar": {"action": "ps5_tracker_salvar"},
    "ps5_tracker_excluir": {"action": "ps5_tracker_excluir"},
    "ps5_midia_importar": {"action": "ps5_midia_importar"},
    "modo_ps5": {"action": "modo_ps5"},
    "modo_voltar_pc": {"action": "modo_voltar_pc"},
    "ps5_limpar_aviso_monitor": {"action": "ps5_limpar_aviso_monitor"},
}

PRIME_VIDEO_AUMID = "AmazonVideo.PrimeVideo_pwbj9vvecjh7j!PWA"
CRUNCHYROLL_AUMID = "15EF7777.Crunchyroll_mgdgtskya6f22!App"
PRIME_VIDEO_URL = "https://www.primevideo.com/"
CRUNCHYROLL_URL = "https://www.crunchyroll.com/"

APP_LABELS = {
    "chrome": "Google Chrome",
    "edge": "Microsoft Edge",
    "vscode": "Visual Studio Code",
    "discord": "Discord",
    "steam": "Steam",
    "spotify": "Spotify",
    "prime_video": "Prime Video",
    "crunchyroll": "Crunchyroll",
    "nitrosense": "NitroSense",
    "sunshine": "Sunshine",
    "peace_eq": "Equalizer APO / Peace",
}

_MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_GUID_RE = re.compile(r"\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}")
_PRIV_IP_RE = re.compile(r"\b(?:10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+)\b")
_USER_PATH_RE = re.compile(r"(?i)[A-Z]:\\Users\\[^\\/\s]+")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_SAFE_NAME_RE = re.compile(r"^[A-Za-zÀ-ÿ0-9 ._\-()]{1,40}$")
_CODE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{16,96}$")

_DEFAULT_FALLBACK_CONFIG = {
    "host": "127.0.0.1",
    "port": 8765,
    "browser_path": r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe",
    "downloads_dir": r"%USERPROFILE%\Downloads\Chulapito",
    "max_upload_mb": 15,
    "max_text_chars": 2000,
    "close_grace_seconds": 5,
    "closable_apps": [
        {"label": "Google Chrome", "process": "chrome.exe"},
        {"label": "Visual Studio Code", "process": "Code.exe"},
    ],
    "commands": {
        "status": {"action": "status"},
        "bloquear": {"action": "run", "restore_brightness": True, "argv": ["rundll32.exe", "user32.dll,LockWorkStation"]},
        "cancelar_desligar": {"action": "run", "argv": ["shutdown.exe", "/a"]},
        "desligar": {"action": "run", "restore_brightness": True, "argv": ["shutdown.exe", "/s", "/t", "30"]},
        "reiniciar": {"action": "run", "restore_brightness": True, "argv": ["shutdown.exe", "/r", "/t", "30"]},
        "volume_definir": {"action": "volume_definir"},
        "volume_mais": {"action": "media_key", "key": "volume_up"},
        "volume_menos": {"action": "media_key", "key": "volume_down"},
        "volume_mudo": {"action": "media_key", "key": "volume_mute"},
        "midia_play_pause": {"action": "media_key", "key": "play_pause"},
        "midia_proxima": {"action": "media_key", "key": "next_track"},
        "midia_anterior": {"action": "media_key", "key": "prev_track"},
    },
}


def scrub_pii(text: object, max_len: int = 160) -> str:
    """Remove usuario Windows, caminhos pessoais, MACs, GUIDs e IPs privados de textos retornados."""
    raw = str(text or "")
    raw = _CTRL_RE.sub(" ", raw)
    raw = _USER_PATH_RE.sub("%USERPROFILE%", raw)
    username = os.environ.get("USERNAME", "").strip()
    if username and len(username) >= 3:
        raw = re.sub(re.escape(username), "usuario", raw, flags=re.IGNORECASE)
    raw = _MAC_RE.sub("[mac]", raw)
    raw = _GUID_RE.sub("[id]", raw)
    raw = _PRIV_IP_RE.sub("[ip-privado]", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    return raw[:max_len]


def get_default_notebook_name() -> str:
    """Retorna nome amigavel generico sem expor hostname ou username do Windows."""
    return "Meu Notebook"


def atomic_write_json(path: Path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp.write_text(payload, encoding="utf-8")
    os.replace(str(tmp), str(path))


def ensure_config_exists(config_path: Path, example_path: Path | None = None) -> tuple[dict, bool]:
    """Carrega config.json intacto ou cria uma config inicial segura (onboarding_concluido=False)."""
    config_path = Path(config_path)
    if config_path.exists():
        with config_path.open("r", encoding="utf-8-sig") as f:
            return json.load(f), False

    cfg = None
    if example_path is not None:
        ex = Path(example_path)
        if ex.exists():
            try:
                with ex.open("r", encoding="utf-8-sig") as f:
                    cfg = json.load(f)
            except Exception:
                cfg = None
    if not isinstance(cfg, dict):
        cfg = json.loads(json.dumps(_DEFAULT_FALLBACK_CONFIG))

    cfg["host"] = "127.0.0.1"
    cfg["onboarding_concluido"] = False
    cfg.setdefault("nome_notebook", get_default_notebook_name())
    atomic_write_json(config_path, cfg)
    return cfg, True


def is_onboarding_completed(cfg: dict) -> bool:
    """Instalacoes antigas sem a chave sao tratadas como concluidas (zero interrupcao)."""
    if not isinstance(cfg, dict):
        return True
    val = cfg.get("onboarding_concluido")
    if isinstance(val, bool):
        return val
    return True


def get_notebook_name(cfg: dict) -> str:
    raw = str((cfg or {}).get("nome_notebook") or "").strip()
    raw = _CTRL_RE.sub("", raw)
    if 1 <= len(raw) <= 40:
        return raw
    return "El Chulapito"


def get_enabled_apps(cfg: dict) -> list[str]:
    raw = (cfg or {}).get("apps_habilitados")
    if isinstance(raw, list):
        return [str(a) for a in raw if str(a) in ALLOWED_ONBOARDING_APP_IDS]
    cmds = (cfg or {}).get("commands", {}) or {}
    out = []
    for app_id in ("chrome", "vscode", "discord", "steam", "spotify", "prime_video", "crunchyroll", "nitrosense"):
        key = "abrir_prime_video_app" if app_id == "prime_video" else f"abrir_{app_id}"
        if key in cmds:
            out.append(app_id)
    return out


def get_enabled_cinema_services(cfg: dict) -> list[str]:
    raw = (cfg or {}).get("servicos_cinema")
    if isinstance(raw, list):
        items = [str(s) for s in raw if str(s) in ALLOWED_CINEMA_SERVICES]
        if items:
            return items
    cmds = (cfg or {}).get("commands", {}) or {}
    out = []
    if "abrir_youtube" in cmds:
        out.append("youtube")
    if "abrir_prime_video_app" in cmds or "abrir_prime_video" in cmds:
        out.append("prime_video")
    if "abrir_crunchyroll" in cmds:
        out.append("crunchyroll")
    return out or ["youtube"]


def _get_current_user_sid() -> str | None:
    if os.name != "nt":
        return None
    try:
        whoami = os.path.expandvars(r"%SystemRoot%\System32\whoami.exe")
        if not Path(whoami).exists():
            whoami = shutil.which("whoami") or "whoami.exe"
        proc = subprocess.run(
            [whoami, "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            timeout=4,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode == 0 and proc.stdout:
            line = proc.stdout.strip().splitlines()[0]
            m = re.search(r"S-1-\d+(?:-\d+)+", line)
            if m:
                return m.group(0)
    except Exception:
        pass
    return None


def restrict_token_file_acl(token_path: Path, run_fn=None) -> tuple[bool, str]:
    """Restringe token.txt apenas ao SID do usuario atual (sem Users/Everyone)."""
    token_path = Path(token_path)
    if os.name != "nt":
        try:
            os.chmod(str(token_path), 0o600)
            return True, "chmod 600"
        except OSError as exc:
            return False, str(exc)

    sid = _get_current_user_sid()
    if not sid:
        return False, "nao foi possivel obter SID do usuario atual"

    icacls = os.path.expandvars(r"%SystemRoot%\System32\icacls.exe")
    argv = [icacls, str(token_path), "/inheritance:r", "/grant:r", f"*{sid}:(R,W)"]
    runner = run_fn or subprocess.run
    try:
        res = runner(
            argv,
            capture_output=True,
            text=True,
            timeout=6,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
        if getattr(res, "returncode", 1) == 0:
            return True, "acl restrita ao usuario atual"
        return False, "icacls retornou erro"
    except Exception:
        return False, "falha ao executar icacls"


def load_or_create_token_safe(token_path: Path, run_acl_fn=None) -> tuple[str, bool]:
    """Carrega token existente sem nunca sobrescreve-lo; cria novo com ACL restrita se ausente."""
    token_path = Path(token_path)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    if token_path.exists():
        existing = token_path.read_text(encoding="utf-8-sig").strip()
        if existing:
            return existing, False

    token = secrets.token_urlsafe(32)
    if not token_path.exists():
        try:
            fd = os.open(str(token_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(token)
        except FileExistsError:
            existing = token_path.read_text(encoding="utf-8-sig").strip()
            if existing:
                return existing, False
            tmp = token_path.with_suffix(".txt.tmp")
            tmp.write_text(token, encoding="utf-8")
            os.replace(str(tmp), str(token_path))
    else:
        tmp = token_path.with_suffix(".txt.tmp")
        tmp.write_text(token, encoding="utf-8")
        os.replace(str(tmp), str(token_path))

    restrict_token_file_acl(token_path, run_fn=run_acl_fn)
    return token, True


def is_funnel_request(handler) -> bool:
    headers = getattr(handler, "headers", None)
    if not headers:
        return False
    val = headers.get("Tailscale-Funnel-Request")
    return bool(val and str(val).strip())


def is_strict_direct_localhost(handler, expected_port: int) -> bool:
    """Bloqueia qualquer acesso via Tailscale Serve, proxy ou origem externa.

    Exige: loopback direto, ZERO headers proxy/Tailscale, Host estrito e Origin local.
    """
    client = getattr(handler, "client_address", None)
    if not client:
        return False
    raw_ip = str(client[0] or "").strip()
    try:
        addr = ipaddress.ip_address(raw_ip)
    except ValueError:
        return False
    if not addr.is_loopback:
        return False

    headers = getattr(handler, "headers", None)
    if headers is None:
        return False
    lower_keys = {str(k).lower() for k in headers.keys()}
    for banned in PROXY_AND_TS_HEADERS:
        if banned in lower_keys:
            return False

    port = int(expected_port)
    host_hdr = str(headers.get("Host") or "").strip().lower()
    allowed_hosts = {
        f"127.0.0.1:{port}",
        f"localhost:{port}",
        f"[::1]:{port}",
    }
    if host_hdr not in allowed_hosts:
        return False

    origin = str(headers.get("Origin") or "").strip().lower()
    if origin:
        allowed_origins = {
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
            f"http://[::1]:{port}",
        }
        if origin not in allowed_origins:
            return False

    sfs = str(headers.get("Sec-Fetch-Site") or "").strip().lower()
    if sfs and sfs not in ("same-origin", "none"):
        return False

    return True


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class PairingManager:
    """Codigos temporarios de uso unico (somente SHA-256 em RAM; nunca grava token em URL/log)."""

    def __init__(self, pending_file: Path | None = None, clock_fn=None):
        self._lock = threading.Lock()
        self._clock = clock_fn or time.monotonic
        self._pending_file = Path(pending_file) if pending_file else None
        self._bootstrap: dict | None = None
        self._phone: dict | None = None
        self._fail_windows: dict[str, list[float]] = {}
        self._rate_limit_max = 5
        self._rate_window_sec = 60.0
        self._phone_global_fails = 0
        self._phone_global_cap = 10

    def _check_rate_locked(self, key: str) -> bool:
        now = self._clock()
        bucket = [t for t in self._fail_windows.get(key, []) if now - t < self._rate_window_sec]
        self._fail_windows[key] = bucket
        return len(bucket) < self._rate_limit_max

    def _record_fail_locked(self, key: str) -> None:
        now = self._clock()
        bucket = [t for t in self._fail_windows.get(key, []) if now - t < self._rate_window_sec]
        bucket.append(now)
        self._fail_windows[key] = bucket

    def _clear_pending_file(self) -> None:
        if self._pending_file and self._pending_file.exists():
            try:
                self._pending_file.unlink()
            except OSError:
                pass

    def create_localhost_bootstrap(self, port: int, ttl_sec: int = 300, write_pending: bool = False) -> dict:
        code = secrets.token_urlsafe(24)
        ttl = max(60, min(int(ttl_sec), 600))
        with self._lock:
            self._bootstrap = {
                "digest": _sha256_hex(code),
                "expires_at": self._clock() + ttl,
                "used": False,
            }
        url = f"http://127.0.0.1:{int(port)}/painel#setup={code}"
        if write_pending and self._pending_file:
            try:
                self._pending_file.write_text(url, encoding="utf-8")
            except OSError:
                pass
        return {"code": code, "url": url, "expires_in_sec": ttl}

    def consume_localhost_bootstrap(self, raw_code: str, client_ip: str = "127.0.0.1") -> tuple[int, bool, str]:
        rl_key = f"boot:{client_ip}"
        with self._lock:
            if not self._check_rate_locked(rl_key):
                return 429, False, "Muitas tentativas seguidas. Aguarde um minuto e tente de novo."
            candidate = str(raw_code or "").strip()
            rec = self._bootstrap
            if not rec or rec.get("used") or not _CODE_TOKEN_RE.fullmatch(candidate):
                self._record_fail_locked(rl_key)
                return 401, False, "Este link de configuracao inicial expirou ou ja foi usado."
            if self._clock() >= rec["expires_at"]:
                self._bootstrap = None
                self._clear_pending_file()
                self._record_fail_locked(rl_key)
                return 401, False, "Este link de configuracao inicial expirou. Reabra pelo atalho do painel."
            cand_digest = _sha256_hex(candidate)
            if not hmac.compare_digest(cand_digest, rec["digest"]):
                self._record_fail_locked(rl_key)
                return 401, False, "Codigo de configuracao invalido."
            rec["used"] = True
            self._bootstrap = None
            self._clear_pending_file()
            return 200, True, "ok"

    def create_phone_pairing(self, tailscale_info: dict | None = None, ttl_sec: int = 180) -> dict:
        code = secrets.token_urlsafe(24)
        ttl = max(60, min(int(ttl_sec), 300))
        with self._lock:
            self._phone = {
                "digest": _sha256_hex(code),
                "expires_at": self._clock() + ttl,
                "used": False,
            }
            self._phone_global_fails = 0
        dns_name = str((tailscale_info or {}).get("dns_name") or "").strip().lower()
        serve_ok = bool((tailscale_info or {}).get("serve_ativo"))
        fragment = f"#parear={code}"
        qr_url = None
        if dns_name and serve_ok and dns_name.endswith(".ts.net") and re.fullmatch(r"[a-z0-9.\-]+", dns_name):
            qr_url = f"https://{dns_name}/painel{fragment}"
        return {
            "code": code,
            "fragment": fragment,
            "path": f"/painel{fragment}",
            "qr_url": qr_url,
            "expires_in_sec": ttl,
            "tailscale_pronto": bool(qr_url),
        }

    def consume_phone_pairing(self, raw_code: str, client_key: str = "local") -> tuple[int, bool, str]:
        rl_key = f"pair:{client_key}"
        with self._lock:
            if not self._check_rate_locked(rl_key):
                return 429, False, "Muitas tentativas seguidas. Aguarde um minuto e tente novamente."
            candidate = str(raw_code or "").strip()
            rec = self._phone
            if not rec or rec.get("used") or not _CODE_TOKEN_RE.fullmatch(candidate):
                self._record_fail_locked(rl_key)
                self._phone_global_fails += 1
                if self._phone_global_fails >= self._phone_global_cap:
                    self._phone = None
                return 401, False, "Este codigo de conexao expirou ou ja foi usado. Gere um novo QR no notebook."
            if self._clock() >= rec["expires_at"]:
                self._phone = None
                self._record_fail_locked(rl_key)
                return 401, False, "Este QR Code expirou. Gere um novo QR no notebook."
            cand_digest = _sha256_hex(candidate)
            if not hmac.compare_digest(cand_digest, rec["digest"]):
                self._record_fail_locked(rl_key)
                self._phone_global_fails += 1
                if self._phone_global_fails >= self._phone_global_cap:
                    self._phone = None
                    return 401, False, "Muitas tentativas incorretas. Gere um novo QR no notebook."
                return 401, False, "Codigo de conexao invalido."
            rec["used"] = True
            self._phone = None
            self._phone_global_fails = 0
            return 200, True, "ok"

    def cancel_phone_pairing(self) -> dict:
        with self._lock:
            had = self._phone is not None
            self._phone = None
            self._phone_global_fails = 0
        return {"ok": True, "cancelado": had}

    def cleanup_pending_file(self) -> None:
        self._clear_pending_file()


def _first_existing(paths: list[str]) -> str | None:
    for raw in paths:
        exp = os.path.expandvars(raw)
        if exp and Path(exp).exists():
            return exp
    return None


def _probe_discord_path() -> str | None:
    base = Path(os.path.expandvars(r"%LOCALAPPDATA%\Discord"))
    direct = base / "Discord.exe"
    if direct.exists():
        return str(direct)
    if base.exists():
        try:
            candidates = sorted(base.glob("app-*/Discord.exe"), reverse=True)
            for c in candidates:
                if c.is_file():
                    return str(c)
        except OSError:
            pass
    return None


def _probe_steam_path() -> str | None:
    hit = _first_existing([
        r"%PROGRAMFILES(X86)%\Steam\steam.exe",
        r"%PROGRAMFILES%\Steam\steam.exe",
    ])
    if hit:
        return hit
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                val, _ = winreg.QueryValueEx(k, "SteamExe")
                if val and str(val).lower().endswith("steam.exe") and Path(str(val)).exists():
                    return str(val)
        except Exception:
            pass
    return None


def _probe_store_app_prefix(prefix: str, fallback_aumid: str) -> str | None:
    if os.name != "nt":
        return None
    try:
        import winreg
        reg_path = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path) as root:
            idx = 0
            while True:
                try:
                    name = winreg.EnumKey(root, idx)
                    idx += 1
                    if name.startswith(prefix):
                        return fallback_aumid
                except OSError:
                    break
    except Exception:
        pass
    pkg_dir = Path(os.path.expandvars(r"%LOCALAPPDATA%\Packages"))
    if pkg_dir.exists():
        try:
            for child in pkg_dir.iterdir():
                if child.name.startswith(prefix):
                    return fallback_aumid
        except OSError:
            pass
    return None


def _probe_nitrosense_path() -> str | None:
    hit = _first_existing([
        r"%LOCALAPPDATA%\Microsoft\WindowsApps\NitroSense.exe",
        r"%PROGRAMFILES%\Acer\NitroSense Service\NitroSense.exe",
    ])
    if hit:
        return hit
    acer = Path(os.path.expandvars(r"%PROGRAMFILES%\Acer"))
    if acer.exists():
        try:
            for c in acer.glob("NitroSense*/NitroSense.exe"):
                if c.is_file():
                    return str(c)
        except OSError:
            pass
    return None


def _probe_peace_available() -> bool:
    for raw in (
        r"%PROGRAMFILES%\EqualizerAPO\config\peace.txt",
        r"%PROGRAMFILES%\EqualizerAPO\config\Peace.exe",
        r"%PROGRAMFILES%\EqualizerAPO\Editor.exe",
    ):
        if Path(os.path.expandvars(raw)).exists():
            return True
    return False


def probe_installed_apps_internal() -> dict[str, dict]:
    """Probes fixos somente leitura. Uso interno: NUNCA expor caminhos brutos com username na API."""
    chrome = _first_existing([
        r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe",
        r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe",
        r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
    ])
    edge = _first_existing([
        r"%PROGRAMFILES(X86)%\Microsoft\Edge\Application\msedge.exe",
        r"%PROGRAMFILES%\Microsoft\Edge\Application\msedge.exe",
    ])
    vscode = _first_existing([
        r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
        r"%PROGRAMFILES%\Microsoft VS Code\Code.exe",
    ])
    discord = _probe_discord_path()
    steam = _probe_steam_path()
    spotify = _first_existing([
        r"%LOCALAPPDATA%\Microsoft\WindowsApps\Spotify.exe",
        r"%APPDATA%\Spotify\Spotify.exe",
    ])
    prime_aumid = _probe_store_app_prefix("AmazonVideo.PrimeVideo_", PRIME_VIDEO_AUMID)
    crunchy_aumid = _probe_store_app_prefix("15EF7777.Crunchyroll_", CRUNCHYROLL_AUMID)
    nitrosense = _probe_nitrosense_path()
    sunshine = _first_existing([r"%PROGRAMFILES%\Sunshine\sunshine.exe"]) or shutil.which("sunshine")
    peace_ok = _probe_peace_available()

    return {
        "chrome": {"encontrado": bool(chrome), "path": chrome, "tipo": "navegador"},
        "edge": {"encontrado": bool(edge), "path": edge, "tipo": "navegador"},
        "vscode": {"encontrado": bool(vscode), "path": vscode, "tipo": "app"},
        "discord": {"encontrado": bool(discord), "path": discord, "tipo": "jogo"},
        "steam": {"encontrado": bool(steam), "path": steam, "tipo": "jogo"},
        "spotify": {"encontrado": bool(spotify), "path": spotify, "tipo": "midia"},
        "prime_video": {"encontrado": bool(prime_aumid), "aumid": prime_aumid, "tipo": "streaming"},
        "crunchyroll": {"encontrado": bool(crunchy_aumid), "aumid": crunchy_aumid, "tipo": "streaming"},
        "nitrosense": {"encontrado": bool(nitrosense), "path": nitrosense, "tipo": "jogo"},
        "sunshine": {"encontrado": bool(sunshine), "path": sunshine, "tipo": "opcional"},
        "peace_eq": {"encontrado": bool(peace_ok), "path": None, "tipo": "opcional"},
    }


def find_tailscale_exe() -> str | None:
    return _first_existing([
        r"%PROGRAMFILES%\Tailscale\tailscale.exe",
        r"%PROGRAMFILES(X86)%\Tailscale\tailscale.exe",
    ]) or shutil.which("tailscale")


def probe_tailscale_status(port: int = 8765, run_fn=None, find_exe_fn=None) -> dict:
    """Consulta somente leitura do Tailscale e do Tailscale Serve (sem funnel, sem IPs privados)."""
    exe = (find_exe_fn or find_tailscale_exe)()
    if not exe:
        return {
            "instalado": False,
            "conectado": False,
            "serve_ativo": False,
            "funnel_ativo": False,
            "estado": "nao_instalado",
            "dns_name": None,
            "painel_url": None,
            "celular_detectado": False,
            "link_oficial": "https://tailscale.com/download",
            "mensagem": "O Tailscale ainda não está instalado neste notebook. Ele é gratuito e cria uma rede privada entre seu celular e o PC.",
        }

    runner = run_fn or subprocess.run
    try:
        st_proc = runner(
            [exe, "status", "--json"],
            capture_output=True,
            text=True,
            timeout=4,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return {
            "instalado": True,
            "conectado": False,
            "serve_ativo": False,
            "funnel_ativo": False,
            "estado": "desconectado",
            "dns_name": None,
            "painel_url": None,
            "celular_detectado": False,
            "link_oficial": "https://tailscale.com/download",
            "mensagem": "O Tailscale está instalado, mas não respondeu agora. Abra o ícone dele perto do relógio.",
        }

    if getattr(st_proc, "returncode", 1) != 0 or not (st_proc.stdout or "").strip():
        return {
            "instalado": True,
            "conectado": False,
            "serve_ativo": False,
            "funnel_ativo": False,
            "estado": "desconectado",
            "dns_name": None,
            "painel_url": None,
            "celular_detectado": False,
            "link_oficial": "https://tailscale.com/download",
            "mensagem": "O Tailscale está instalado, mas precisa ser conectado. Clique no ícone dele perto do relógio e entre na sua conta.",
        }

    try:
        data = json.loads(st_proc.stdout)
    except ValueError:
        data = {}

    backend_state = str(data.get("BackendState") or "")
    conectado = backend_state == "Running"
    self_node = data.get("Self") or {}
    dns_raw = str(self_node.get("DNSName") or "").strip().rstrip(".").lower()
    dns_name = dns_raw if dns_raw.endswith(".ts.net") and re.fullmatch(r"[a-z0-9.\-]+", dns_raw) else None

    celular_detectado = False
    for peer in (data.get("Peer") or {}).values():
        os_name = str(peer.get("OS") or "").lower()
        if os_name in ("android", "ios"):
            celular_detectado = True
            break

    if not conectado:
        return {
            "instalado": True,
            "conectado": False,
            "serve_ativo": False,
            "funnel_ativo": False,
            "estado": "sem_login",
            "dns_name": dns_name,
            "painel_url": None,
            "celular_detectado": celular_detectado,
            "link_oficial": "https://tailscale.com/download",
            "mensagem": "Entre na sua conta no ícone do Tailscale perto do relógio para conectar o notebook.",
        }

    serve_ativo = False
    funnel_ativo = False
    try:
        sv_proc = runner(
            [exe, "serve", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=4,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
        raw_sv = (sv_proc.stdout or "").strip()
        if getattr(sv_proc, "returncode", 1) == 0 and raw_sv:
            sv_json = json.loads(raw_sv)
            allow_funnel = sv_json.get("AllowFunnel") or {}
            funnel_ativo = any(bool(v) for v in allow_funnel.values()) if isinstance(allow_funnel, dict) else False
            if f"127.0.0.1:{int(port)}" in raw_sv or f"localhost:{int(port)}" in raw_sv:
                serve_ativo = True
    except Exception:
        try:
            sv_txt = runner(
                [exe, "serve", "status"],
                capture_output=True,
                text=True,
                timeout=4,
                shell=False,
                stdin=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
            )
            txt = (sv_txt.stdout or "").lower()
            if f"127.0.0.1:{int(port)}" in txt or f"localhost:{int(port)}" in txt:
                serve_ativo = True
            if "funnel on" in txt:
                funnel_ativo = True
        except Exception:
            pass

    painel_url = f"https://{dns_name}/painel" if (dns_name and serve_ativo) else None
    if funnel_ativo:
        estado = "funnel_alerta"
        msg = "Atenção: o acesso público (Funnel) está ligado no Tailscale. Recomendamos desligá-lo para manter tudo só na sua rede privada."
    elif serve_ativo:
        estado = "pronto"
        msg = "Rede privada pronta! Seu celular já pode abrir o painel com segurança."
    else:
        estado = "serve_pendente"
        msg = "O Tailscale está conectado! Falta apenas um toque para liberar o endereço privado deste painel."

    return {
        "instalado": True,
        "conectado": True,
        "serve_ativo": serve_ativo,
        "funnel_ativo": funnel_ativo,
        "estado": estado,
        "dns_name": dns_name,
        "painel_url": painel_url,
        "celular_detectado": celular_detectado,
        "link_oficial": "https://tailscale.com/download",
        "mensagem": msg,
    }


def configure_private_network(port: int = 8765, run_fn=None, find_exe_fn=None) -> tuple[int, dict]:
    """Ativa Tailscale Serve privado (HTTPS 443 -> 127.0.0.1:<port>). NUNCA usa funnel nem firewall."""
    p = int(port)
    if not (1024 <= p <= 65535):
        return 400, {"ok": False, "error": "Porta invalida para rede privada."}

    exe = (find_exe_fn or find_tailscale_exe)()
    if not exe:
        return 400, {
            "ok": False,
            "estado": "nao_instalado",
            "link_oficial": "https://tailscale.com/download",
            "message": "O Tailscale ainda não está instalado. Baixe a versão oficial gratuita e tente de novo.",
        }

    st = probe_tailscale_status(port=p, run_fn=run_fn, find_exe_fn=lambda: exe)
    if not st["conectado"]:
        return 400, {
            "ok": False,
            "estado": st["estado"],
            "link_oficial": "https://tailscale.com/download",
            "message": st["mensagem"],
        }

    argv = [exe, "serve", "--bg", "--https=443", f"http://127.0.0.1:{p}"]
    runner = run_fn or subprocess.run
    try:
        res = runner(
            argv,
            capture_output=True,
            text=True,
            timeout=15,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return 500, {
            "ok": False,
            "estado": "erro",
            "message": "Não consegui conversar com o Tailscale agora. Confira se ele está aberto perto do relógio e tente de novo.",
        }

    combined = f"{getattr(res, 'stdout', '') or ''}\n{getattr(res, 'stderr', '') or ''}".lower()
    if getattr(res, "returncode", 1) != 0:
        if "https" in combined and ("enable" in combined or "not enabled" in combined or "admin" in combined or "serve is not enabled" in combined):
            return 400, {
                "ok": False,
                "estado": "https_desabilitado",
                "link_oficial": "https://login.tailscale.com/admin/dns",
                "message": "Falta ativar 'HTTPS Certificates' e 'Serve' no painel gratuito do Tailscale. Depois é só tocar em tentar de novo.",
            }
        return 400, {
            "ok": False,
            "estado": "erro",
            "message": "O Tailscale não conseguiu ativar o endereço privado agora. Confira se você está conectado na sua conta e tente novamente.",
        }

    after = probe_tailscale_status(port=p, run_fn=run_fn, find_exe_fn=lambda: exe)
    return 200, {
        "ok": True,
        "estado": after["estado"],
        "dns_name": after["dns_name"],
        "painel_url": after["painel_url"],
        "tailscale": after,
        "message": "Acesso privado ativado! Somente os seus aparelhos conectados no Tailscale conseguem abrir este painel.",
    }


def probe_autostart_status(task_name: str = "Chulapito PC Bridge") -> dict:
    """Confere HKCU\\...\\Run (novo instalador sem UAC) e Tarefa Agendada legada."""
    hkcu_ok = False
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                val, _ = winreg.QueryValueEx(k, "ChulapitoPCBridge")
                if val:
                    hkcu_ok = True
        except Exception:
            pass
    if hkcu_ok:
        return {"ativo": True, "modo": "registro_usuario", "detalhe": "Inicia automaticamente ao entrar no Windows."}

    if os.name == "nt":
        try:
            schtasks = os.path.expandvars(r"%SystemRoot%\System32\schtasks.exe")
            proc = subprocess.run(
                [schtasks, "/Query", "/TN", task_name],
                capture_output=True,
                text=True,
                timeout=4,
                shell=False,
                stdin=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
            )
            if proc.returncode == 0:
                return {"ativo": True, "modo": "tarefa_agendada", "detalhe": "Inicia automaticamente pela tarefa agendada do Windows."}
        except Exception:
            pass
    return {"ativo": False, "modo": "desativado", "detalhe": "Ainda não está configurado para ligar junto com o Windows."}


def build_onboarding_detection(
    cfg: dict,
    monitors_count: int = 1,
    port: int = 8765,
    apps_probe_fn=None,
    ts_probe_fn=None,
    autostart_probe_fn=None,
) -> dict:
    """Gera retrato sanitizado para o assistente (zero usernames, zero caminhos pessoais)."""
    raw_apps = (apps_probe_fn or probe_installed_apps_internal)()
    ts = (ts_probe_fn or probe_tailscale_status)(port=port)
    autostart = (autostart_probe_fn or probe_autostart_status)()

    apps_public = []
    for app_id in ("chrome", "edge", "vscode", "discord", "steam", "spotify", "prime_video", "crunchyroll", "nitrosense", "sunshine", "peace_eq"):
        info = raw_apps.get(app_id) or {}
        apps_public.append({
            "id": app_id,
            "nome": APP_LABELS[app_id],
            "encontrado": bool(info.get("encontrado")),
            "tipo": info.get("tipo", "app"),
        })

    navegador_padrao = "chrome" if (raw_apps.get("chrome") or {}).get("encontrado") else (
        "edge" if (raw_apps.get("edge") or {}).get("encontrado") else "chrome"
    )
    jogo_sugerido = [a for a in ("discord", "steam", "spotify", "nitrosense") if (raw_apps.get(a) or {}).get("encontrado")]
    streamings_disponiveis = ["youtube"]
    if (raw_apps.get("prime_video") or {}).get("encontrado") or (raw_apps.get("chrome") or {}).get("encontrado") or (raw_apps.get("edge") or {}).get("encontrado"):
        streamings_disponiveis.append("prime_video")
    if (raw_apps.get("crunchyroll") or {}).get("encontrado") or (raw_apps.get("chrome") or {}).get("encontrado") or (raw_apps.get("edge") or {}).get("encontrado"):
        streamings_disponiveis.append("crunchyroll")

    return {
        "ok": True,
        "onboarding_concluido": is_onboarding_completed(cfg),
        "nome_notebook_sugerido": get_notebook_name(cfg) if cfg.get("nome_notebook") else get_default_notebook_name(),
        "navegador_padrao": navegador_padrao,
        "apps": apps_public,
        "apps_habilitados": get_enabled_apps(cfg),
        "monitores": max(1, int(monitors_count or 1)),
        "modos_recomendados": {
            "cinema": True,
            "jogo": True,
            "jogo_apps": jogo_sugerido,
            "estudo": True,
            "servicos_cinema": streamings_disponiveis,
        },
        "tailscale": ts,
        "inicializacao_automatica": autostart,
    }


def apply_onboarding_config(
    config_path: Path,
    current_cfg: dict,
    payload: dict,
    validate_https_url_fn=None,
    apps_probe_fn=None,
) -> tuple[int, dict, dict | None]:
    """Valida escolhas do assistente e grava config.json atomicamente (nunca aceita caminho livre)."""
    if not isinstance(payload, dict):
        return 400, {"ok": False, "error": "Dados do assistente invalidos."}, None

    allowed_keys = {"command", "nome_notebook", "navegador", "apps_selecionados", "servicos_cinema", "canvas_url", "concluir", "modos"}
    extras = set(payload.keys()) - allowed_keys
    if extras:
        return 400, {"ok": False, "error": "Campos nao permitidos no assistente."}, None

    nome = str(payload.get("nome_notebook", current_cfg.get("nome_notebook") or "Meu Notebook")).strip()
    nome = _CTRL_RE.sub("", nome)
    if not _SAFE_NAME_RE.fullmatch(nome):
        return 400, {"ok": False, "error": "Use um nome simples para o notebook (ate 40 caracteres)."}, None

    navegador = str(payload.get("navegador", "chrome")).strip().lower()
    if navegador not in ALLOWED_BROWSERS:
        return 400, {"ok": False, "error": "Navegador nao suportado."}, None

    apps_in = payload.get("apps_selecionados", [])
    if not isinstance(apps_in, list) or len(apps_in) > len(ALLOWED_ONBOARDING_APP_IDS):
        return 400, {"ok": False, "error": "Lista de aplicativos invalida."}, None
    apps_sel = []
    for item in apps_in:
        aid = str(item).strip().lower()
        if aid not in ALLOWED_ONBOARDING_APP_IDS:
            return 400, {"ok": False, "error": "Aplicativo nao permitido na lista."}, None
        if aid not in apps_sel:
            apps_sel.append(aid)

    serv_in = payload.get("servicos_cinema", ["youtube"])
    if not isinstance(serv_in, list) or len(serv_in) > len(ALLOWED_CINEMA_SERVICES):
        return 400, {"ok": False, "error": "Lista de streamings invalida."}, None
    serv_sel = []
    for s in serv_in:
        sid = str(s).strip().lower()
        if sid not in ALLOWED_CINEMA_SERVICES:
            return 400, {"ok": False, "error": "Servico de streaming invalido."}, None
        if sid not in serv_sel:
            serv_sel.append(sid)
    if not serv_sel:
        serv_sel = ["youtube"]

    canvas_url = str(payload.get("canvas_url") or "").strip()
    if canvas_url:
        if validate_https_url_fn:
            clean_url, err = validate_https_url_fn(canvas_url)
            if err or not clean_url:
                return 400, {"ok": False, "error": "O link de estudo precisa comecar com https:// e ser valido."}, None
            canvas_url = clean_url
        elif not canvas_url.lower().startswith("https://"):
            return 400, {"ok": False, "error": "O link de estudo precisa comecar com https://."}, None

    concluir = payload.get("concluir", True)
    if not isinstance(concluir, bool):
        return 400, {"ok": False, "error": "Campo concluir invalido."}, None

    # Re-executa probes internos (nunca aceita caminho vindo do cliente)
    detected = (apps_probe_fn or probe_installed_apps_internal)()
    updated = json.loads(json.dumps(current_cfg))
    cmds = updated.setdefault("commands", {})

    # Navegador padrao verificado
    browser_info = detected.get(navegador) or {}
    if browser_info.get("encontrado") and browser_info.get("path"):
        updated["browser_path"] = browser_info["path"]
    elif (detected.get("edge") or {}).get("path"):
        updated["browser_path"] = detected["edge"]["path"]
    elif (detected.get("chrome") or {}).get("path"):
        updated["browser_path"] = detected["chrome"]["path"]

    # Vincula comandos apenas para apps realmente detectados
    for app_id in ("chrome", "edge", "vscode", "discord", "steam", "spotify", "nitrosense"):
        info = detected.get(app_id) or {}
        if app_id in apps_sel and info.get("encontrado") and info.get("path"):
            cmd_key = f"abrir_{app_id}"
            cmds[cmd_key] = {"action": "open_path", "target": info["path"]}

    if "prime_video" in serv_sel or "prime_video" in apps_sel:
        pv_info = detected.get("prime_video") or {}
        if pv_info.get("encontrado") and pv_info.get("aumid"):
            cmds["abrir_prime_video_app"] = {
                "action": "open_store_app",
                "aumid": pv_info["aumid"],
                "streaming_service": "prime_video",
                "secondary_fullscreen": True,
                "window_processes": ["msedge.exe"],
                "window_title_hints": ["prime video", "amazon"],
            }
        else:
            cmds["abrir_prime_video_app"] = {
                "action": "open_url",
                "url": PRIME_VIDEO_URL,
                "streaming_service": "prime_video",
                "secondary_fullscreen": True,
                "window_title_hints": ["prime video"],
            }

    if "crunchyroll" in serv_sel or "crunchyroll" in apps_sel:
        cr_info = detected.get("crunchyroll") or {}
        if cr_info.get("encontrado") and cr_info.get("aumid"):
            cmds["abrir_crunchyroll"] = {
                "action": "open_store_app",
                "aumid": cr_info["aumid"],
                "streaming_service": "crunchyroll",
                "secondary_fullscreen": True,
                "window_processes": ["msedge.exe"],
                "window_title_hints": ["crunchyroll"],
            }
        else:
            cmds["abrir_crunchyroll"] = {
                "action": "open_url",
                "url": CRUNCHYROLL_URL,
                "streaming_service": "crunchyroll",
                "secondary_fullscreen": True,
                "window_title_hints": ["crunchyroll"],
            }

    # Atualiza modos sensatos com base nos apps existentes
    jogo_open = [f"abrir_{a}" for a in ("discord", "steam", "spotify", "nitrosense") if a in apps_sel and f"abrir_{a}" in cmds]
    if "modo_jogo" in cmds and isinstance(cmds["modo_jogo"], dict):
        cmds["modo_jogo"]["open_commands"] = jogo_open
    else:
        cmds["modo_jogo"] = {"action": "modo_jogo", "open_commands": jogo_open}

    estudo_cfg = cmds.get("modo_estudo") if isinstance(cmds.get("modo_estudo"), dict) else {"action": "modo_estudo"}
    estudo_cfg["action"] = "modo_estudo"
    if canvas_url:
        estudo_cfg["canvas_url"] = canvas_url
    cmds["modo_estudo"] = estudo_cfg

    cinema_cfg = cmds.get("modo_cinema") if isinstance(cmds.get("modo_cinema"), dict) else {"action": "modo_cinema"}
    cinema_cfg["action"] = "modo_cinema"
    cinema_cfg["default_streaming"] = serv_sel[0]
    cmds["modo_cinema"] = cinema_cfg

    updated["nome_notebook"] = nome
    updated["apps_habilitados"] = apps_sel
    updated["servicos_cinema"] = serv_sel
    if concluir:
        updated["onboarding_concluido"] = True

    atomic_write_json(config_path, updated)
    return 200, {
        "ok": True,
        "nome_notebook": nome,
        "apps_habilitados": apps_sel,
        "servicos_cinema": serv_sel,
        "onboarding_concluido": bool(updated.get("onboarding_concluido")),
        "message": "Configuração salva! Seu painel já está pronto para usar.",
    }, updated


def build_diagnostics_report(
    cfg: dict,
    token_path: Path,
    token_loaded: bool,
    panel_path: Path,
    port: int,
    uptime_sec: int,
    version: str,
    apps_probe_fn=None,
    ts_probe_fn=None,
    autostart_probe_fn=None,
    mirror_diag_item: dict | None = None,
) -> dict:
    """Relatorio amigavel em portugues simples com acoes permitidas (zero codigo tecnico cru)."""
    ts = (ts_probe_fn or probe_tailscale_status)(port=port)
    apps = (apps_probe_fn or probe_installed_apps_internal)()
    autostart = (autostart_probe_fn or probe_autostart_status)()

    found_main = [APP_LABELS[k] for k in ("chrome", "edge", "steam", "spotify", "discord", "prime_video", "crunchyroll") if (apps.get(k) or {}).get("encontrado")]
    mins_up = max(0, int(uptime_sec) // 60)

    itens = [
        {
            "id": "ponte",
            "titulo": "Ponte no notebook",
            "status": "ok",
            "explicacao": f"Tudo funcionando normalmente (versão {version}, no ar há {mins_up} min).",
            "acao_resolver": None,
            "acao_rotulo": None,
        },
        {
            "id": "rede_privada",
            "titulo": "Rede privada (Tailscale)",
            "status": "ok" if ts.get("estado") == "pronto" else ("erro" if ts.get("funnel_ativo") else "aviso"),
            "explicacao": ts.get("mensagem") or "Confira o Tailscale no notebook.",
            "acao_resolver": (
                "abrir_link_tailscale" if not ts.get("instalado")
                else ("ativar_tailscale_serve" if ts.get("estado") == "serve_pendente" else None)
            ),
            "acao_rotulo": (
                "Baixar Tailscale" if not ts.get("instalado")
                else ("Ativar acesso privado" if ts.get("estado") == "serve_pendente" else None)
            ),
            "link_oficial": ts.get("link_oficial"),
        },
        {
            "id": "chave",
            "titulo": "Chave de acesso",
            "status": "ok" if (token_loaded and Path(token_path).exists()) else "erro",
            "explicacao": (
                "Sua chave privada está protegida neste notebook."
                if (token_loaded and Path(token_path).exists())
                else "Não encontrei o arquivo da chave de acesso. Reinicie o instalador ou reconecte o aparelho."
            ),
            "acao_resolver": None if (token_loaded and Path(token_path).exists()) else "trocar_chave",
            "acao_rotulo": None if (token_loaded and Path(token_path).exists()) else "Conectar de novo",
        },
        {
            "id": "painel",
            "titulo": "Painel e cache",
            "status": "ok" if Path(panel_path).exists() else "erro",
            "explicacao": (
                "A interface do painel está íntegra e pronta para celular e computador."
                if Path(panel_path).exists()
                else "Os arquivos do painel estão incompletos. Use a atualização ou reinstale o pacote."
            ),
            "acao_resolver": "limpar_cache_painel" if Path(panel_path).exists() else None,
            "acao_rotulo": "Recarregar painel" if Path(panel_path).exists() else None,
        },
        {
            "id": "apps",
            "titulo": "Apps principais",
            "status": "ok" if found_main else "aviso",
            "explicacao": (
                f"Encontrados: {', '.join(found_main[:5])}" + (" e mais." if len(found_main) > 5 else ".")
                if found_main
                else "Nenhum programa extra foi detectado ainda. Controle de volume e mídia funciona mesmo assim."
            ),
            "acao_resolver": "abrir_assistente_apps",
            "acao_rotulo": "Revisar apps",
        },
        {
            "id": "inicializacao",
            "titulo": "Inicialização automática",
            "status": "ok" if autostart.get("ativo") else "aviso",
            "explicacao": autostart.get("detalhe") or "Verifique se a ponte sobe sozinha ao ligar o PC.",
            "acao_resolver": None if autostart.get("ativo") else "instalar_inicializacao",
            "acao_rotulo": None if autostart.get("ativo") else "Ativar inicialização",
        },
    ]
    if isinstance(mirror_diag_item, dict) and mirror_diag_item.get("id") == "espelho":
        itens.append(mirror_diag_item)

    statuses = {i["status"] for i in itens}
    if "erro" in statuses:
        geral = "erro"
        resumo = "Encontrei um ponto que precisa de atenção. Veja as orientações abaixo."
    elif "aviso" in statuses:
        geral = "aviso"
        resumo = "A ponte está no ar! Há pequenos ajustes opcionais disponíveis abaixo."
    else:
        geral = "ok"
        resumo = "Tudo certo! Seu notebook e o painel estão prontos para uso."

    return {
        "ok": True,
        "status_geral": geral,
        "resumo": resumo,
        "verificado_em": datetime.datetime.now().strftime("%H:%M"),
        "painel_url_privada": ts.get("painel_url"),
        "itens": itens,
    }
