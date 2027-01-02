"""Watchdog silencioso de instancia unica para o Chulapito PC Bridge (zero janela preta).

Usa mutex nomeado Win32, grava bridge.pid verificado e reinicia server.py em queda inesperada.
"""

from __future__ import annotations

import argparse
import ctypes
import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MUTEX_NAME = r"Local\ChulapitoPCBridge_Singleton"
ERROR_ALREADY_EXISTS = 183


def _acquire_singleton_mutex():
    if os.name != "nt":
        return object()
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return None
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


def _write_pid_file(pid_path: Path, child_pid: int, install_dir: Path) -> None:
    try:
        pid_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "pid": int(child_pid),
            "launcher_pid": int(os.getpid()),
            "install_dir": str(install_dir),
            "started_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        tmp = pid_path.with_suffix(".pid.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(str(tmp), str(pid_path))
    except OSError:
        pass


def _redirect_headless_stdio(log_dir: Path) -> None:
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "launcher.log"
        # Limita crescimento do log
        if log_file.exists() and log_file.stat().st_size > 1024 * 1024:
            old = log_dir / "launcher.old.log"
            try:
                if old.exists():
                    old.unlink()
                log_file.replace(old)
            except OSError:
                pass
        fh = log_file.open("a", encoding="utf-8", errors="replace")
        if sys.stdout is None:
            sys.stdout = fh
        if sys.stderr is None:
            sys.stderr = fh
    except OSError:
        devnull = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = devnull
        if sys.stderr is None:
            sys.stderr = devnull


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chulapito PC Bridge launcher")
    parser.add_argument("--install-dir", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--data-dir", default=os.environ.get("CHULAPITO_DATA_DIR", ""))
    parser.add_argument("--open-setup", action="store_true")
    parser.add_argument("--autostart", action="store_true")
    args = parser.parse_args(argv)

    install_dir = Path(args.install_dir).resolve()
    data_dir = Path(args.data_dir).resolve() if args.data_dir else (install_dir / "data")
    _redirect_headless_stdio(data_dir / "logs")

    handle = _acquire_singleton_mutex()
    if handle is None:
        return 0

    server_py = install_dir / "bridge" / "server.py"
    if not server_py.exists():
        return 1

    pid_path = data_dir / "bridge.pid"
    crash_times: list[float] = []
    first_run = True

    try:
        while True:
            cmd = [sys.executable, str(server_py)]
            if first_run and args.open_setup:
                cmd.append("--open-setup")
            first_run = False

            env = os.environ.copy()
            env["CHULAPITO_DATA_DIR"] = str(data_dir)
            proc = subprocess.Popen(
                cmd,
                cwd=str(install_dir),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
                creationflags=CREATE_NO_WINDOW,
            )
            _write_pid_file(pid_path, proc.pid, install_dir)
            rc = proc.wait()
            if rc == 0:
                return 0
            now = time.monotonic()
            crash_times = [t for t in crash_times if now - t < 300.0]
            crash_times.append(now)
            if len(crash_times) >= 5:
                return rc
            time.sleep(min(2 * len(crash_times), 15))
    finally:
        try:
            if pid_path.exists():
                pid_path.unlink()
        except OSError:
            pass
        if os.name == "nt" and handle:
            try:
                ctypes.windll.kernel32.CloseHandle(handle)
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
