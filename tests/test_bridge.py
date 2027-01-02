"""Testes automatizados da ponte Chulapito PC Bridge em ambiente isolado (sem token real e sem tocar no PC)."""

import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
TEST_TOKEN = "ci-test-token-not-real-0000000000000000"


def _find_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class BridgeSecurityAndApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_obj = tempfile.TemporaryDirectory(prefix="chulapito_ci_")
        cls.work_dir = pathlib.Path(cls.tmp_obj.name)
        shutil.copytree(REPO_ROOT / "bridge", cls.work_dir / "bridge")
        shutil.copytree(REPO_ROOT / "web", cls.work_dir / "web")

        cls.port = _find_free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"

        cfg = json.loads((REPO_ROOT / "config.example.json").read_text(encoding="utf-8"))
        cfg["host"] = "127.0.0.1"
        cfg["port"] = cls.port
        cfg["downloads_dir"] = str(cls.work_dir / "downloads_test")
        (cls.work_dir / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        (cls.work_dir / "token.txt").write_text(TEST_TOKEN, encoding="utf-8")

        cls._stderr_path = cls.work_dir / "server_stderr.log"
        cls._stderr_file = open(cls._stderr_path, "w", encoding="utf-8")
        proc_env = os.environ.copy()
        proc_env["CHULAPITO_DISABLE_WAKE_HOOKS"] = "1"
        cls.proc = subprocess.Popen(
            [sys.executable, str(cls.work_dir / "bridge" / "server.py")],
            cwd=str(cls.work_dir),
            stdout=subprocess.DEVNULL,
            stderr=cls._stderr_file,
            env=proc_env,
        )

        ready = False
        for _ in range(40):
            try:
                with urllib.request.urlopen(cls.base_url + "/health", timeout=2) as resp:
                    if resp.status == 200:
                        ready = True
                        break
            except Exception:
                if cls.proc.poll() is not None:
                    break
                time.sleep(0.2)

        if not ready:
            cls._stderr_file.close()
            stderr = cls._stderr_path.read_text(encoding="utf-8", errors="replace") if cls._stderr_path.exists() else ""
            raise RuntimeError(f"Servidor de teste nao subiu na porta {cls.port}: {stderr}")

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "proc", None) is not None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except Exception:
                cls.proc.kill()
        if getattr(cls, "_stderr_file", None) is not None:
            try:
                cls._stderr_file.close()
            except Exception:
                pass
        if getattr(cls, "tmp_obj", None) is not None:
            cls.tmp_obj.cleanup()

    def _req(self, method, path, body=None, token=TEST_TOKEN, extra_headers=None, raw_body=None):
        headers = {}
        if token is not None:
            headers["X-Chulapito-Token"] = token
        if extra_headers:
            headers.update(extra_headers)
        data = raw_body
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                try:
                    return resp.status, json.loads(raw)
                except Exception:
                    return resp.status, raw
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read().decode("utf-8", errors="replace")
            finally:
                exc.close()
            try:
                return exc.code, json.loads(raw)
            except Exception:
                return exc.code, raw

    def test_health_and_static_shell_never_leak_token(self):
        st, data = self._req("GET", "/health", token=None)
        self.assertEqual(st, 200)
        self.assertTrue(data.get("ok"))

        for route in ("/painel", "/manifest.webmanifest", "/sw.js", "/icons/icon.svg"):
            st_r, content = self._req("GET", route, token=None)
            self.assertEqual(st_r, 200, f"Falha em {route}")
            self.assertNotIn(TEST_TOKEN, str(content), f"Token vazou em {route}")

    def test_command_without_token_or_wrong_token_is_rejected(self):
        st_no, _ = self._req("POST", "/command", {"command": "status"}, token=None)
        self.assertEqual(st_no, 401)

        st_wrong, _ = self._req("POST", "/command", {"command": "status"}, token="token-errado")
        self.assertEqual(st_wrong, 401)

        for protected_route in ("/commands", "/estado", "/apps", "/jogos", "/jogos/perfis", "/avisos", "/rotinas", "/historico", "/clipboard", "/downloads", "/capturas", "/captura/cap_000000000000", "/tela-viva", "/foco", "/saude", "/intencoes", "/audio", "/baterias", "/convidado/sessoes", "/convidados"):
            st_p, _ = self._req("GET", protected_route, token=None)
            self.assertEqual(st_p, 401, f"Rota {protected_route} deveria exigir token")

    def test_command_outside_allowlist_is_rejected(self):
        for forbidden_cmd in ("executar_shell", "rm_rf", "cmd.exe", "comando_inventado"):
            st, data = self._req("POST", "/command", {"command": forbidden_cmd})
            self.assertEqual(st, 404)
            self.assertFalse(data.get("ok"))

    def test_volume_outside_0_to_100_is_rejected(self):
        for bad_vol in (-1, -50, 101, 250, "50", True, None):
            st, data = self._req("POST", "/command", {"command": "volume_definir", "volume": bad_vol})
            self.assertEqual(st, 400, f"volume={bad_vol!r} deveria retornar 400")
            self.assertFalse(data.get("ok"))

    def test_link_outside_allowed_domains_is_rejected(self):
        invalid_urls = [
            "https://evil.example.com/watch?v=123",
            "http://www.youtube.com/watch?v=123",
            "javascript:alert(1)",
            "https://user:pass@www.youtube.com/watch?v=123",
            "https://www.youtube.com:8443/watch?v=123",
            "nao e uma url",
        ]
        for bad_url in invalid_urls:
            st, data = self._req("POST", "/command", {"command": "abrir_video", "url": bad_url})
            self.assertEqual(st, 400, f"url={bad_url!r} deveria ser rejeitada")
            self.assertFalse(data.get("ok"))

    def test_live_state_and_status_with_token(self):
        st_cmd, data_cmd = self._req("POST", "/command", {"command": "status"})
        self.assertEqual(st_cmd, 200)
        self.assertTrue(data_cmd.get("ok"))

        st_est, data_est = self._req("GET", "/estado")
        self.assertEqual(st_est, 200)
        self.assertTrue(data_est.get("ok"))
        for key in ("cena_ativa", "volume", "cpu_percent", "ram", "monitores", "presenca", "discord", "online_desde"):
            self.assertIn(key, data_est)

    def test_extra_input_bounds_and_safe_features(self):
        # mouse_mover fora do limite (-60..60)
        st_m, _ = self._req("POST", "/command", {"command": "mouse_mover", "dx": 120, "dy": 0})
        self.assertEqual(st_m, 400)

        # texto acima do limite de 2000 caracteres
        st_t, _ = self._req("POST", "/command", {"command": "enviar_texto", "texto": "x" * 2005, "colar": False})
        self.assertEqual(st_t, 400)

        # abrir_jogo_steam rejeita caminho de executavel
        st_g, _ = self._req("POST", "/command", {"command": "abrir_jogo_steam", "id": r"C:\Windows\System32\calc.exe"})
        self.assertEqual(st_g, 400)

        # fechar_janela rejeita identificador invalido
        st_w, _ = self._req("POST", "/command", {"command": "fechar_janela", "id": "w_invalido_000"})
        self.assertEqual(st_w, 404)

        # upload bloqueia executavel (.exe)
        st_up, _ = self._req(
            "POST",
            "/enviar-arquivo",
            extra_headers={"X-File-Name": "malicioso.exe"},
            raw_body=b"MZ-fake",
        )
        self.assertEqual(st_up, 400)

        # avisos cursor: 1a leitura traz ponte_reiniciada, 2a leitura vem vazia
        st_a1, da1 = self._req("GET", "/avisos")
        self.assertEqual(st_a1, 200)
        self.assertGreaterEqual(da1.get("novos_count", 0), 1)
        st_a2, da2 = self._req("GET", "/avisos")
        self.assertEqual(st_a2, 200)
        self.assertEqual(da2.get("novos_count"), 0)

        # rotina rejeita desligar e cria pausada por padrao
        st_rbad, _ = self._req("POST", "/command", {
            "command": "rotina_salvar", "nome": "Proibida", "dias": [0], "horario": "23:55", "cena": "desligar"
        })
        self.assertEqual(st_rbad, 400)

        st_rok, drok = self._req("POST", "/command", {
            "command": "rotina_salvar", "nome": "Teste CI", "dias": [0], "horario": "23:55", "cena": "modo_estudo"
        })
        self.assertEqual(st_rok, 200)
        rot = drok.get("rotina", {})
        self.assertFalse(rot.get("ativa"))

        st_rdel, _ = self._req("POST", "/command", {"command": "rotina_excluir", "id": rot["id"]})
        self.assertEqual(st_rdel, 200)

    def test_abrir_video_do_celular_security_and_validation(self):
        # 1) Comando deve estar na lista fechada /commands
        st_cmds, d_cmds = self._req("GET", "/commands")
        self.assertEqual(st_cmds, 200)
        self.assertIn("abrir_video_do_celular", d_cmds.get("commands", []))

        # 2) Sem token ou com token errado deve retornar 401
        payload_ok_shape = {
            "command": "abrir_video_do_celular",
            "servico": "youtube",
            "url": "https://youtu.be/aqz-KE-bpKQ",
        }
        st_no, _ = self._req("POST", "/command", payload_ok_shape, token=None)
        self.assertEqual(st_no, 401)
        st_wrong, _ = self._req("POST", "/command", payload_ok_shape, token="token-errado")
        self.assertEqual(st_wrong, 401)

        # 3) Dominios fora da lista permitida ou esquemas invalidos -> 400
        bad_urls = [
            "https://evil.example.com/watch?v=123",
            "http://youtu.be/aqz-KE-bpKQ",
            "http://www.youtube.com/watch?v=aqz-KE-bpKQ",
            "https://www.youtube.com:8443/watch?v=aqz-KE-bpKQ",
            "javascript:alert(1)",
            "texto solto sem url",
        ]
        for bad_url in bad_urls:
            st, data = self._req(
                "POST",
                "/command",
                {"command": "abrir_video_do_celular", "servico": "youtube", "url": bad_url},
            )
            self.assertEqual(st, 400, f"url={bad_url!r} deveria retornar 400")
            self.assertFalse(data.get("ok"))

        # 4) Campos invalidos, faltantes ou extras -> 400
        invalid_payloads = [
            # falta titulo e url
            {"command": "abrir_video_do_celular", "servico": "youtube"},
            # servico fora da lista fechada
            {"command": "abrir_video_do_celular", "servico": "netflix", "titulo": "Teste"},
            {"command": "abrir_video_do_celular", "servico": 123, "titulo": "Teste"},
            # sem url e sem servico
            {"command": "abrir_video_do_celular", "titulo": "Video sem servico"},
            # servico divergente do dominio da url
            {
                "command": "abrir_video_do_celular",
                "servico": "crunchyroll",
                "url": "https://youtu.be/aqz-KE-bpKQ",
            },
            # posicao_segundos invalida (negativa, booleana, texto, acima do limite)
            {"command": "abrir_video_do_celular", "servico": "youtube", "titulo": "Teste", "posicao_segundos": -5},
            {"command": "abrir_video_do_celular", "servico": "youtube", "titulo": "Teste", "posicao_segundos": True},
            {"command": "abrir_video_do_celular", "servico": "youtube", "titulo": "Teste", "posicao_segundos": "45"},
            {"command": "abrir_video_do_celular", "servico": "youtube", "titulo": "Teste", "posicao_segundos": 999999},
            # titulo e canal fora de tipo/limite ou com controle
            {"command": "abrir_video_do_celular", "servico": "youtube", "titulo": 999},
            {"command": "abrir_video_do_celular", "servico": "youtube", "titulo": "A" * 205},
            {"command": "abrir_video_do_celular", "servico": "youtube", "titulo": "Linha1\nLinha2"},
            {"command": "abrir_video_do_celular", "servico": "youtube", "titulo": "Ok", "canal": "C" * 125},
            {"command": "abrir_video_do_celular", "servico": "youtube", "titulo": "Ok", "canal": "Bad\x00Chan"},
            # campo extra nao permitido
            {"command": "abrir_video_do_celular", "servico": "youtube", "titulo": "Ok", "shell_cmd": "calc"},
        ]
        for body in invalid_payloads:
            st, data = self._req("POST", "/command", body)
            self.assertEqual(st, 400, f"payload={body!r} deveria retornar 400")
            self.assertFalse(data.get("ok"))

        # 5) Historico nao deve vazar titulo/url detalhados mesmo apos rejeicoes
        st_h, d_h = self._req("GET", "/historico")
        self.assertEqual(st_h, 200)
        hist_text = json.dumps(d_h.get("items", []), ensure_ascii=False)
        self.assertNotIn("evil.example.com", hist_text)
        self.assertNotIn("Video sem servico", hist_text)

    def test_historico_limpar_security_and_behavior(self):
        # 1) Exige token
        st_no, _ = self._req("POST", "/command", {"command": "historico_limpar"}, token=None)
        self.assertEqual(st_no, 401)

        # 2) Rejeita campos extras
        st_extra, _ = self._req("POST", "/command", {"command": "historico_limpar", "force": True})
        self.assertEqual(st_extra, 400)

        # 3) Gera um item no historico e limpa mantendo config.json e token.txt intactos
        st_s, _ = self._req("POST", "/command", {"command": "status"})
        self.assertEqual(st_s, 200)
        st_before, d_before = self._req("GET", "/historico")
        self.assertEqual(st_before, 200)
        self.assertGreaterEqual(len(d_before.get("items", [])), 1)

        st_clr, d_clr = self._req("POST", "/command", {"command": "historico_limpar"})
        self.assertEqual(st_clr, 200)
        self.assertTrue(d_clr.get("ok"))

        st_after, d_after = self._req("GET", "/historico")
        self.assertEqual(st_after, 200)
        self.assertEqual(d_after.get("items"), [])
        self.assertTrue((self.work_dir / "config.json").exists())
        self.assertTrue((self.work_dir / "token.txt").exists())

    def test_offline_shell_and_sw_timeout_security(self):
        st_sw, sw_text = self._req("GET", "/sw.js", token=None)
        self.assertEqual(st_sw, 200)
        self.assertIn("chulapito-shell-v25", sw_text)
        self.assertIn("PANEL_NETWORK_TIMEOUT_MS", sw_text)
        self.assertIn("noCachePrefixes", sw_text)
        for pfx in ("/despertares", "/clipboard", "/downloads", "/capturas", "/captura", "/tela-viva", "/jogos/perfis", "/foco", "/saude", "/intencoes", "/convidado", "/convidados", "/onboarding", "/setup", "/diagnostico", "/atualizacao", "/espelho"):
            self.assertIn(pfx, sw_text)
        self.assertIn("AbortController", sw_text)
        self.assertIn("/health", sw_text)
        self.assertNotIn(TEST_TOKEN, sw_text)

        st_p, html = self._req("GET", "/painel", token=None)
        self.assertEqual(st_p, 200)
        self.assertIn("#121315", html)
        self.assertNotIn("backdrop-filter:", html)
        self.assertIn("blur(4px) brightness(0.55)", html)
        self.assertIn("skipUndo", html)
        self.assertIn("syncSidebarTooltips", html)
        self.assertIn('id="offline-screen"', html)
        self.assertIn("Acorde ele no botão de energia ou confira o Tailscale no celular", html)
        self.assertIn("fetchWithTimeout", html)
        self.assertIn("offline-retry-btn", html)
        for removed in ("offline-wake-btn", "sys-wake-btn", "vernopc://acordar", "Acordar notebook", "data-cmd=\"ligar_notebook\""):
            self.assertNotIn(removed, html, f"Referencia removida ainda presente: {removed}")
        self.assertIn("Acorde ele no botão de energia ou confira o Tailscale no celular", sw_text)
        self.assertNotIn(TEST_TOKEN, html)

    def test_z_despertares_endpoint_and_removed_wake_commands(self):
        # 1) GET /despertares exige token
        st_no, _ = self._req("GET", "/despertares", token=None)
        self.assertEqual(st_no, 401)
        st_ok, data = self._req("GET", "/despertares?filtro=todos")
        self.assertEqual(st_ok, 200)
        self.assertTrue(data.get("ok"))
        self.assertIn("despertares", data)

        # 2) ligar_notebook e confirmar_despertar_celular foram removidos da lista fechada
        st_cmds, d_cmds = self._req("GET", "/commands")
        self.assertEqual(st_cmds, 200)
        cmds = d_cmds.get("commands", [])
        self.assertNotIn("ligar_notebook", cmds)
        self.assertNotIn("confirmar_despertar_celular", cmds)
        st_rem, _ = self._req("POST", "/command", {"command": "ligar_notebook"})
        self.assertEqual(st_rem, 404)

        # 3) /avisos inclui despertar_inesperado como preferencia configuravel
        st_av, d_av = self._req("GET", "/avisos?recentes=1")
        self.assertEqual(st_av, 200)
        self.assertIn("despertar_inesperado", d_av.get("config", {}))
        self.assertIn("despertar_inesperado", d_av.get("labels", {}))

    def test_mouse_cursor_size_validation_and_prime_chrome_removed(self):
        # 1) abrir_prime_video (Chrome) foi removido; apenas o app permanece
        st_cmds, d_cmds = self._req("GET", "/commands")
        self.assertEqual(st_cmds, 200)
        cmds = d_cmds.get("commands", [])
        self.assertNotIn("abrir_prime_video", cmds)
        self.assertIn("abrir_prime_video_app", cmds)
        self.assertIn("mouse_tamanho_definir", cmds)

        st_pv, _ = self._req("POST", "/command", {"command": "abrir_prime_video"})
        self.assertEqual(st_pv, 404)

        # 2) mouse_tamanho_definir exige token e valida faixa 1..15 e campos extras
        st_no, _ = self._req("POST", "/command", {"command": "mouse_tamanho_definir", "tamanho": 2}, token=None)
        self.assertEqual(st_no, 401)
        for bad in (
            {"command": "mouse_tamanho_definir", "tamanho": 0},
            {"command": "mouse_tamanho_definir", "tamanho": 16},
            {"command": "mouse_tamanho_definir", "tamanho": "grande"},
            {"command": "mouse_tamanho_definir", "tamanho": True},
            {"command": "mouse_tamanho_definir", "tamanho": 2, "extra": 1},
        ):
            st_b, _ = self._req("POST", "/command", bad)
            self.assertEqual(st_b, 400, f"payload invalido deveria retornar 400: {bad!r}")

        # 3) GET /estado expoe mouse_cursor
        st_est, est = self._req("GET", "/estado")
        self.assertEqual(st_est, 200)
        self.assertIn("mouse_cursor", est)
        self.assertIn("level", est["mouse_cursor"])

    def test_voice_ui_and_modo_dormir_bounds(self):
        st_p, html = self._req("GET", "/painel", token=None)
        self.assertEqual(st_p, 200)
        self.assertIn('id="voice-sheet-scrim"', html)
        self.assertIn("parseVoiceCommand", html)
        self.assertIn("reconhecimento nativo do navegador", html)
        self.assertNotIn("eval(", html)
        self.assertNotIn("new Function(", html)
        self.assertNotIn(TEST_TOKEN, html)

        # modo_dormir valida faixa de minutos, acao_final e campos extras
        for bad in (
            {"command": "modo_dormir", "minutos": 0, "acao_final": "suspender"},
            {"command": "modo_dormir", "minutos": -5, "acao_final": "suspender"},
            {"command": "modo_dormir", "minutos": 181, "acao_final": "suspender"},
            {"command": "modo_dormir", "minutos": True, "acao_final": "suspender"},
            {"command": "modo_dormir", "minutos": "30", "acao_final": "suspender"},
            {"command": "modo_dormir", "minutos": 30, "acao_final": "formatar"},
            {"command": "modo_dormir", "minutos": 30, "acao_final": "suspender", "extra": 1},
        ):
            st_b, _ = self._req("POST", "/command", bad)
            self.assertEqual(st_b, 400, f"modo_dormir invalido deveria retornar 400: {bad!r}")

    def test_etapa4_saude_intencoes_guest_isolation_and_sw_v20(self):
        # 1) sw.js v22 + guest bypass + noCachePrefixes
        st_sw, sw_txt = self._req("GET", "/sw.js", token=None)
        self.assertEqual(st_sw, 200)
        self.assertIn("chulapito-shell-v25", sw_txt)
        self.assertIn('"/espelho"', sw_txt)
        self.assertIn('"/audio"', sw_txt)
        self.assertIn('"/baterias"', sw_txt)
        self.assertIn("X-Chulapito-Guest", sw_txt)
        for pfx in ("/saude", "/intencoes", "/convidado", "/convidados", "/onboarding", "/setup", "/diagnostico", "/atualizacao"):
            self.assertIn(pfx, sw_txt)
        for prot in ("/onboarding/detectar", "/diagnostico", "/atualizacao"):
            st_u, _ = self._req("GET", prot, token=None)
            self.assertEqual(st_u, 401, f"{prot} deve exigir token")

        # 2) /saude & /intencoes with token
        st_s, sd = self._req("GET", "/saude")
        self.assertEqual(st_s, 200)
        self.assertTrue(sd.get("ok"))
        self.assertIn(sd.get("status_geral"), ("tudo_certo", "atencao", "alerta"))

        st_i, idata = self._req("GET", "/intencoes")
        self.assertEqual(st_i, 200)
        self.assertGreaterEqual(idata.get("total", 0), 30)

        # 3) /convidado rejects query string codes with 400
        st_q, _ = self._req("GET", "/convidado?code=abc", token=None)
        self.assertEqual(st_q, 400)
        st_ghtml, ghtml = self._req("GET", "/convidado", token=None)
        self.assertEqual(st_ghtml, 200)
        self.assertNotIn(TEST_TOKEN, ghtml)

        # 4) Guest creation, strict isolation & immediate revocation
        st_c, cdata = self._req("POST", "/command", {"command": "convidado_criar", "minutos": 15, "rotulo": "CI"})
        self.assertEqual(st_c, 200)
        gcode = cdata["codigo"]
        gid = cdata["id"]

        st_list, ldata = self._req("GET", "/convidado/sessoes")
        self.assertEqual(st_list, 200)
        self.assertNotIn(gcode, json.dumps(ldata))

        # Guest code cannot hit privileged main endpoints via X-Chulapito-Token
        st_priv, _ = self._req("GET", "/saude", token=gcode)
        self.assertEqual(st_priv, 401)
        st_pcmd, _ = self._req("POST", "/command", {"command": "status"}, token=gcode)
        self.assertEqual(st_pcmd, 401)

        # Guest cannot run non-guest command via /convidado/command
        gh = {"X-Chulapito-Guest": gcode}
        st_forb, _ = self._req("POST", "/convidado/command", {"command": "abrir_chrome"}, token=None, extra_headers=gh)
        self.assertEqual(st_forb, 403)
        st_vol_bad, _ = self._req("POST", "/convidado/command", {"command": "volume_definir", "volume": 101}, token=None, extra_headers=gh)
        self.assertEqual(st_vol_bad, 400)
        st_ge, ge = self._req("GET", "/convidado/estado", token=None, extra_headers=gh)
        self.assertEqual(st_ge, 200)
        self.assertTrue(ge.get("ok"))

        # Revoke -> immediate 401
        st_rev, _ = self._req("POST", "/command", {"command": "convidado_revogar", "id": gid})
        self.assertEqual(st_rev, 200)
        st_after, _ = self._req("GET", "/convidado/estado", token=None, extra_headers=gh)
        self.assertEqual(st_after, 401)

    def test_etapa_a_audio_baterias_auth_guest_isolation_and_bounds(self):
        # /audio e /baterias respondem com token e nunca expoem MAC/GUID crus
        st_a, adata = self._req("GET", "/audio")
        self.assertEqual(st_a, 200)
        self.assertTrue(adata.get("ok"))
        self.assertEqual(len(adata.get("eq", {}).get("perfis", [])), 8)
        self.assertNotIn("{0.0.0", json.dumps(adata))

        st_b, bdata = self._req("GET", "/baterias")
        self.assertEqual(st_b, 200)
        self.assertTrue(bdata.get("ok"))
        for key in ("notebook", "fone", "controle", "celular"):
            self.assertIn(key, bdata)

        # Convidado isolado (401 em /audio e /baterias, 403 nos 6 comandos)
        st_c, cdata = self._req("POST", "/command", {"command": "convidado_criar", "minutos": 10, "rotulo": "CI-A"})
        self.assertEqual(st_c, 200)
        gcode = cdata["codigo"]
        gid = cdata["id"]
        try:
            self.assertEqual(self._req("GET", "/audio", token=gcode)[0], 401)
            self.assertEqual(self._req("GET", "/baterias", token=gcode)[0], 401)
            gh = {"X-Chulapito-Guest": gcode}
            for body in (
                {"command": "audio_perfil_eq", "perfil": "padrao"},
                {"command": "audio_eq_restaurar"},
                {"command": "audio_contexto_configurar", "ativo": False},
                {"command": "audio_saida_definir", "categoria": "fone"},
                {"command": "audio_app_volume", "app": "spotify", "volume": 50},
                {"command": "microfone_mudo", "mutado": False},
            ):
                self.assertEqual(self._req("POST", "/convidado/command", body, token=None, extra_headers=gh)[0], 403)
        finally:
            self._req("POST", "/command", {"command": "convidado_revogar", "id": gid})

        # Validacao estrita (400)
        for bad in (
            {"command": "audio_perfil_eq", "perfil": "../peace.txt"},
            {"command": "audio_perfil_eq", "perfil": "padrao", "extra": 1},
            {"command": "audio_eq_restaurar", "force": True},
            {"command": "audio_contexto_configurar", "ativo": "sim"},
            {"command": "audio_contexto_configurar", "ativo": True, "mapa": {"modo_fake": "jogo"}},
            {"command": "audio_saida_definir", "id": "{0.0.0.00000000}.{11111111-1111-1111-1111-111111111111}"},
            {"command": "audio_app_volume", "app": "spotify", "volume": 101},
            {"command": "audio_app_volume", "app": "spotify", "volume": True},
            {"command": "microfone_mudo", "mutado": 1},
        ):
            st_bad, _ = self._req("POST", "/command", bad)
            self.assertEqual(st_bad, 400, f"Esperava 400 para {bad}")

    def test_reorg_tv_removed_10_sections_and_capture_dest_validation(self):
        st_p, html = self._req("GET", "/painel", token=None)
        self.assertEqual(st_p, 200)
        # TV remote removido
        for gone in ('id="remote-only-bar"', 'class="key dpad-up"', 'data-cmd="tecla_seta_cima"', 'data-cmd="tecla_ok"', 'data-cmd="tecla_voltar"'):
            self.assertNotIn(gone, html, f"Controle de TV deveria ter sido removido: {gone}")
        # 10 secoes + novos recursos presentes
        for need in (
            'id="page-inicio"', 'id="page-cenas"', 'id="page-midia"', 'id="page-jogos"',
            'id="page-apps"', 'id="page-trocar"', 'id="page-foco"', 'id="page-tela-viva"',
            'id="page-sistema"', 'id="page-config"', 'id="live-status-strip"',
            'id="undo-toast"', 'id="thumb-dock"', 'id="wake-queue-banner"',
            'data-cap-dest="capturas"', 'data-cap-dest="clipboard"',
            'data-cap-dest="celular"', 'data-cap-dest="nota"',
            'chulapito_offline_queue_v1', 'initTouchTapGuard',
        ):
            self.assertIn(need, html, f"Falta ancora da reorganizacao: {need}")
        # Validacao HTTP de destino de captura
        for bad in (
            {"command": "capturar_tela", "destino": "nuvem", "confirmado": True},
            {"command": "capturar_tela", "destino": "capturas", "nota_texto": "erro", "confirmado": True},
            {"command": "capturar_tela", "destino": "nota", "nota_texto": "x" * 201, "confirmado": True},
        ):
            self.assertEqual(self._req("POST", "/command", bad)[0], 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
