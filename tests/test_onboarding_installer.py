"""Testes dos 10 cenarios de entrada simplificada, instalador, onboarding, QR, updater e seguranca."""

from __future__ import annotations

import hashlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
import zipfile

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "bridge"))

import installer  # noqa: E402
import onboarding  # noqa: E402
import updater  # noqa: E402
import version  # noqa: E402


def _make_zip_bytes(entries: dict[str, bytes], symlinks: set[str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            if symlinks and name in symlinks:
                zi.external_attr = 0o120777 << 16
            else:
                zi.external_attr = 0o644 << 16
            zf.writestr(zi, data)
    return buf.getvalue()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _FakeHandler:
    def __init__(self, client_ip="127.0.0.1", headers=None):
        self.client_address = (client_ip, 55555)
        self.headers = headers or {"Host": "127.0.0.1:8765"}


class OnboardingInstallerTenScenarioTests(unittest.TestCase):
    def _start_sandbox_server(self, base_dir: pathlib.Path, data_dir: pathlib.Path, token: str | None = None, config: dict | None = None):
        """Sobe bridge/server.py real em subprocesso isolado em porta efemera."""
        data_dir.mkdir(parents=True, exist_ok=True)
        if config is not None:
            (data_dir / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
        if token is not None:
            (data_dir / "token.txt").write_text(token, encoding="utf-8")

        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        # Ajusta porta se config foi fornecida
        cfg_file = data_dir / "config.json"
        if cfg_file.exists():
            cur = json.loads(cfg_file.read_text(encoding="utf-8"))
            cur["port"] = port
            cur["host"] = "127.0.0.1"
            cfg_file.write_text(json.dumps(cur, indent=2), encoding="utf-8")

        env = os.environ.copy()
        env["CHULAPITO_DATA_DIR"] = str(data_dir)
        env["CHULAPITO_DISABLE_WAKE_HOOKS"] = "1"
        env["CHULAPITO_DISABLE_AMBIENT"] = "1"
        env["CHULAPITO_DISABLE_UPDATE_CHECK"] = "1"
        proc = subprocess.Popen(
            [sys.executable, str(base_dir / "bridge" / "server.py")],
            cwd=str(base_dir),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1.0) as r:
                    if r.status == 200:
                        return proc, port
            except Exception:
                time.sleep(0.15)
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
        raise AssertionError("Sandbox server failed to boot on ephemeral port")

    def _http(self, port: int, method: str, path: str, body: dict | None = None, headers: dict | None = None):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                try:
                    return resp.status, json.loads(raw), dict(resp.headers)
                except ValueError:
                    return resp.status, raw, dict(resp.headers)
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            try:
                return e.code, json.loads(raw), dict(e.headers)
            except ValueError:
                return e.code, raw, dict(e.headers)

    # 1. Instalacao limpa simulada do zero
    def test_01_clean_simulated_install_from_zero(self):
        with tempfile.TemporaryDirectory(prefix="chu_s1_", ignore_cleanup_errors=True) as td:
            root = pathlib.Path(td)
            install_dir = root / "app"
            data_dir = root / "data"
            events = []
            acl_calls = []

            def fake_acl(argv, **kwargs):
                acl_calls.append((argv, kwargs.get("shell")))
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")

            res = installer.install_bridge(
                source_dir=REPO_ROOT,
                install_dir=install_dir,
                data_dir=data_dir,
                register_autostart=True,
                create_shortcuts=True,
                start_service=False,
                register_autostart_fn=lambda d, dd: events.append(("autostart", str(d), str(dd))),
                register_uninstall_fn=lambda d, v: events.append(("uninstall", v)),
                create_shortcuts_fn=lambda d, dd: events.append(("shortcuts", str(d))),
                run_acl_fn=fake_acl,
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["config_criada"])
            self.assertTrue(res["token_criado"])
            self.assertTrue((install_dir / "bridge" / "server.py").exists())
            self.assertTrue((install_dir / "web" / "painel.html").exists())
            self.assertTrue((install_dir / "VERSION").exists())
            cfg = json.loads((data_dir / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["host"], "127.0.0.1")
            self.assertFalse(cfg["onboarding_concluido"])
            tok1 = (data_dir / "token.txt").read_text(encoding="utf-8").strip()
            self.assertGreaterEqual(len(tok1), 32)
            self.assertNotIn(tok1, json.dumps(res))
            if os.name == "nt":
                self.assertTrue(acl_calls)
                self.assertIs(acl_calls[0][1], False)
            self.assertTrue(any(e[0] == "autostart" for e in events))
            self.assertTrue(any(e[0] == "uninstall" for e in events))

            # Reinstalacao nunca sobrescreve token existente nem config existente
            res2 = installer.install_bridge(
                source_dir=REPO_ROOT,
                install_dir=install_dir,
                data_dir=data_dir,
                register_autostart=False,
                create_shortcuts=False,
                start_service=False,
                register_uninstall_fn=lambda d, v: None,
                run_acl_fn=fake_acl,
            )
            self.assertTrue(res2["ok"])
            self.assertFalse(res2["token_criado"])
            self.assertFalse(res2["config_criada"])
            self.assertEqual((data_dir / "token.txt").read_text(encoding="utf-8").strip(), tok1)

            # Sobe a ponte instalada e responde GET /health 200
            proc, port = self._start_sandbox_server(install_dir, data_dir)
            try:
                st, health, _ = self._http(port, "GET", "/health")
                self.assertEqual(st, 200)
                self.assertTrue(health["ok"])
                self.assertEqual(health["version"], version.read_version(REPO_ROOT))
            finally:
                proc.terminate()
                proc.wait(timeout=5)

    # 2. Primeira configuracao completa sem editar JSON + compatibilidade retroativa
    def test_02_first_run_setup_without_json_and_legacy_compat(self):
        with tempfile.TemporaryDirectory(prefix="chu_s2_", ignore_cleanup_errors=True) as td:
            root = pathlib.Path(td)
            cfg_path = root / "config.json"
            cfg_new, created = onboarding.ensure_config_exists(cfg_path, REPO_ROOT / "config.example.json")
            self.assertTrue(created)
            self.assertFalse(onboarding.is_onboarding_completed(cfg_new))

            # Deteccao sem PII
            fake_apps = {
                "chrome": {"encontrado": True, "path": r"C:\Users\SecretName\chrome.exe", "tipo": "navegador"},
                "steam": {"encontrado": True, "path": r"C:\Program Files (x86)\Steam\steam.exe", "tipo": "jogo"},
                "spotify": {"encontrado": False, "path": None, "tipo": "midia"},
                "prime_video": {"encontrado": False, "aumid": None, "tipo": "streaming"},
                "crunchyroll": {"encontrado": False, "aumid": None, "tipo": "streaming"},
            }
            det = onboarding.build_onboarding_detection(
                cfg_new,
                monitors_count=2,
                port=8765,
                apps_probe_fn=lambda: fake_apps,
                ts_probe_fn=lambda port=8765: {"instalado": True, "conectado": True, "serve_ativo": True, "estado": "pronto", "dns_name": "demo.tail0000.ts.net", "painel_url": "https://demo.tail0000.ts.net/painel"},
                autostart_probe_fn=lambda: {"ativo": True, "modo": "registro_usuario", "detalhe": "ok"},
            )
            det_json = json.dumps(det)
            self.assertNotIn("SecretName", det_json)
            self.assertNotIn("192.168.", det_json)
            self.assertNotIn("100.64.", det_json)
            username = os.environ.get("USERNAME", "")
            if len(username) >= 4:
                self.assertNotIn(username.lower(), det_json.lower())

            # Salva escolhas validas sem editar JSON manualmente
            st, res, updated = onboarding.apply_onboarding_config(
                cfg_path,
                cfg_new,
                {
                    "nome_notebook": "Notebook Teste",
                    "navegador": "chrome",
                    "apps_selecionados": ["chrome", "steam"],
                    "servicos_cinema": ["youtube"],
                    "canvas_url": "https://portal.exemplo.edu.br",
                    "concluir": True,
                },
                apps_probe_fn=lambda: fake_apps,
            )
            self.assertEqual(st, 200)
            self.assertTrue(res["onboarding_concluido"])
            self.assertTrue(onboarding.is_onboarding_completed(updated))

            # Rejeita campo extra / tentativa de injecao de caminho
            st_bad, _, _ = onboarding.apply_onboarding_config(
                cfg_path,
                updated,
                {"nome_notebook": "PC", "custom_path": r"C:\evil.exe"},
                apps_probe_fn=lambda: fake_apps,
            )
            self.assertEqual(st_bad, 400)

            # Compatibilidade retroativa: config antiga sem chave onboarding_concluido -> True
            legacy_cfg = {"host": "127.0.0.1", "port": 8765, "commands": {"status": {"action": "status"}}}
            self.assertTrue(onboarding.is_onboarding_completed(legacy_cfg))

    # 3. Painel completo sem APK + QR #parear= de uso unico
    def test_03_panel_without_apk_and_qr_pairing(self):
        with tempfile.TemporaryDirectory(prefix="chu_s3_", ignore_cleanup_errors=True) as td:
            root = pathlib.Path(td)
            tok = "tok_test_panel_without_apk_1234567890"
            cfg = json.loads((REPO_ROOT / "config.example.json").read_text(encoding="utf-8"))
            cfg["onboarding_concluido"] = True
            proc, port = self._start_sandbox_server(REPO_ROOT, root, token=tok, config=cfg)
            try:
                for pub in ("/painel", "/manifest.webmanifest", "/sw.js", "/icons/icon-192.png", "/icons/icon-512.png"):
                    st, body, _ = self._http(port, "GET", pub)
                    self.assertEqual(st, 200, f"Falha em {pub}")
                    if isinstance(body, str):
                        self.assertNotIn(tok, body)

                # Rejeita token/parear via query string
                for bad_qs in ("/painel?token=abc", "/painel?parear=abc", "/painel?setup=abc"):
                    st_q, _, _ = self._http(port, "GET", bad_qs)
                    self.assertEqual(st_q, 400, f"Deveria bloquear {bad_qs}")

                # Dono gera codigo de pareamento temporario
                st_c, pdata, _ = self._http(port, "POST", "/command", {"command": "pareamento_criar"}, {"X-Chulapito-Token": tok})
                self.assertEqual(st_c, 200)
                self.assertTrue(pdata["fragment"].startswith("#parear="))
                self.assertNotIn(tok, json.dumps(pdata))
                code = pdata["code"]

                # Celular troca codigo por token uma unica vez
                st_r1, r1, hdrs1 = self._http(port, "POST", "/setup/parear", {"code": code})
                self.assertEqual(st_r1, 200)
                self.assertEqual(r1["token"], tok)
                self.assertIn("no-store", hdrs1.get("Cache-Control", "").lower())

                # Segunda tentativa com mesmo codigo falha
                st_r2, _, _ = self._http(port, "POST", "/setup/parear", {"code": code})
                self.assertEqual(st_r2, 401)

                # Verifica gerador QR offline no painel.html (sem eval/new Function/CDN)
                html = (REPO_ROOT / "web" / "painel.html").read_text(encoding="utf-8")
                self.assertIn("const QrSvg", html)
                self.assertIn("#FFFFFF", html)
                self.assertNotIn("backdrop-filter:", html)
                self.assertNotIn("eval(", html)
                self.assertNotIn("new Function(", html)
            finally:
                proc.terminate()
                proc.wait(timeout=5)

    # 4. APK opcional mantendo token intacto
    def test_04_optional_apk_invariants_and_token_preservation(self):
        manifest = (REPO_ROOT / "android" / "app" / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:allowBackup="false"', manifest)
        self.assertIn('android:usesCleartextTraffic="false"', manifest)
        self.assertIn("android.permission.INTERNET", manifest)
        self.assertIn("android.permission.ACCESS_NETWORK_STATE", manifest)

        with tempfile.TemporaryDirectory(prefix="chu_s4_", ignore_cleanup_errors=True) as td:
            root = pathlib.Path(td)
            tok_file = root / "token.txt"
            tok_file.write_text("chave_apk_persistente_987654321", encoding="utf-8")
            tok_after, created = onboarding.load_or_create_token_safe(tok_file)
            self.assertFalse(created)
            self.assertEqual(tok_after, "chave_apk_persistente_987654321")

    # 5. Convidado sem instalar nada + isolamento total
    def test_05_guest_no_install_isolation_and_revoke(self):
        with tempfile.TemporaryDirectory(prefix="chu_s5_", ignore_cleanup_errors=True) as td:
            root = pathlib.Path(td)
            tok = "tok_owner_guest_test_1234567890"
            cfg = json.loads((REPO_ROOT / "config.example.json").read_text(encoding="utf-8"))
            cfg["onboarding_concluido"] = True
            proc, port = self._start_sandbox_server(REPO_ROOT, root, token=tok, config=cfg)
            try:
                st_h, _, _ = self._http(port, "GET", "/convidado")
                self.assertEqual(st_h, 200)
                st_q, _, _ = self._http(port, "GET", "/convidado?code=abc")
                self.assertEqual(st_q, 400)

                st_c, gdata, _ = self._http(port, "POST", "/command", {"command": "convidado_criar", "minutos": 15, "rotulo": "Sala"}, {"X-Chulapito-Token": tok})
                self.assertEqual(st_c, 200)
                gcode = gdata["codigo"]

                # Bloqueado em rotas do dono e comandos administrativos
                for owner_get in ("/onboarding/detectar", "/diagnostico", "/atualizacao"):
                    st_og, _, _ = self._http(port, "GET", owner_get, headers={"X-Chulapito-Guest": gcode})
                    self.assertEqual(st_og, 401)
                for denied_cmd in ("onboarding_salvar", "pareamento_criar", "rede_privada_configurar", "atualizar_ponte", "fechar_janela"):
                    st_dc, _, _ = self._http(port, "POST", "/convidado/command", {"command": denied_cmd}, {"X-Chulapito-Guest": gcode})
                    self.assertEqual(st_dc, 403, f"Convidado nao pode usar {denied_cmd}")

                # Revoga imediatamente
                st_rv, _, _ = self._http(port, "POST", "/command", {"command": "convidado_revogar", "id": gdata["id"]}, {"X-Chulapito-Token": tok})
                self.assertEqual(st_rv, 200)
                st_after, _, _ = self._http(port, "POST", "/convidado/command", {"command": "volume_mudo"}, {"X-Chulapito-Guest": gcode})
                self.assertEqual(st_after, 401)
            finally:
                proc.terminate()
                proc.wait(timeout=5)

    # 6. Atualizacao com SHA-256, anti-zip-slip, preservacao e rollback automatico
    def test_06_updater_sha256_zipslip_good_and_rollback(self):
        # Origens fixas
        self.assertTrue(updater.validate_update_url("https://api.github.com/repos/Avendanho/chulapito-pc-bridge/releases/latest")[0])
        self.assertFalse(updater.validate_update_url("http://github.com/Avendanho/chulapito-pc-bridge/releases/download/v2.1.0/a.zip", True)[0])
        self.assertFalse(updater.validate_update_url("https://evil.example.com/a.zip")[0])
        self.assertFalse(updater.validate_update_url("https://github.com:8443/Avendanho/chulapito-pc-bridge/releases/download/v2.1.0/a.zip", True)[0])

        with tempfile.TemporaryDirectory(prefix="chu_s6_", ignore_cleanup_errors=True) as td:
            root = pathlib.Path(td)
            (root / "bridge").mkdir()
            (root / "web").mkdir()
            (root / "VERSION").write_text("2.0.0\n", encoding="utf-8")
            (root / "bridge" / "server.py").write_text("VER='2.0.0'\n", encoding="utf-8")
            (root / "web" / "painel.html").write_text("<html>v2.0.0</html>", encoding="utf-8")
            (root / "web" / "sw.js").write_text("// v24", encoding="utf-8")
            (root / "token.txt").write_text("TOKEN_INTACTO_XYZ", encoding="utf-8")
            (root / "config.json").write_text('{"host":"127.0.0.1"}', encoding="utf-8")

            upd = updater.BridgeUpdater(root, current_version="2.0.0", data_dir=root, backups_dir=root / "backups")
            rel = {
                "disponivel": True,
                "versao_mais_nova": "2.1.0",
                "pacote_nome": "ChulapitoPCBridge-2.1.0-Windows-x64.zip",
                "pacote_url": "https://github.com/Avendanho/chulapito-pc-bridge/releases/download/v2.1.0/ChulapitoPCBridge-2.1.0-Windows-x64.zip",
                "sums_url": "https://github.com/Avendanho/chulapito-pc-bridge/releases/download/v2.1.0/SHA256SUMS.txt",
            }

            # (a) SHA-256 adulterado
            bad_zip = _make_zip_bytes({"VERSION": b"2.1.0\n", "bridge/server.py": b"ok=1\n", "web/painel.html": b"h", "web/sw.js": b"s"})
            st_bad, _ = upd.apply_update(rel, fetch_bytes_fn=lambda u: b"0" * 64 + b"  " + rel["pacote_nome"].encode() if u.endswith(".txt") else bad_zip)
            self.assertEqual(st_bad, 400)
            self.assertEqual((root / "VERSION").read_text(encoding="utf-8").strip(), "2.0.0")

            # (b) Zip-slip / arquivo protegido
            slip_zip = _make_zip_bytes({"../evil.txt": b"boom", "VERSION": b"2.1.0\n"})
            slip_sum = f"{_sha256(slip_zip)}  {rel['pacote_nome']}\n".encode()
            st_slip, _ = upd.apply_update(rel, fetch_bytes_fn=lambda u: slip_sum if u.endswith(".txt") else slip_zip)
            self.assertEqual(st_slip, 400)

            prot_zip = _make_zip_bytes({"token.txt": b"hacked", "VERSION": b"2.1.0\n"})
            prot_sum = f"{_sha256(prot_zip)}  {rel['pacote_nome']}\n".encode()
            st_prot, _ = upd.apply_update(rel, fetch_bytes_fn=lambda u: prot_sum if u.endswith(".txt") else prot_zip)
            self.assertEqual(st_prot, 400)
            self.assertEqual((root / "token.txt").read_text(encoding="utf-8"), "TOKEN_INTACTO_XYZ")

            # (c) Atualizacao ruim com rollback automatico
            good_zip = _make_zip_bytes({
                "VERSION": b"2.1.0\n",
                "bridge/server.py": b"VER='2.1.0'\n",
                "web/painel.html": b"<html>v2.1.0</html>",
                "web/sw.js": b"// v25",
            })
            good_sum = f"{_sha256(good_zip)}  {rel['pacote_nome']}\n".encode()
            st_rb, rb_res = upd.apply_update(
                rel,
                fetch_bytes_fn=lambda u: good_sum if u.endswith(".txt") else good_zip,
                verify_fn=lambda _: (False, "health falhou"),
            )
            self.assertEqual(st_rb, 500)
            self.assertTrue(rb_res["rolled_back"])
            self.assertEqual((root / "VERSION").read_text(encoding="utf-8").strip(), "2.0.0")
            self.assertEqual((root / "bridge" / "server.py").read_text(encoding="utf-8"), "VER='2.0.0'\n")
            self.assertEqual((root / "token.txt").read_text(encoding="utf-8"), "TOKEN_INTACTO_XYZ")

            # (d) Atualizacao valida bem-sucedida preservando token e config
            st_ok, ok_res = upd.apply_update(
                rel,
                fetch_bytes_fn=lambda u: good_sum if u.endswith(".txt") else good_zip,
                verify_fn=lambda _: (True, "ok"),
            )
            self.assertEqual(st_ok, 200)
            self.assertTrue(ok_res["atualizado"])
            self.assertEqual((root / "VERSION").read_text(encoding="utf-8").strip(), "2.1.0")
            self.assertEqual((root / "token.txt").read_text(encoding="utf-8"), "TOKEN_INTACTO_XYZ")
            self.assertEqual((root / "config.json").read_text(encoding="utf-8"), '{"host":"127.0.0.1"}')

    # 7. Desinstalar limpo (manter dados vs apagar tudo + verificacao de PID)
    def test_07_clean_uninstall_keep_and_purge(self):
        with tempfile.TemporaryDirectory(prefix="chu_s7_", ignore_cleanup_errors=True) as td:
            root = pathlib.Path(td)
            install_dir = root / "inst"
            data_dir = install_dir / "data"
            downloads_dir = root / "Downloads_Chulapito"
            downloads_dir.mkdir()
            (downloads_dir / "arquivo_pessoal.txt").write_text("preservar", encoding="utf-8")

            installer.install_bridge(
                source_dir=REPO_ROOT,
                install_dir=install_dir,
                data_dir=data_dir,
                register_autostart=False,
                create_shortcuts=False,
                register_uninstall_fn=lambda d, v: None,
                run_acl_fn=lambda *a, **kw: types.SimpleNamespace(returncode=0),
            )
            (data_dir / "bridge.pid").write_text(json.dumps({"pid": 99999, "launcher_pid": 99998}), encoding="utf-8")
            killed = []
            # PID falso nao pertence ao install_dir -> NAO deve ser encerrado
            res_keep = installer.uninstall_bridge(
                install_dir,
                data_dir=data_dir,
                keep_data=True,
                stop_fn=lambda d, dd: installer.stop_bridge_by_pid(d, dd, verify_pid_fn=lambda pid, idir: False, terminate_fn=killed.append),
                remove_autostart_fn=lambda: None,
                remove_uninstall_fn=lambda: None,
                remove_shortcuts_fn=lambda: None,
            )
            self.assertTrue(res_keep["ok"])
            self.assertEqual(killed, [])
            self.assertFalse((install_dir / "bridge").exists())
            self.assertTrue((data_dir / "token.txt").exists())
            self.assertTrue((data_dir / "config.json").exists())

            # Modo apagar tudo -> sem orfaos em install_dir, Downloads intacto
            res_purge = installer.uninstall_bridge(
                install_dir,
                data_dir=data_dir,
                keep_data=False,
                stop_fn=lambda d, dd: [],
                remove_autostart_fn=lambda: None,
                remove_uninstall_fn=lambda: None,
                remove_shortcuts_fn=lambda: None,
            )
            self.assertTrue(res_purge["ok"])
            self.assertFalse(install_dir.exists())
            self.assertTrue((downloads_dir / "arquivo_pessoal.txt").exists())

    # 8. Erro de rede privada amigavel + argv fixo sem funnel/firewall
    def test_08_private_network_friendly_errors_and_no_funnel(self):
        # Ausente
        ts_miss = onboarding.probe_tailscale_status(find_exe_fn=lambda: None)
        self.assertEqual(ts_miss["estado"], "nao_instalado")
        self.assertEqual(ts_miss["link_oficial"], "https://tailscale.com/download")

        # Serve com argv fixo (sem funnel, sem firewall)
        recorded = []

        def fake_run(argv, **kwargs):
            recorded.append((list(argv), kwargs.get("shell")))
            if argv[1:3] == ["status", "--json"]:
                return types.SimpleNamespace(returncode=0, stdout=json.dumps({"BackendState": "Running", "Self": {"DNSName": "demo.tail0000.ts.net."}}), stderr="")
            if argv[1:4] == ["serve", "status", "--json"]:
                return types.SimpleNamespace(returncode=0, stdout=json.dumps({}), stderr="")
            if argv[1:3] == ["serve", "--bg"]:
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        st, res = onboarding.configure_private_network(port=8765, run_fn=fake_run, find_exe_fn=lambda: r"C:\Program Files\Tailscale\tailscale.exe")
        self.assertEqual(st, 200)
        self.assertTrue(res["ok"])
        serve_calls = [c for c in recorded if c[0][1:3] == ["serve", "--bg"]]
        self.assertEqual(len(serve_calls), 1)
        self.assertEqual(serve_calls[0][0], [r"C:\Program Files\Tailscale\tailscale.exe", "serve", "--bg", "--https=443", "http://127.0.0.1:8765"])
        self.assertIs(serve_calls[0][1], False)
        for argv, _ in recorded:
            joined = " ".join(argv).lower()
            self.assertNotIn("funnel", joined)
            self.assertNotIn("netsh", joined)
            self.assertNotIn("firewall", joined)

    # 9. Token errado/ausente + bootstrap bloqueando headers Tailscale/proxy + rate limit
    def test_09_auth_rejection_and_bootstrap_hardening(self):
        self.assertTrue(onboarding.is_strict_direct_localhost(_FakeHandler("127.0.0.1", {"Host": "127.0.0.1:8765"}), 8765))
        # Headers de proxy / Tailscale Serve devem ser bloqueados
        self.assertFalse(onboarding.is_strict_direct_localhost(_FakeHandler("127.0.0.1", {"Host": "127.0.0.1:8765", "X-Forwarded-For": "100.64.0.2"}), 8765))
        self.assertFalse(onboarding.is_strict_direct_localhost(_FakeHandler("127.0.0.1", {"Host": "127.0.0.1:8765", "Tailscale-User-Login": "user@example.com"}), 8765))
        self.assertFalse(onboarding.is_strict_direct_localhost(_FakeHandler("127.0.0.1", {"Host": "demo.tail0000.ts.net"}), 8765))
        self.assertFalse(onboarding.is_strict_direct_localhost(_FakeHandler("192.168.1.50", {"Host": "127.0.0.1:8765"}), 8765))

        pm = onboarding.PairingManager()
        boot = pm.create_localhost_bootstrap(8765, ttl_sec=300)
        st1, ok1, _ = pm.consume_localhost_bootstrap(boot["code"], "127.0.0.1")
        self.assertEqual((st1, ok1), (200, True))
        # Uso unico
        st2, ok2, _ = pm.consume_localhost_bootstrap(boot["code"], "127.0.0.1")
        self.assertEqual((st2, ok2), (401, False))

        # Rate limit apos 5 falhas
        for _ in range(4):
            pm.consume_localhost_bootstrap("bad_code_xxxxxxxxxxxxxxxx", "127.0.0.1")
        st_rl, _, _ = pm.consume_localhost_bootstrap("bad_code_xxxxxxxxxxxxxxxx", "127.0.0.1")
        self.assertEqual(st_rl, 429)

        with tempfile.TemporaryDirectory(prefix="chu_s9_", ignore_cleanup_errors=True) as td:
            root = pathlib.Path(td)
            tok = "tok_real_s9_1234567890"
            cfg = json.loads((REPO_ROOT / "config.example.json").read_text(encoding="utf-8"))
            cfg["onboarding_concluido"] = True
            proc, port = self._start_sandbox_server(REPO_ROOT, root, token=tok, config=cfg)
            try:
                for path in ("/onboarding/detectar", "/diagnostico", "/atualizacao"):
                    self.assertEqual(self._http(port, "GET", path)[0], 401)
                    self.assertEqual(self._http(port, "GET", path, headers={"X-Chulapito-Token": "errado"})[0], 401)
                # Bootstrap via header Tailscale deve retornar 403
                st_b, _, _ = self._http(port, "POST", "/setup/bootstrap", {"code": "x" * 24}, {"Tailscale-User-Login": "foo@bar"})
                self.assertEqual(st_b, 403)
            finally:
                proc.terminate()
                proc.wait(timeout=5)

    # 10. Notebook dormindo UX + SW v24 sem cache de rotas sensiveis
    def test_10_sleeping_notebook_and_sw_v24_nocache(self):
        sw = (REPO_ROOT / "web" / "sw.js").read_text(encoding="utf-8")
        self.assertIn("chulapito-shell-v25", sw)
        self.assertIn('"/espelho"', sw)
        self.assertIn("PANEL_NETWORK_TIMEOUT_MS", sw)
        self.assertIn("AbortController", sw)
        self.assertIn("Acorde ele no botão de energia ou confira o Tailscale no celular", sw)
        for pfx in ('"/onboarding"', '"/setup"', '"/diagnostico"', '"/atualizacao"', '"/command"', '"/estado"', '"/health"', '"/convidado"'):
            self.assertIn(pfx, sw)


if __name__ == "__main__":
    unittest.main()
