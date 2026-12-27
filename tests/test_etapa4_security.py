"""Testes de seguranca e contrato da Etapa 4: saude, presenca fail-safe, modo convidado e catalogo /intencoes."""

import json
import pathlib
import sys
import tempfile
import time
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "bridge"))

import etapa4_features  # noqa: E402


class Etapa4SecurityTests(unittest.TestCase):
    def test_health_report_honest_unavailable_wear_and_thresholds(self):
        rep = etapa4_features.build_health_report(
            battery={
                "percent": 94,
                "ac_online": True,
                "status": "Na tomada",
                "capacidade_atual_wh": 50.3,
                "desgaste_disponivel": False,
                "motivo_desgaste": "Sem admin",
            },
            disk={"disponivel": True, "drive": "C:", "total_gb": 475.5, "livre_gb": 170.2, "livre_percent": 35.8, "usado_percent": 64.2},
            gpu={"available": True, "temp_c": 52, "percent": 14},
            cpu_percent=18,
            cpu_temp_c=None,
            ram={"percent": 46, "used_gb": 7.4, "total_gb": 16.0},
            peaks={"gpu_pico_c": 71, "jogo_pico_gpu_c": 71, "jogo_pico_em": "20:15"},
            online_desde="19:30",
            uptime_segundos=7920,
            reinicios_7d=1,
            quedas_7d=0,
            ultimo_backup={"existe": True, "dias_atras": 0, "data_hora": "27/12/2026 20:40"},
        )
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["status_geral"], "tudo_certo")
        self.assertFalse(rep["bateria"]["desgaste_disponivel"])
        self.assertIsNone(rep["bateria"]["saude_percent"])
        self.assertIsNone(rep["temperatura"]["cpu_temp_c"])

        rep_low = etapa4_features.build_health_report(
            battery={"percent": 12, "ac_online": False, "status": "Bateria", "desgaste_disponivel": False},
            disk={"disponivel": True, "drive": "C:", "total_gb": 500.0, "livre_gb": 8.0, "livre_percent": 1.6, "usado_percent": 98.4},
            gpu={"available": True, "temp_c": 90, "percent": 99},
            ram={"percent": 94, "used_gb": 15.0, "total_gb": 16.0},
            quedas_7d=6,
            ultimo_backup={"existe": False},
        )
        self.assertEqual(rep_low["status_geral"], "alerta")
        self.assertGreaterEqual(len(rep_low["dicas"]), 4)

    def test_presence_failsafe_against_doze_derp_and_never_unlocks(self):
        pt = etapa4_features.PresenceTracker(peer_hint="MeuCelular", tolerance_minutes=5)
        st0 = pt.get_public_state()
        self.assertFalse(st0["enabled"])
        self.assertEqual(st0["status"], "desligada")

        # Rejeita tolerancias invalidas
        ok, _, _ = pt.configure(True, tolerance_minutes=1)
        self.assertFalse(ok)
        ok, _, _ = pt.configure(True, tolerance_minutes=60)
        self.assertFalse(ok)
        ok, _, _ = pt.configure(True, tolerance_minutes=True)
        self.assertFalse(ok)

        ok, _, _ = pt.configure(True, tolerance_minutes=5)
        self.assertTrue(ok)

        base_m = time.monotonic()
        # Uma leitura fora seguida de duvida (Doze/DERP/relay) ZERA contagem e NUNCA bloqueia
        a1 = pt.process_probe({"reliable": True, "at_home": False, "reason": "fora"}, idle_seconds=300, now_mono=base_m, now_str="10:00")
        self.assertFalse(a1["lock"])
        a2 = pt.process_probe({"reliable": False, "at_home": None, "reason": "relay DERP"}, idle_seconds=300, now_mono=base_m + 250.0, now_str="10:04")
        self.assertFalse(a2["lock"])
        self.assertEqual(pt.get_public_state()["status"], "em_duvida")

        # Mesmo apos 10 min, primeira leitura fora depois da duvida comeca do zero
        a3 = pt.process_probe({"reliable": True, "at_home": False, "reason": "fora"}, idle_seconds=300, now_mono=base_m + 300.0, now_str="10:05")
        self.assertFalse(a3["lock"])

        # Aviso pre-bloqueio dentro dos ultimos 60s
        a4 = pt.process_probe({"reliable": True, "at_home": False, "reason": "fora"}, idle_seconds=300, now_mono=base_m + 560.0, now_str="10:09")
        self.assertIsNotNone(a4["warn"])
        self.assertFalse(a4["lock"])

        # Nao bloqueia se o usuario estiver mexendo no notebook agora (idle < 45s)
        a5 = pt.process_probe({"reliable": True, "at_home": False, "reason": "fora"}, idle_seconds=5.0, now_mono=base_m + 620.0, now_str="10:10")
        self.assertFalse(a5["lock"])

        # Bloqueia somente apos ausencia confirmada + tolerancia + ociosidade
        a6 = pt.process_probe({"reliable": True, "at_home": False, "reason": "fora"}, idle_seconds=120.0, now_mono=base_m + 660.0, now_str="10:11")
        self.assertTrue(a6["lock"])
        self.assertEqual(pt.get_public_state()["status"], "bloqueado")

        # Chegada apenas avisa e registra — nunca desbloqueia
        a7 = pt.process_probe({"reliable": True, "at_home": True, "reason": "em casa"}, idle_seconds=120.0, now_mono=base_m + 800.0, now_str="10:13")
        self.assertFalse(a7["lock"])
        self.assertIsNotNone(a7["arrived"])
        self.assertTrue(pt.get_public_state()["chegou_recentemente"])

    def test_guest_session_entropy_hashing_allowlist_revoke_and_ratelimit(self):
        with tempfile.TemporaryDirectory(prefix="chulapito_gst_", ignore_cleanup_errors=True) as td:
            state_path = pathlib.Path(td) / "convidado_sessoes.json"
            gm = etapa4_features.GuestSessionManager(state_path)

            # Validacoes de TTL e rotulo
            self.assertEqual(gm.create_session(minutos=4)[0], 400)
            self.assertEqual(gm.create_session(minutos=481)[0], 400)
            self.assertEqual(gm.create_session(minutos=True)[0], 400)
            self.assertEqual(gm.create_session(minutos=30, rotulo=123)[0], 400)

            codes = []
            for i in range(5):
                st, payload = gm.create_session(minutos=30, rotulo=f"Sala {i}")
                self.assertEqual(st, 200)
                code = payload["codigo"]
                self.assertGreaterEqual(len(code), 24)
                codes.append((payload["id"], code))

            # Maximo 5 sessoes ativas
            self.assertEqual(gm.create_session(minutos=30)[0], 429)

            # Codigo em texto puro NUNCA aparece no arquivo salvo nem na listagem
            disk_txt = state_path.read_text(encoding="utf-8")
            list_txt = json.dumps(gm.list_sessions())
            for _, code in codes:
                self.assertNotIn(code, disk_txt)
                self.assertNotIn(code, list_txt)

            # Allowlist fechada de convidado
            for allowed in ("volume_definir", "volume_mais", "volume_menos", "volume_mudo", "midia_play_pause", "avancar_10s", "voltar_10s", "tela_cheia_alternar", "pular_abertura"):
                self.assertTrue(gm.is_command_allowed(allowed))
            for forbidden in ("abrir_chrome", "fechar_janela", "bloquear", "desligar", "reiniciar", "capturar_tela", "download_iniciar", "clipboard_ler", "convidado_criar", "convidado_revogar"):
                self.assertFalse(gm.is_command_allowed(forbidden))

            # Autenticacao e revogacao imediata
            sid0, code0 = codes[0]
            st_ok, sess, _ = gm.authenticate(code0, client_ip="10.0.0.1")
            self.assertEqual(st_ok, 200)
            self.assertEqual(sess["id"], sid0)
            self.assertEqual(gm.revoke(session_id=sid0)[0], 200)
            st_rev, _, _ = gm.authenticate(code0, client_ip="10.0.0.1")
            self.assertEqual(st_rev, 401)

            # Rate limit apos 10 falhas em 60s
            for _ in range(10):
                gm.authenticate("codigo-invalido-000", client_ip="10.0.0.9")
            st_rl, _, _ = gm.authenticate("codigo-invalido-000", client_ip="10.0.0.9")
            self.assertEqual(st_rl, 429)

    def test_intent_catalog_matches_config_example_and_confirmations(self):
        cfg = json.loads((REPO_ROOT / "config.example.json").read_text(encoding="utf-8"))
        cmds = cfg["commands"]
        cat = etapa4_features.build_intent_catalog(cmds)
        self.assertTrue(cat["ok"])
        self.assertGreaterEqual(cat["total"], 30)
        by_cmd = {it["comando"]: it for it in cat["intencoes"]}
        for it in cat["intencoes"]:
            self.assertIn(it["comando"], cmds, f"Intencao aponta para comando fora de config.example.json: {it['comando']}")
        for must_confirm in ("modo_jogo", "modo_dormir", "modo_foco_iniciar", "fechar_janela", "discord_sair_call", "bloquear", "desligar", "reiniciar", "historico_limpar", "presenca_configurar"):
            self.assertIn(must_confirm, by_cmd)
            self.assertTrue(by_cmd[must_confirm]["pede_confirmacao"], f"{must_confirm} deveria exigir confirmacao")

    def test_hygiene_gitignore_and_backup_files_exclude_guest_secrets(self):
        gi = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("convidado_sessoes.json", gi)
        self.assertIn("token.txt", gi)
        ws = (REPO_ROOT / "bridge" / "win_system.py").read_text(encoding="utf-8")
        self.assertNotIn('"convidado_sessoes.json"', ws)
        self.assertNotIn('"token.txt"', ws.split("BACKUP_FILES = (", 1)[1].split(")", 1)[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
