"""Instalador e desinstalador limpo em Python puro (zero UAC admin, zero shell=True).

Usa HKCU\\...\\Run para inicializacao automatica (com watchdog em launcher.py) e
HKCU\\...\\Uninstall para aparecer em Apps & Recursos do Windows.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import onboarding  # noqa: E402
from version import read_version  # noqa: E402

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
UNINSTALL_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\ChulapitoPCBridge"
RUN_VALUE_NAME = "ChulapitoPCBridge"
LEGACY_TASK_NAME = "Chulapito PC Bridge"

APP_COPY_DIRS = ("bridge", "web", "scripts", "python")
APP_COPY_FILES = ("VERSION", "config.example.json", "LICENSE", "README.md")
DATA_NAMES = (
    "config.json",
    "token.txt",
    "data",
    "backups",
    "logs",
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
    "peace_backup_original",
)


def default_install_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "ChulapitoPCBridge"


def _find_pythonw_exe(install_dir: Path) -> str:
    emb_w = install_dir / "python" / "pythonw.exe"
    if emb_w.exists():
        return str(emb_w)
    emb = install_dir / "python" / "python.exe"
    if emb.exists():
        return str(emb)
    cur = Path(sys.executable)
    sib_w = cur.with_name("pythonw.exe")
    return str(sib_w if sib_w.exists() else cur)


def _default_register_autostart(install_dir: Path, data_dir: Path) -> None:
    if os.name != "nt":
        return
    import winreg
    pyw = _find_pythonw_exe(install_dir)
    launcher = install_dir / "bridge" / "launcher.py"
    cmd = f'"{pyw}" "{launcher}" --install-dir "{install_dir}" --data-dir "{data_dir}" --autostart'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH) as k:
        winreg.SetValueEx(k, RUN_VALUE_NAME, 0, winreg.REG_SZ, cmd)


def _default_remove_autostart(install_dir: Path | None = None) -> None:
    if os.name == "nt":
        import winreg
        target_low = str(Path(install_dir).resolve()).lower() if install_dir is not None else None
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                try:
                    val, _ = winreg.QueryValueEx(k, RUN_VALUE_NAME)
                except FileNotFoundError:
                    val = None
                if val and (target_low is None or target_low in str(val).lower()):
                    winreg.DeleteValue(k, RUN_VALUE_NAME)
        except FileNotFoundError:
            pass
        except OSError:
            pass
        try:
            schtasks = os.path.expandvars(r"%SystemRoot%\System32\schtasks.exe")
            should_delete_task = target_low is None
            if target_low is not None:
                q = subprocess.run(
                    [schtasks, "/Query", "/TN", LEGACY_TASK_NAME, "/V", "/FO", "LIST"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    shell=False,
                    stdin=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                )
                if q.returncode == 0 and target_low in (q.stdout or "").lower():
                    should_delete_task = True
            if should_delete_task:
                subprocess.run(
                    [schtasks, "/Delete", "/TN", LEGACY_TASK_NAME, "/F"],
                    capture_output=True,
                    timeout=5,
                    shell=False,
                    stdin=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                )
        except Exception:
            pass


def _default_register_uninstall(install_dir: Path, version: str) -> None:
    if os.name != "nt":
        return
    import winreg
    pyw = _find_pythonw_exe(install_dir)
    inst_py = install_dir / "bridge" / "installer.py"
    uninst_cmd = f'"{pyw}" "{inst_py}" --uninstall --install-dir "{install_dir}"'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_PATH) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "Chulapito PC Bridge")
        winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, str(version))
        winreg.SetValueEx(k, "Publisher", 0, winreg.REG_SZ, "Chulapito PC Bridge")
        winreg.SetValueEx(k, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
        winreg.SetValueEx(k, "UninstallString", 0, winreg.REG_SZ, uninst_cmd)
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)


def _default_remove_uninstall(install_dir: Path | None = None) -> None:
    if os.name != "nt":
        return
    import winreg
    target_low = str(Path(install_dir).resolve()).lower() if install_dir is not None else None
    try:
        if target_low is not None:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_PATH, 0, winreg.KEY_READ) as k:
                loc, _ = winreg.QueryValueEx(k, "InstallLocation")
                if not loc or target_low not in str(loc).lower():
                    return
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_PATH)
    except FileNotFoundError:
        pass
    except OSError:
        pass


def _create_shortcut(lnk_path: Path, target: str, arguments: str, work_dir: str, description: str) -> None:
    if os.name != "nt":
        return
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    ps_exe = os.path.expandvars(r"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe")
    # Passa tudo via variaveis de ambiente (zero interpolacao de strings/injecao no comando PowerShell)
    env = os.environ.copy()
    env["CHU_LNK"] = str(lnk_path)
    env["CHU_TGT"] = str(target)
    env["CHU_ARG"] = str(arguments)
    env["CHU_WD"] = str(work_dir)
    env["CHU_DESC"] = str(description)
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "$s = $ws.CreateShortcut($env:CHU_LNK); "
        "$s.TargetPath = $env:CHU_TGT; "
        "$s.Arguments = $env:CHU_ARG; "
        "$s.WorkingDirectory = $env:CHU_WD; "
        "$s.Description = $env:CHU_DESC; "
        "$s.Save()"
    )
    subprocess.run(
        [ps_exe, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script],
        env=env,
        capture_output=True,
        timeout=8,
        shell=False,
        stdin=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW,
    )


def _default_create_shortcuts(install_dir: Path, data_dir: Path) -> list[Path]:
    if os.name != "nt":
        return []
    start_menu = Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Chulapito PC Bridge"))
    pyw = _find_pythonw_exe(install_dir)
    created = []
    lnk_open = start_menu / "Abrir Painel Chulapito.lnk"
    _create_shortcut(lnk_open, "http://127.0.0.1:8765/painel", "", str(install_dir), "Abrir o painel do Chulapito PC Bridge")
    created.append(lnk_open)
    lnk_start = start_menu / "Iniciar Ponte.lnk"
    _create_shortcut(
        lnk_start,
        pyw,
        f'"{install_dir / "bridge" / "launcher.py"}" --install-dir "{install_dir}" --data-dir "{data_dir}" --open-setup',
        str(install_dir),
        "Iniciar a ponte Chulapito em segundo plano",
    )
    created.append(lnk_start)
    lnk_uninst = start_menu / "Desinstalar Chulapito.lnk"
    _create_shortcut(
        lnk_uninst,
        pyw,
        f'"{install_dir / "bridge" / "installer.py"}" --uninstall --install-dir "{install_dir}"',
        str(install_dir),
        "Desinstalar o Chulapito PC Bridge",
    )
    created.append(lnk_uninst)
    return created


def _default_remove_shortcuts() -> None:
    if os.name != "nt":
        return
    start_menu = Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Chulapito PC Bridge"))
    if start_menu.exists():
        shutil.rmtree(start_menu, ignore_errors=True)
    desktop_lnk = Path(os.path.expandvars(r"%USERPROFILE%\Desktop\Chulapito PC Bridge.lnk"))
    if desktop_lnk.exists():
        try:
            desktop_lnk.unlink()
        except OSError:
            pass


def _verify_pid_belongs_to_install(pid: int, install_dir: Path) -> bool:
    if os.name != "nt" or pid <= 0:
        return False
    ps_exe = os.path.expandvars(r"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe")
    env = os.environ.copy()
    env["CHU_PID"] = str(int(pid))
    script = (
        "$p = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $env:CHU_PID) -ErrorAction SilentlyContinue; "
        "if ($p) { Write-Output ($p.CommandLine + '|' + $p.ExecutablePath) }"
    )
    try:
        res = subprocess.run(
            [ps_exe, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script],
            env=env,
            capture_output=True,
            text=True,
            timeout=6,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
        out = (res.stdout or "").lower()
        target_str = str(install_dir).lower()
        return target_str in out and ("server.py" in out or "launcher.py" in out)
    except Exception:
        return False


def stop_bridge_by_pid(install_dir: Path, data_dir: Path, verify_pid_fn=None, terminate_fn=None) -> list[int]:
    """Para SOMENTE os PIDs verificados deste install_dir (nunca mata outros Python)."""
    pid_path = data_dir / "bridge.pid"
    if not pid_path.exists():
        return []
    try:
        meta = json.loads(pid_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    verifier = verify_pid_fn or _verify_pid_belongs_to_install
    stopped = []
    for key in ("launcher_pid", "pid"):
        raw = meta.get(key)
        if not isinstance(raw, int) or raw <= 0:
            continue
        if not verifier(raw, install_dir):
            continue
        if terminate_fn is not None:
            terminate_fn(raw)
            stopped.append(raw)
            continue
        if os.name == "nt":
            try:
                taskkill = os.path.expandvars(r"%SystemRoot%\System32\taskkill.exe")
                subprocess.run(
                    [taskkill, "/PID", str(raw), "/T", "/F"],
                    capture_output=True,
                    timeout=5,
                    shell=False,
                    stdin=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                )
                stopped.append(raw)
            except Exception:
                pass
    try:
        if pid_path.exists():
            pid_path.unlink()
    except OSError:
        pass
    return stopped


def wait_for_health(port: int = 8765, timeout_sec: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    url = f"http://127.0.0.1:{int(port)}/health"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    if data.get("ok") is True and data.get("service") == "chulapito-pc-bridge":
                        return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


def install_bridge(
    source_dir: Path,
    install_dir: Path,
    data_dir: Path | None = None,
    register_autostart: bool = True,
    create_shortcuts: bool = True,
    start_service: bool = False,
    open_setup: bool = False,
    register_autostart_fn=None,
    register_uninstall_fn=None,
    create_shortcuts_fn=None,
    run_acl_fn=None,
) -> dict:
    """Instala a ponte de forma idempotente, sem sobrescrever token/config e com rollback se falhar."""
    src = Path(source_dir).resolve()
    dst = Path(install_dir).resolve()
    data = Path(data_dir).resolve() if data_dir else (dst / "data")
    dst.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)

    had_existing_app = (dst / "bridge" / "server.py").exists()
    copied_items: list[Path] = []
    try:
        for d in APP_COPY_DIRS:
            sd = src / d
            if sd.is_dir():
                dd = dst / d
                if dd.exists():
                    shutil.rmtree(dd)
                shutil.copytree(sd, dd, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                copied_items.append(dd)
        for fname in APP_COPY_FILES:
            sf = src / fname
            if sf.is_file():
                df = dst / fname
                shutil.copy2(sf, df)
                copied_items.append(df)

        # Config e token (NUNCA sobrescreve instalacao existente, NUNCA imprime segredo)
        cfg, cfg_created = onboarding.ensure_config_exists(data / "config.json", dst / "config.example.json")
        _, token_created = onboarding.load_or_create_token_safe(data / "token.txt", run_acl_fn=run_acl_fn)
        ver = read_version(dst)

        if register_autostart:
            (register_autostart_fn or _default_register_autostart)(dst, data)
        (register_uninstall_fn or _default_register_uninstall)(dst, ver)
        if create_shortcuts:
            (create_shortcuts_fn or _default_create_shortcuts)(dst, data)

        health_ok = False
        if start_service:
            pyw = _find_pythonw_exe(dst)
            launcher = dst / "bridge" / "launcher.py"
            cmd = [pyw, str(launcher), "--install-dir", str(dst), "--data-dir", str(data)]
            if open_setup:
                cmd.append("--open-setup")
            subprocess.Popen(
                cmd,
                cwd=str(dst),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
                creationflags=CREATE_NO_WINDOW,
            )
            health_ok = wait_for_health(int(cfg.get("port", 8765)), timeout_sec=15.0)
            if not health_ok:
                raise RuntimeError("A ponte não respondeu após iniciar.")

        return {
            "ok": True,
            "versao": ver,
            "install_dir": str(dst),
            "data_dir": str(data),
            "config_criada": cfg_created,
            "token_criado": token_created,
            "inicializacao_automatica": bool(register_autostart),
            "health_ok": health_ok,
            "message": "Chulapito PC Bridge instalado com sucesso!",
        }
    except Exception as exc:
        # Rollback limpo se era uma instalacao nova
        if not had_existing_app:
            stop_bridge_by_pid(dst, data)
            for item in copied_items:
                try:
                    if item.is_dir():
                        shutil.rmtree(item, ignore_errors=True)
                    elif item.exists():
                        item.unlink()
                except OSError:
                    pass
            try:
                _default_remove_autostart()
                _default_remove_uninstall()
                _default_remove_shortcuts()
            except Exception:
                pass
        return {
            "ok": False,
            "error": str(exc) or "Falha durante a instalação. Nenhuma alteração incompleta foi mantida.",
        }


def uninstall_bridge(
    install_dir: Path,
    data_dir: Path | None = None,
    keep_data: bool = True,
    stop_fn=None,
    remove_autostart_fn=None,
    remove_uninstall_fn=None,
    remove_shortcuts_fn=None,
) -> dict:
    """Remove ponte, inicializacao e atalhos com seguranca (keep_data=True preserva config/token/historico)."""
    dst = Path(install_dir).resolve()
    data = Path(data_dir).resolve() if data_dir else (dst / "data")

    stopped = (stop_fn or stop_bridge_by_pid)(dst, data)
    if remove_autostart_fn is not None:
        remove_autostart_fn()
    else:
        _default_remove_autostart(dst)
    if remove_uninstall_fn is not None:
        remove_uninstall_fn()
    else:
        _default_remove_uninstall(dst)
    (remove_shortcuts_fn or _default_remove_shortcuts)()

    for d in APP_COPY_DIRS + ("previous", "staging", ".update_staging"):
        p = dst / d
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)
    for fname in APP_COPY_FILES:
        f = dst / fname
        if f.exists():
            try:
                f.unlink()
            except OSError:
                pass

    if not keep_data:
        if data.exists() and data != dst:
            shutil.rmtree(data, ignore_errors=True)
        for name in DATA_NAMES:
            p = dst / name
            if p.exists():
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    try:
                        p.unlink()
                    except OSError:
                        pass
        if dst.exists():
            try:
                if not any(dst.iterdir()):
                    dst.rmdir()
            except OSError:
                pass
        # Se o proprio python embutido dentro de dst estiver executando a desinstalacao,
        # agenda remocao silenciosa apos 2s para nao deixar arquivos travados/orfaos.
        if os.name == "nt" and dst.exists():
            try:
                exe_path = Path(sys.executable).resolve()
                if exe_path.is_relative_to(dst):
                    ps_exe = os.path.expandvars(r"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe")
                    env = os.environ.copy()
                    env["CHU_DEL_DIR"] = str(dst)
                    subprocess.Popen(
                        [
                            ps_exe,
                            "-NoProfile",
                            "-NonInteractive",
                            "-WindowStyle",
                            "Hidden",
                            "-Command",
                            "Start-Sleep -Seconds 2; if (Test-Path -LiteralPath $env:CHU_DEL_DIR) { Remove-Item -LiteralPath $env:CHU_DEL_DIR -Recurse -Force -ErrorAction SilentlyContinue }",
                        ],
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        shell=False,
                        creationflags=CREATE_NO_WINDOW,
                    )
            except Exception:
                pass

    return {
        "ok": True,
        "dados_mantidos": bool(keep_data),
        "pids_parados": stopped,
        "message": (
            "Ponte desinstalada. Suas configurações e histórico foram mantidos."
            if keep_data
            else "Ponte desinstalada por completo sem deixar arquivos órfãos."
        ),
    }


def _prompt_keep_data_gui() -> bool:
    if os.name != "nt":
        return True
    try:
        import ctypes
        MB_YESNOCANCEL = 0x03
        MB_ICONQUESTION = 0x20
        MB_DEFBUTTON1 = 0x00
        IDYES = 6
        IDNO = 7
        res = ctypes.windll.user32.MessageBoxW(
            0,
            "Deseja MANTER suas configurações, chave de acesso e histórico para uma futura reinstalação?\n\n"
            "• Sim: remove apenas o programa e mantém seus dados.\n"
            "• Não: remove tudo (exceto sua pasta Downloads\\Chulapito).",
            "Desinstalar Chulapito PC Bridge",
            MB_YESNOCANCEL | MB_ICONQUESTION | MB_DEFBUTTON1,
        )
        if res == IDYES:
            return True
        if res == IDNO:
            return False
        raise SystemExit(0)
    except SystemExit:
        raise
    except Exception:
        return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Instalador/desinstalador Chulapito PC Bridge")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--install", action="store_true")
    mode.add_argument("--uninstall", action="store_true")
    mode.add_argument("--register-autostart", action="store_true")
    parser.add_argument("--source-dir", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--install-dir", default=str(default_install_dir()))
    parser.add_argument("--data-dir", default="")
    parser.add_argument("--no-autostart", action="store_true")
    parser.add_argument("--no-shortcuts", action="store_true")
    parser.add_argument("--no-system-hooks", action="store_true")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--open-setup", action="store_true")
    parser.add_argument("--keep-data", action="store_true")
    parser.add_argument("--purge-data", action="store_true")
    args = parser.parse_args(argv)

    install_dir = Path(args.install_dir).resolve()
    data_dir = Path(args.data_dir).resolve() if args.data_dir else (install_dir / "data")

    if args.register_autostart:
        _default_register_autostart(install_dir, data_dir)
        print(json.dumps({"ok": True, "message": "Inicialização automática ativada."}))
        return 0

    if args.install:
        res = install_bridge(
            source_dir=Path(args.source_dir),
            install_dir=install_dir,
            data_dir=data_dir,
            register_autostart=not args.no_autostart,
            create_shortcuts=not args.no_shortcuts,
            start_service=args.start,
            open_setup=args.open_setup,
        )
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    if args.uninstall:
        if args.purge_data:
            keep = False
        elif args.keep_data:
            keep = True
        else:
            keep = _prompt_keep_data_gui()
        if args.no_system_hooks:
            res = uninstall_bridge(
                install_dir=install_dir,
                data_dir=data_dir,
                keep_data=keep,
                remove_autostart_fn=lambda: None,
                remove_uninstall_fn=lambda: None,
                remove_shortcuts_fn=lambda: None,
            )
        else:
            res = uninstall_bridge(install_dir=install_dir, data_dir=data_dir, keep_data=keep)
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
