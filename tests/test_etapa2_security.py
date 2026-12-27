"""Testes de seguranca da Etapa 2: avisos/silencio, clipboard, downloads anti-SSRF e capturas de tela."""

import datetime
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
BRIDGE_DIR = REPO_ROOT / "bridge"
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

import bridge_features  # noqa: E402
import download_manager  # noqa: E402
import screen_capture  # noqa: E402


class Etapa2AlertsAndQuietHoursTests(unittest.TestCase):
    def test_quiet_hours_normal_and_midnight_wrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpath = pathlib.Path(tmp)
            with mock.patch.object(bridge_features, "AVISOS_CONFIG_PATH", tpath / "cfg.json"), \
                 mock.patch.object(bridge_features, "AVISOS_STATE_PATH", tpath / "st.json"), \
                 mock.patch.object(bridge_features.win_system, "HISTORY_PATH", tpath / "hist.json"):
                mgr = bridge_features.AlertManager()
                # Janela normal 09:00..17:00
                ok, _, _ = mgr.set_config(None, silencio_ativo=True, silencio_inicio="09:00", silencio_fim="17:00")
                self.assertTrue(ok)
                self.assertTrue(mgr.is_quiet_hours_now(datetime.datetime(2026, 1, 1, 10, 0)))
                self.assertFalse(mgr.is_quiet_hours_now(datetime.datetime(2026, 1, 1, 18, 0)))

                # Janela virando meia-noite 23:00..07:00
                ok, _, _ = mgr.set_config(None, silencio_ativo=True, silencio_inicio="23:00", silencio_fim="07:00")
                self.assertTrue(ok)
                self.assertTrue(mgr.is_quiet_hours_now(datetime.datetime(2026, 1, 1, 23, 30)))
                self.assertTrue(mgr.is_quiet_hours_now(datetime.datetime(2026, 1, 2, 6, 59)))
                self.assertFalse(mgr.is_quiet_hours_now(datetime.datetime(2026, 1, 2, 12, 0)))

                # Desligado nunca silencia
                ok, _, _ = mgr.set_config(None, silencio_ativo=False)
                self.assertTrue(ok)
                self.assertFalse(mgr.is_quiet_hours_now(datetime.datetime(2026, 1, 1, 23, 30)))

    def test_alert_config_validation_and_stateless_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpath = pathlib.Path(tmp)
            with mock.patch.object(bridge_features, "AVISOS_CONFIG_PATH", tpath / "cfg.json"), \
                 mock.patch.object(bridge_features, "AVISOS_STATE_PATH", tpath / "st.json"), \
                 mock.patch.object(bridge_features.win_system, "HISTORY_PATH", tpath / "hist.json"):
                mgr = bridge_features.AlertManager()
                ok, _, _ = mgr.set_config(None, silencio_ativo=True, silencio_inicio="25:00", silencio_fim="07:00")
                self.assertFalse(ok)
                ok, _, _ = mgr.set_config(None, silencio_ativo=True, silencio_inicio="22:00", silencio_fim="22:00")
                self.assertFalse(ok)
                ok, _, cfg = mgr.set_config(
                    {"chamada_discord": False},
                    silencio_ativo=True,
                    silencio_inicio="23:00",
                    silencio_fim="07:00",
                )
                self.assertTrue(ok)
                self.assertFalse(cfg["chamada_discord"])
                self.assertEqual(mgr.get_quiet_hours()["inicio"], "23:00")

                # Tipo desligado nao gera aviso
                self.assertIsNone(mgr.emit("chamada_discord", "chamada ativa", now_dt=datetime.datetime(2026, 1, 2, 12, 0)))
                # Horario de silencio (23:30 dentro de 23:00..07:00) marca silenced=True e omite da leitura/contagem
                sil = mgr.emit("steam_download", "download pronto", now_dt=datetime.datetime(2026, 1, 1, 23, 30))
                self.assertIsNotNone(sil)
                self.assertTrue(sil.get("silenced"))
                self.assertEqual(mgr.read_new_alerts(since_id=0)["avisos"], [])
                self.assertEqual(mgr.get_unread_count(), 0)
                # Fora do silencio (12:00) gera aviso visivel e leitura ?desde=<id> e idempotente
                ok_item = mgr.emit("download_concluido", "arquivo pronto", now_dt=datetime.datetime(2026, 1, 2, 12, 0))
                self.assertIsNotNone(ok_item)
                self.assertFalse(bool(ok_item.get("silenced")))
                r1 = mgr.read_new_alerts(since_id=0)
                r2 = mgr.read_new_alerts(since_id=0)
                self.assertEqual(len(r1["avisos"]), 1)
                self.assertEqual(len(r2["avisos"]), 1)


class Etapa2DownloadSecurityTests(unittest.TestCase):
    def setUp(self):
        self.blocked = frozenset({".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".scr", ".dll"})

    def test_ssrf_and_url_validation(self):
        for bad_ip in ("127.0.0.1", "10.0.0.1", "172.16.0.1", "192.168.1.1", "100.64.0.1", "169.254.1.1", "::1", "fc00::1", "fe80::1"):
            self.assertFalse(download_manager._is_public_routable_ip(bad_ip), f"IP deveria ser bloqueado: {bad_ip}")
        self.assertTrue(download_manager._is_public_routable_ip("8.8.8.8"))

        for bad_url in (
            "http://example.com/file.pdf",
            "https://user:pass@example.com/file.pdf",
            "https://example.com:8443/file.pdf",
            "https://127.0.0.1/file.pdf",
            "https://100.64.0.10/file.pdf",
            "javascript:alert(1)",
            "",
        ):
            parsed, err = download_manager.validate_download_url(bad_url)
            self.assertIsNone(parsed, f"URL deveria ser rejeitada: {bad_url}")
            self.assertTrue(bool(err))

    def test_filename_sanitization_and_blocked_extensions(self):
        self.assertEqual(download_manager.sanitize_download_filename("../../evil.txt"), "evil.txt")
        self.assertNotIn("..", download_manager.sanitize_download_filename("..\\..\\secret.pdf"))
        reserved = download_manager.sanitize_download_filename("CON.txt")
        self.assertNotEqual(reserved.upper().split(".")[0], "CON")

        self.assertIsNotNone(download_manager.find_blocked_extension("setup.exe", self.blocked))
        self.assertIsNotNone(download_manager.find_blocked_extension("script.ps1", self.blocked))
        self.assertIsNotNone(download_manager.find_blocked_extension("relatorio.pdf.exe", self.blocked))
        self.assertIsNone(download_manager.find_blocked_extension("apostila.pdf", self.blocked))

    def test_blocked_download_requires_override_confirm(self):
        with tempfile.TemporaryDirectory() as tmp:
            dm = download_manager.DownloadManager(
                pathlib.Path(tmp) / "dl",
                self.blocked,
                state_path=pathlib.Path(tmp) / "state.json",
            )
            st, res = dm.start_download("https://example.com/doc.pdf.exe")
            self.assertEqual(st, 400)
            self.assertTrue(res.get("requires_override_confirm"))

            st_ssrf, res_ssrf = dm.start_download("https://127.0.0.1/x.pdf")
            self.assertEqual(st_ssrf, 400)
            self.assertFalse(res_ssrf.get("requires_override_confirm", False))


class Etapa2ScreenCaptureSecurityTests(unittest.TestCase):
    def test_opaque_id_and_recording_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            cm = screen_capture.ScreenCaptureManager(
                pathlib.Path(tmp) / "capturas",
                bridge_base_dir=pathlib.Path(tmp),
                state_path=pathlib.Path(tmp) / "index.json",
            )
            for bad_id in ("../secret", "cap_xyz", "cap_0000", ""):
                fpath, ctype, _ = cm.resolve_capture_file(bad_id)
                self.assertIsNone(fpath)
                self.assertIsNone(ctype)

            mons = [{"device": "\\\\.\\DISPLAY1", "primary": True, "rect": {"left": 0, "top": 0, "width": 1920, "height": 1080}}]
            st, _ = cm.start_recording(mons, target="principal", duracao=2, confirmado=True)
            self.assertEqual(st, 400)
            st2, _ = cm.start_recording(mons, target="principal", duracao=120, confirmado=True)
            self.assertEqual(st2, 400)

    def test_sensitive_window_gate_never_leaks_raw_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            cm = screen_capture.ScreenCaptureManager(
                pathlib.Path(tmp) / "capturas",
                bridge_base_dir=pathlib.Path(tmp),
                state_path=pathlib.Path(tmp) / "index.json",
            )
            mons = [{"device": "\\\\.\\DISPLAY1", "primary": True, "rect": {"left": 0, "top": 0, "width": 1920, "height": 1080}}]
            fake_sensitive = {"sensitive": True, "category": "banco", "app_label": "Chrome"}
            with mock.patch.object(cm, "detect_sensitive_window", return_value=fake_sensitive):
                st, res = cm.capture_screenshot(mons, target="principal", confirmado=False)
            self.assertEqual(st, 409)
            self.assertTrue(res.get("needs_confirmation"))
            dumped = json.dumps(res)
            self.assertNotIn("saldo", dumped.lower())
            self.assertNotIn("senha", dumped.lower())


if __name__ == "__main__":
    unittest.main()
