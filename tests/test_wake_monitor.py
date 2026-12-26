"""Testes unitarios do monitor de despertar (wake_monitor.py) sem suspender o PC."""

import pathlib
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "bridge"))

import wake_monitor  # noqa: E402


class _FakeHistoryRecorder:
    def __init__(self):
        self.entries = []

    def __call__(self, command, ok, summary):
        self.entries.append((command, ok, summary))


class _FakeAlerts:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.items = []
        self.updates = []
        self._next_id = 1

    def emit(self, alert_type, message, force=False, extra=None):
        if not force and not self.enabled:
            return None
        item = {"id": self._next_id, "type": alert_type, "message": message}
        if extra:
            item.update(extra)
        self._next_id += 1
        self.items.append(item)
        return item

    def update_alert(self, alert_id, message, extra=None, mark_unread=True):
        self.updates.append((alert_id, message, extra, mark_unread))
        for item in self.items:
            if item["id"] == alert_id:
                item["message"] = message
                if extra:
                    item.update(extra)
                return dict(item)
        return None


class WakeMonitorTests(unittest.TestCase):
    def setUp(self):
        self._orig_record_history = wake_monitor.win_system.record_history
        self.history = _FakeHistoryRecorder()
        wake_monitor.win_system.record_history = self.history

    def tearDown(self):
        wake_monitor.win_system.record_history = self._orig_record_history

    def test_classify_wake_source_variants(self):
        cases = [
            (
                {"source_type": "1", "source_text": "", "message": "Ativar Origem: Power Button"},
                "botao_energia",
                "pelo botão de energia",
            ),
            (
                {"source_type": "2", "source_text": "Realtek PCIe GbE Family Controller"},
                "rede",
                "pela rede",
            ),
            (
                {"source_type": "2", "source_text": "MediaTek Wi-Fi 6 MT7921 Wireless LAN Card"},
                "rede",
                "pela rede",
            ),
            (
                {"source_type": "4", "source_text": "", "timer_owner": "BackupTask"},
                "despertador",
                "por despertador programado",
            ),
            (
                {"source_type": "2", "source_text": "HID Keyboard Device"},
                "teclado",
                "pelo teclado",
            ),
            (
                {"source_type": "2", "source_text": "HID-compliant mouse"},
                "mouse",
                "pelo mouse",
            ),
            (
                {"source_type": "2", "source_text": "ACPI Lid"},
                "tampa",
                "ao abrir a tampa",
            ),
            (
                {"source_type": "0", "source_text": ""},
                "desconhecido",
                "por motivo não informado pelo Windows",
            ),
        ]
        for kwargs, expected_key, expected_label in cases:
            key, label, _detail = wake_monitor.classify_wake_source(**kwargs)
            self.assertEqual(key, expected_key, f"Falhou para {kwargs!r}")
            self.assertEqual(label, expected_label, f"Falhou para {kwargs!r}")

    def test_unexpected_wake_emits_alert_with_app_names_only_and_updates_unlock(self):
        with tempfile.TemporaryDirectory(prefix="chulapito_wake_") as tmp:
            alerts = _FakeAlerts(enabled=True)
            wm = wake_monitor.WakeMonitor(
                alert_manager=alerts,
                get_open_app_names_fn=lambda: ["Discord", "Google Chrome", "Discord", "Spotify"],
                storage_path=pathlib.Path(tmp) / "despertares.json",
                enable_windows_hooks=False,
            )
            ev = wm.record_wake_event(
                {
                    "record_id": 100,
                    "time_created": "2026-12-26 03:12:04",
                    "wake_source_type": "1",
                    "message": "Ativar Origem: Power Button",
                },
                unlocked=False,
                now_mono=500.0,
            )
            self.assertFalse(ev["esperado"])
            self.assertTrue(ev["virou_aviso"])
            self.assertEqual(ev["apps_abertos"], ["Discord", "Google Chrome", "Spotify"])
            self.assertIn("03:12 pelo botão de energia", ev["message"])
            self.assertIn("tela continuou bloqueada", ev["message"])
            self.assertEqual(len(alerts.items), 1)
            self.assertEqual(alerts.items[0]["type"], "despertar_inesperado")

            # Desbloqueio logo em seguida atualiza o MESMO aviso sem duplicar
            updated = wm.update_unlock_for_wake(ev["id"], unlocked_hhmm="03:12:20", app_names=["Steam"])
            self.assertTrue(updated["desbloqueado"])
            self.assertIn("e foi desbloqueado. Se não foi você, confira.", updated["message"])
            self.assertEqual(len(alerts.items), 1)
            self.assertEqual(len(alerts.updates), 1)
            self.assertIn("Steam", alerts.items[0]["apps_abertos"])

            listed_avisos = wm.list_wakes(filtro="avisos")
            self.assertEqual(listed_avisos["avisos_count"], 1)
            self.assertEqual(len(listed_avisos["despertares"]), 1)

    def test_expected_wake_by_network_or_phone_command_does_not_alert(self):
        with tempfile.TemporaryDirectory(prefix="chulapito_wake_") as tmp:
            alerts = _FakeAlerts(enabled=True)
            wm = wake_monitor.WakeMonitor(
                alert_manager=alerts,
                get_open_app_names_fn=lambda: ["Steam"],
                storage_path=pathlib.Path(tmp) / "despertares.json",
                enable_windows_hooks=False,
            )
            # 1) Wake pela rede
            ev_net = wm.record_wake_event(
                {
                    "record_id": 101,
                    "time_created": "2026-12-26 02:00:00",
                    "wake_source_type": "2",
                    "wake_source_text": "Realtek PCIe GbE Family Controller",
                },
                unlocked=False,
                now_mono=100.0,
            )
            self.assertTrue(ev_net["esperado"])
            self.assertFalse(ev_net["virou_aviso"])

            # 2) Wake pelo botao mas dentro da janela de comando confirmado pelo celular
            wm.mark_phone_wake_intent(now_mono=200.0)
            ev_phone = wm.record_wake_event(
                {
                    "record_id": 102,
                    "time_created": "2026-12-26 02:10:00",
                    "wake_source_type": "1",
                    "message": "Ativar Origem: Power Button",
                },
                unlocked=True,
                now_mono=245.0,
            )
            self.assertTrue(ev_phone["esperado"])
            self.assertFalse(ev_phone["virou_aviso"])
            self.assertEqual(len(alerts.items), 0)
            self.assertEqual(wm.list_wakes(filtro="avisos")["despertares"], [])
            self.assertEqual(len(wm.list_wakes(filtro="todos")["despertares"]), 2)

    def test_disabled_alert_preference_keeps_log_without_alert(self):
        with tempfile.TemporaryDirectory(prefix="chulapito_wake_") as tmp:
            alerts = _FakeAlerts(enabled=False)
            wm = wake_monitor.WakeMonitor(
                alert_manager=alerts,
                get_open_app_names_fn=lambda: ["Spotify"],
                storage_path=pathlib.Path(tmp) / "despertares.json",
                enable_windows_hooks=False,
            )
            ev = wm.record_wake_event(
                {
                    "record_id": 103,
                    "time_created": "2026-12-26 04:00:00",
                    "wake_source_type": "1",
                },
                unlocked=True,
                now_mono=300.0,
            )
            self.assertFalse(ev["esperado"])
            self.assertFalse(ev["virou_aviso"])
            self.assertEqual(len(alerts.items), 0)
            self.assertEqual(len(wm.list_wakes(filtro="todos")["despertares"]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
