"""Testes multiplataforma de seguranca da Etapa 3 (stdlib pura: roda em Windows e Linux)."""

import datetime
import json
import pathlib
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
BRIDGE_DIR = REPO_ROOT / "bridge"
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

import download_manager  # noqa: E402
import etapa3_features  # noqa: E402


class Etapa3TelaVivaTests(unittest.TestCase):
    def test_ics_parser_unfold_strip_truncate_and_masking(self):
        future_day = (datetime.datetime.now() + datetime.timedelta(days=2)).strftime("%Y%m%dT140000")
        raw_ics = (
            "BEGIN:VCALENDAR\r\n"
            "BEGIN:VEVENT\r\n"
            f"DTSTART:{future_day}\r\n"
            "SUMMARY:Trabalho de Algoritmos\r\n"
            "  parte 2 \\, <script>alert(1)</script> " + ("A" * 160) + "\r\n"
            "DESCRIPTION:nao deve ser exposto\r\n"
            "END:VEVENT\r\n"
            "END:VCALENDAR\r\n"
        )
        events = etapa3_features.parse_ics_events(raw_ics)
        self.assertEqual(len(events), 1)
        self.assertLessEqual(len(events[0]["titulo"]), 120)
        self.assertNotIn("\r", events[0]["titulo"])
        self.assertNotIn("nao deve ser exposto", json.dumps(events))

    def test_ics_ssrf_and_secret_masking(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = etapa3_features.TelaVivaStore(pathlib.Path(tmp) / "tv.json", fetcher=lambda u: (None, "falha de rede"))
            for bad_url in (
                "http://example.com/feed.ics",
                "https://user:pass@example.com/feed.ics",
                "https://example.com:8443/feed.ics",
                "https://127.0.0.1/feed.ics",
                "https://100.64.0.1/feed.ics",
                "https://[::1]/feed.ics",
            ):
                ok, _ = store.update_config(canvas_ics_url=bad_url)
                self.assertFalse(ok, f"ICS URL deveria ser bloqueada: {bad_url}")

            # Mascara URL secreta na resposta publica
            secret_token = "user_SUPERSECRET_TOKEN_999"
            secret_url = f"https://example.com/feeds/calendars/{secret_token}.ics"
            with mock.patch.object(download_manager, "resolve_and_validate_public_ips", return_value=(["93.184.216.34"], None)):
                ok, _ = store.update_config(canvas_ics_url=secret_url)
            self.assertTrue(ok)
            pub = store.get_public_payload()
            self.assertTrue(pub["has_canvas_ics"])
            self.assertEqual(pub["canvas_host"], "example.com")
            self.assertNotIn(secret_token, json.dumps(pub))
            self.assertNotIn(secret_url, json.dumps(pub))

    def test_manual_items_bounds_and_crud(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = etapa3_features.TelaVivaStore(pathlib.Path(tmp) / "tv.json")
            st_bad, _ = store.save_item("invalido", "abc")
            self.assertEqual(st_bad, 400)
            st_empty, _ = store.save_item("tarefa", "   ")
            self.assertEqual(st_empty, 400)

            ids = []
            for i in range(20):
                st, r = store.save_item("tarefa", f"Item {i}", prazo="30/12")
                self.assertEqual(st, 200)
                ids.append(r["item"]["id"])
            st_over, _ = store.save_item("tarefa", "Item 21")
            self.assertEqual(st_over, 400)

            st_bad_id, _ = store.delete_item("tarefa", "../evil")
            self.assertEqual(st_bad_id, 400)
            st_del, _ = store.delete_item("tarefa", ids[0])
            self.assertEqual(st_del, 200)


class Etapa3GameProfileTests(unittest.TestCase):
    def setUp(self):
        self.closable = [
            {"label": "Google Chrome", "process": "chrome.exe"},
            {"label": "Visual Studio Code", "process": "Code.exe"},
        ]
        self.protected = frozenset({
            "explorer.exe", "python.exe", "tailscale.exe", "agy.exe",
            "sunshine.exe", "sunshinesvc.exe", "discord.exe", "steam.exe", "spotify.exe",
        })

    def test_profile_validation_and_brightness_floor(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = etapa3_features.GameProfileStore(
                pathlib.Path(tmp) / "perfis.json",
                closable_apps_provider=lambda: self.closable,
                protected_processes_provider=lambda: self.protected,
                validate_installed_fn=lambda gid: {"id": gid, "nome": "Demo"} if gid == "steam_12345" else None,
            )
            # ID invalido / executavel / nao instalado
            for bad_id in ("../x", "C:\\game.exe", "steam_99999"):
                st, _ = store.save_profile(bad_id)
                self.assertIn(st, (400, 404))
            # Volume invalido
            for bad_v in (-1, 101, True, "50"):
                st, _ = store.save_profile("steam_12345", volume=bad_v)
                self.assertEqual(st, 400)
            # Brilho < 5 proibido (nunca desligar tela interna!)
            for bad_b in (0, 4, 101, True, "50"):
                st, _ = store.save_profile("steam_12345", brilho=bad_b)
                self.assertEqual(st, 400)
            # Processos protegidos proibidos
            for p in ("sunshine.exe", "python.exe", "tailscale.exe", "discord.exe", "steam.exe", "spotify.exe", "explorer.exe"):
                st, _ = store.save_profile("steam_12345", fechar_apps=[p])
                self.assertEqual(st, 400, f"Processo protegido deveria ser rejeitado: {p}")

            st, r = store.save_profile("steam_12345", volume=45, brilho=5, discord=False, cena="normal", fechar_apps=["chrome.exe"])
            self.assertEqual(st, 200)
            self.assertEqual(r["perfil"]["brilho"], 5)
            st_del, _ = store.delete_profile("steam_12345")
            self.assertEqual(st_del, 200)


class Etapa3FocusSessionTests(unittest.TestCase):
    def test_focus_bounds_confirmation_pause_resume_and_restore(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            vol_state = {"val": 62}
            br_state = {"val": 80}
            scene_state = {"val": "normal"}
            alerts = mock.Mock()

            fm = etapa3_features.FocusSessionManager(
                pathlib.Path(tmp) / "foco.json",
                closable_apps_provider=lambda: [{"label": "Google Chrome", "process": "chrome.exe"}],
                protected_processes_provider=lambda: {"sunshine.exe", "python.exe"},
                get_audio_fn=lambda: {"percent": vol_state["val"]},
                set_volume_fn=lambda v: vol_state.__setitem__("val", v),
                get_brightness_fn=lambda: {"supported": True, "percent": br_state["val"]},
                set_brightness_fn=lambda b: br_state.__setitem__("val", b),
                on_start_env_fn=lambda cl, ac: (scene_state.__setitem__("val", "modo_estudo") or {"prev_scene": "normal"}),
                on_restore_scene_fn=lambda sc: scene_state.__setitem__("val", sc),
                alert_manager=alerts,
            )

            for bad_min in (0, 4, 181, True, "25"):
                st, _ = fm.start(minutos=bad_min)
                self.assertEqual(st, 400)
            for bad_vol in (-1, 61, True, "20"):
                st, _ = fm.start(minutos=25, volume_spotify=bad_vol)
                self.assertEqual(st, 400)
            st_prot, _ = fm.start(minutos=25, fechar_distracoes=["sunshine.exe"])
            self.assertEqual(st_prot, 400)

            # Confirmacao 409 sem fechar apps
            st_409, r409 = fm.start(
                minutos=25,
                fechar_distracoes=["chrome.exe"],
                confirmado=False,
                find_work_apps_fn=lambda _l: ["Google Chrome"],
            )
            self.assertEqual(st_409, 409)
            self.assertTrue(r409.get("needs_confirmation"))

            # Ciclo real: iniciar -> pausar -> retomar -> encerrar (restaura volume/brilho/cena)
            st_on, _ = fm.start(minutos=5, volume_spotify=20, fechar_distracoes=[], abrir_canvas=False)
            self.assertEqual(st_on, 200)
            self.assertEqual(vol_state["val"], 20)
            time.sleep(0.15)
            st_p, rp = fm.pause()
            self.assertEqual(st_p, 200)
            self.assertEqual(rp["pausas"], 1)
            st_r, _ = fm.resume()
            self.assertEqual(st_r, 200)
            st_s, rs = fm.stop(completed=True)
            self.assertEqual(st_s, 200)
            self.assertEqual(rs["resumo"]["pausas"], 1)
            self.assertEqual(vol_state["val"], 62)
            self.assertEqual(br_state["val"], 80)
            self.assertEqual(scene_state["val"], "normal")
            alerts.emit.assert_called_once()


class Etapa3RepoHygieneTests(unittest.TestCase):
    def test_gitignore_excludes_etapa2_and_etapa3_runtime_files(self):
        gi = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        for fname in (
            "downloads_state.json",
            "capturas_index.json",
            "tela_viva_config.json",
            "jogos_perfis.json",
            "foco_state.json",
        ):
            self.assertIn(fname, gi, f".gitignore deveria ignorar {fname}")


if __name__ == "__main__":
    unittest.main()
