"""Testes unitarios e de seguranca da Etapa A (stdlib pura, headless CI safe)."""

import json
import pathlib
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "bridge"))

import etapa_a_audio  # noqa: E402


class EtapaAAudioSecurityTests(unittest.TestCase):
    def test_eq_profiles_complete_safe_preamp_and_slug_validation(self):
        expected = {
            "padrao",
            "grave_forte",
            "pagode_ao_vivo",
            "voz_podcast",
            "jogo",
            "cinema",
            "foco",
            "neutro",
        }
        self.assertEqual(set(etapa_a_audio.EQ_PROFILES.keys()), expected)
        for slug, spec in etapa_a_audio.EQ_PROFILES.items():
            self.assertEqual(etapa_a_audio.validate_eq_slug(slug), slug)
            self.assertLessEqual(spec["preamp_db"], 0.0, f"Preamp deve ser <= 0 dB para {slug}")
            if slug != "neutro":
                self.assertLess(spec["preamp_db"], 0.0, f"Perfil {slug} com boost precisa preamp negativo")
        for bad in ("../peace.txt", "padrao.peace", "Device: all", "", None, 123, "grave_extremo"):
            self.assertIsNone(etapa_a_audio.validate_eq_slug(bad), f"Deveria rejeitar {bad!r}")

    def test_peace_manager_write_once_backup_scoped_device_and_restore(self):
        with tempfile.TemporaryDirectory(prefix="chulapito_eq_", ignore_cleanup_errors=True) as td:
            root = pathlib.Path(td)
            eq_dir = root / "eq_cfg"
            bkp_dir = root / "bkp"
            state_path = root / "audio_contexto.json"
            eq_dir.mkdir()
            orig_peace = b"Preamp: -1.5 dB\r\nFilter: ON PK Fc 100 Hz Gain 1.0 dB Q 1.0\r\n"
            (eq_dir / "peace.txt").write_bytes(orig_peace)
            (eq_dir / "peace.ini").write_text("[General]\nLast Configuration=Old\n", encoding="utf-8")

            mgr = etapa_a_audio.PeaceEqualizerManager(eq_dir, bkp_dir, state_path)
            raw_id = "{0.0.0.00000000}.{aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee}"

            st1, r1 = mgr.apply_profile("padrao", endpoint_raw_id=raw_id, endpoint_name="Fones de ouvido (soundcore P40i)", p40i_connected=True)
            self.assertEqual(st1, 200)
            self.assertTrue(r1["ok"])
            self.assertTrue(r1["backup_existe"])
            marker = bkp_dir / "original_backup.json"
            self.assertTrue(marker.exists())
            bkp_snapshot = (bkp_dir / "peace.txt").read_bytes()

            st2, r2 = mgr.apply_profile("grave_forte", endpoint_raw_id=raw_id, endpoint_name="Fones de ouvido (soundcore P40i)", p40i_connected=True, peace_gui_open=True)
            self.assertEqual(st2, 200)
            self.assertTrue(r2["peace_gui_open"])
            self.assertEqual((bkp_dir / "peace.txt").read_bytes(), bkp_snapshot, "Backup original nao pode ser sobrescrito")

            raw_bytes = (eq_dir / "peace.txt").read_bytes()
            self.assertIn(b"\r\n", raw_bytes, "peace.txt deve usar CRLF para o Equalizer APO")
            txt = raw_bytes.decode("ascii")
            self.assertNotIn("device: all", txt.lower())
            self.assertIn("Device: {aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee}", txt)
            self.assertIn("Preamp: -6.0 dB", txt)

            # Desconectado ainda salva perfil com aviso honesto e preserva o GUID persistido
            st3, r3 = mgr.apply_profile("cinema", endpoint_raw_id=None, endpoint_name=None, p40i_connected=False)
            self.assertEqual(st3, 200)
            self.assertIn("desconectado", r3["message"].lower())
            txt3 = (eq_dir / "peace.txt").read_text(encoding="ascii")
            self.assertIn("Device: {aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee}", txt3)
            self.assertNotIn("device: all", txt3.lower())

            # Instancia nova sem GUID salvo usa DEFAULT_P40I_SCOPE (nunca Device: all)
            eq_dir2 = root / "eq_cfg2"
            eq_dir2.mkdir()
            (eq_dir2 / "peace.txt").write_bytes(orig_peace)
            mgr2 = etapa_a_audio.PeaceEqualizerManager(eq_dir2, root / "bkp2", root / "audio_contexto2.json")
            st_fb, _ = mgr2.apply_profile("padrao", endpoint_raw_id=None, endpoint_name=None, p40i_connected=False)
            self.assertEqual(st_fb, 200)
            txt_fb = (eq_dir2 / "peace.txt").read_text(encoding="ascii")
            self.assertIn(f"Device: {etapa_a_audio.DEFAULT_P40I_SCOPE}", txt_fb)
            self.assertNotIn("device: all", txt_fb.lower())

            # Restaurar backup original e resetar perfil_ativo para padrao
            st4, r4 = mgr.restore_original_backup()
            self.assertEqual(st4, 200)
            self.assertTrue(r4["ok"])
            self.assertEqual(r4["perfil_ativo"], "padrao")
            self.assertEqual((eq_dir / "peace.txt").read_bytes(), orig_peace)
            self.assertEqual(mgr.get_public_state()["perfil_ativo"], "padrao")

    def test_contextual_audio_off_by_default_and_strict_validation(self):
        with tempfile.TemporaryDirectory(prefix="chulapito_ctx_", ignore_cleanup_errors=True) as td:
            root = pathlib.Path(td)
            mgr = etapa_a_audio.PeaceEqualizerManager(root / "eq", root / "bkp", root / "ctx.json")
            self.assertFalse(mgr.get_context_state()["ativo"])
            self.assertIsNone(mgr.get_profile_for_scene("modo_jogo"))

            for bad_ativo in ("true", 1, None):
                st, _ = mgr.configure_context(bad_ativo)
                self.assertEqual(st, 400)
            st, _ = mgr.configure_context(True, mapa={"modo_invalido": "jogo"})
            self.assertEqual(st, 400)
            st, _ = mgr.configure_context(True, mapa={"modo_jogo": "../evil"})
            self.assertEqual(st, 400)

            st, res = mgr.configure_context(True, mapa={"modo_jogo": "grave_forte"})
            self.assertEqual(st, 200)
            self.assertTrue(res["contexto"]["ativo"])
            self.assertEqual(mgr.get_profile_for_scene("modo_jogo"), "grave_forte")

    def test_registry_opaque_ids_xor_and_raw_guid_rejection(self):
        reg = etapa_a_audio.AudioSessionRegistry()
        outs = reg.sync_outputs([
            {"raw_id": "{0.0.0.00000000}.{11111111-1111-1111-1111-111111111111}", "name": "Fones de ouvido (soundcore P40i)", "is_default": True},
            {"raw_id": "{0.0.0.00000000}.{22222222-2222-2222-2222-222222222222}", "name": "Alto-falantes (Realtek(R) Audio)", "is_default": False},
        ])
        self.assertEqual(len(outs), 2)
        for o in outs:
            self.assertRegex(o["id"], r"^out_[0-9a-f]{12}$")
            self.assertNotIn("raw_id", o)
            self.assertNotIn("{0.0.0", json.dumps(o))

        # XOR id vs categoria
        st_xor, _, _ = reg.resolve_output_target(device_id=outs[0]["id"], categoria="fone")
        self.assertEqual(st_xor, 400)
        st_none, _, _ = reg.resolve_output_target(device_id=None, categoria=None)
        self.assertEqual(st_none, 400)
        st_raw, _, _ = reg.resolve_output_target(device_id="{0.0.0.00000000}.{11111111-1111-1111-1111-111111111111}")
        self.assertEqual(st_raw, 400)
        st_ok, rec, _ = reg.resolve_output_target(device_id=outs[0]["id"])
        self.assertEqual(st_ok, 200)
        self.assertEqual(rec["categoria"], "fone")

        # App sessions XOR app vs id
        apps = reg.sync_app_sessions([
            {"group": "spotify", "subtitle": "Spotify", "active": True, "volume": 70, "muted": False},
        ])
        self.assertRegex(apps[0]["id"], r"^app_[0-9a-f]{12}$")
        self.assertEqual(reg.resolve_app_target(app_group="spotify", app_id=apps[0]["id"])[0], 400)
        self.assertEqual(reg.resolve_app_target(app_group="invalido", app_id=None)[0], 400)
        self.assertEqual(reg.resolve_app_target(app_group="spotify", app_id=None)[0], 200)

    def test_validate_app_volume_fields(self):
        self.assertTrue(etapa_a_audio.validate_app_volume_fields(volume=0)[0])
        self.assertTrue(etapa_a_audio.validate_app_volume_fields(volume=100, mudo=False)[0])
        self.assertTrue(etapa_a_audio.validate_app_volume_fields(mudo=True)[0])
        for bad_kwargs in (
            {},
            {"volume": -1},
            {"volume": 101},
            {"volume": True},
            {"volume": 50.5},
            {"volume": "50"},
            {"mudo": "sim"},
            {"mudo": 1},
        ):
            self.assertFalse(etapa_a_audio.validate_app_volume_fields(**bad_kwargs)[0], f"Deveria rejeitar {bad_kwargs}")

    def test_strip_mac_and_pnp_scrubs_identifiers(self):
        dirty = (
            "Device AA:BB:CC:DD:EE:FF BTHENUM\\DEV_112233445566 "
            "SWD\\MMDEVAPI\\{0.0.0.00000000}.{12345678-1234-1234-1234-1234567890ab} "
            "Soundcore P40i"
        )
        clean = etapa_a_audio.strip_mac_and_pnp(dirty)
        self.assertIn("Soundcore P40i", clean)
        self.assertNotIn("AA:BB", clean)
        self.assertNotIn("BTHENUM", clean)
        self.assertNotIn("DEV_112233445566", clean)
        self.assertNotIn("MMDEVAPI", clean)
        self.assertNotIn("{0.0.0", clean)

    def test_batteries_report_honest_alerts_and_scrubbing(self):
        # Empty / unavailable -> honest Indisponivel, never invents %
        rep0 = etapa_a_audio.build_batteries_report({}, [], [])
        self.assertFalse(rep0["notebook"]["disponivel"])
        self.assertFalse(rep0["fone"]["disponivel"])
        self.assertFalse(rep0["controle"]["disponivel"])
        self.assertFalse(rep0["celular"]["disponivel"])
        self.assertEqual(rep0["avisos_baixos"], [])

        # Low & critical alerts + MAC scrubbing
        rep1 = etapa_a_audio.build_batteries_report(
            notebook_bat={"percent": 18, "ac_online": False, "status": "Na bateria"},
            bt_devices=[{"name": "Soundcore P40i AA:BB:CC:DD:EE:FF", "percent": 10}],
            xinput_controllers=[{"slot": 0, "type_label": "Pilha alcalina", "level_label": "Baixa"}],
        )
        self.assertEqual(rep1["notebook"]["nivel"], "baixa")
        self.assertEqual(rep1["fone"]["nivel"], "critica")
        self.assertNotIn("AA:BB:CC", json.dumps(rep1))
        self.assertEqual(rep1["controle"]["nivel"], "baixa")
        self.assertIsNone(rep1["controle"]["percent"])
        self.assertEqual(len(rep1["avisos_baixos"]), 3)


if __name__ == "__main__":
    unittest.main()
