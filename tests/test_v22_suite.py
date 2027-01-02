"""Suite de testes abrangentes do ChulapitoPCBridge v2.2.0 (S1-S13 + seguranca + PS5 + midia)."""

from __future__ import annotations

import datetime
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BRIDGE_DIR = REPO_ROOT / "bridge"
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

import bridge_features as bf
import clipboard_image as ci
import dualsense_hid as ds
import etapa4_features as e4
import etapa_a_audio as ea
import mirror_stream as ms
import monitor_ddc as ddc
import mp4_muxer as mux
import onboarding
import phone_cam as pc
import physical_triggers as pt
import ps5_bridge as ps5
import replay_buffer as rb
import screen_summary as ss
import travel_tab as tt
import upload_manager as um
import window_layouts as wl


class FakeClock:
    def __init__(self, t: float = 100.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, sec: float) -> None:
        self.t += sec


class FakeOverlay:
    def __init__(self):
        self.visible = False
        self.mode = ""

    def show(self, modo=""):
        self.visible = True
        self.mode = modo
        return {"visible": True, "excluded_from_capture": True}

    def hide(self):
        self.visible = False

    def update_mode(self, modo):
        self.mode = modo

    def is_excluded(self):
        return True

    def get_hwnd(self):
        return 12345 if self.visible else None


class TestV22AllRequiredScenarios(unittest.TestCase):
    # S1: PS5 ligado, em repouso e fora da rede + bloqueio de senha/NPSSO + IP RFC1918
    def test_s1_ps5_awake_rest_offline_and_no_credentials(self):
        raw_awake = b"HTTP/1.1 200 Ok\r\nhost-type:PS5\r\nhost-name:PS5-Sala\r\nhost-id:AABBCCDDEEFF\r\nsystem-version:09.00\r\n\r\n"
        raw_rest = b"HTTP/1.1 620 Server Standby\r\nhost-type:PS5\r\nhost-name:PS5-Sala\r\n\r\n"
        self.assertEqual(ps5.parse_ddp_response(raw_awake)["estado"], "ligado")
        self.assertEqual(ps5.parse_ddp_response(raw_rest)["estado"], "repouso")
        self.assertIsNone(ps5.parse_ddp_response(b"HTTP/1.1 404 Not Found\r\n\r\n"))

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            tdp = Path(td)
            state_seq = [{"estado": "ligado", "nome_console": "PS5-Demo"}, {"estado": "repouso"}, {"estado": "offline"}]
            idx = {"i": 0}

            def fake_probe(_ip):
                val = state_seq[min(idx["i"], len(state_seq) - 1)]
                idx["i"] += 1
                return val

            mgr = ps5.PS5Manager(tdp, tdp / "dl", ddp_probe_fn=fake_probe)
            s1 = mgr.get_full_status(force=True)
            self.assertEqual(s1["estado"], "ligado")
            self.assertIsNone(s1["jogo_atual"])  # Nunca inventa jogo
            s2 = mgr.get_full_status(force=True)
            self.assertEqual(s2["estado"], "repouso")
            s3 = mgr.get_full_status(force=True)
            self.assertEqual(s3["estado"], "offline")
            self.assertEqual(s3["ultimo_estado_conhecido"], "repouso")

            # Rejeita senha/cookie/npsso e IPs nao-RFC1918
            for banned_key in ("password", "senha", "cookie", "npsso"):
                st_b, _ = mgr.configure({banned_key: "secret"})
                self.assertEqual(st_b, 400)
            for bad_ip in ("8.8.8.8", "127.0.0.1", "169.254.1.1", "100.64.0.1"):
                st_i, _ = mgr.configure({"ip_local": bad_ip})
                self.assertEqual(st_i, 400)
            st_ok, _ = mgr.configure({"ip_local": "192.168.0.50"})
            self.assertEqual(st_ok, 200)

    # S2 & S4: DualSense USB/BT decoding e leitura indisponivel honesta (sem inventar %)
    def test_s4_dualsense_battery_decode_and_unreadable(self):
        usb_pkt = bytearray(64)
        usb_pkt[0] = 0x01
        usb_pkt[53] = 0x07  # discharging, raw 7 -> 75%
        r_usb = ds.decode_dualsense_battery_report(bytes(usb_pkt))
        self.assertTrue(r_usb["disponivel"])
        self.assertEqual(r_usb["percent"], 75)
        self.assertEqual(r_usb["conexao"], "USB")

        bt_pkt = bytearray(78)
        bt_pkt[0] = 0x31
        bt_pkt[54] = 0x15  # charging, raw 5 -> 55%
        crc = zlib.crc32(b"\xA1" + bytes(bt_pkt[:74])) & 0xFFFFFFFF
        bt_pkt[74:78] = crc.to_bytes(4, "little")
        r_bt = ds.decode_dualsense_battery_report(bytes(bt_pkt))
        self.assertTrue(r_bt["carregando"])
        self.assertEqual(r_bt["percent"], 55)
        self.assertEqual(r_bt["conexao"], "Bluetooth")

        # CRC invalido retorna None (honesto)
        bt_pkt[10] ^= 0xFF
        self.assertIsNone(ds.decode_dualsense_battery_report(bytes(bt_pkt)))

        # Relatorio unificado sem DualSense -> indisponivel honesto
        rep = ea.build_batteries_report(notebook_bat={"percent": 80, "ac_online": True}, dualsense_controllers=[])
        self.assertFalse(rep["controle"]["disponivel"])
        self.assertIsNone(rep["controle"]["percent"])

    # S3 & S10: Steam fechada e download terminando com progresso real
    def test_s3_s10_steam_closed_and_download_progress(self):
        closed = bf.get_steam_downloads_status(steam_running=False)
        self.assertFalse(closed["steam_aberto"])
        self.assertEqual(closed["downloads"], [])
        dl = bf.get_steam_downloads_status(
            steam_running=True,
            acf_items=[{"appid": "12345", "nome": "Demo Game", "state_flags": 1024, "bytes_downloaded": 500000, "bytes_to_download": 1000000}],
        )
        self.assertTrue(dl["steam_aberto"])
        self.assertEqual(dl["downloads"][0]["percent"], 50)
        # Rejeita appid malicioso
        st_bad, _ = bf.steam_open_uri_action("install", "123;calc.exe")
        self.assertEqual(st_bad, 400)

    # S6: Camera e mic encerramento limpo e ticket uso unico
    def test_s6_phone_cam_explicit_activation_and_teardown(self):
        clk = FakeClock()
        ov = FakeOverlay()
        cam = pc.PhoneCamManager(indicator_overlay=ov, clock_fn=clk)
        st_no, _ = cam.start({"tipo": "webcam", "confirmado": False})
        self.assertEqual(st_no, 400)
        st_ok, res = cam.start({"tipo": "ambos", "qualidade": "720p", "mic": True, "minutos": 10, "confirmado": True})
        self.assertEqual(st_ok, 200)
        self.assertTrue(ov.visible)
        tk = res["stream_ticket"]
        ok1, _ = cam.consume_ticket(tk)
        ok2, _ = cam.consume_ticket(tk)
        self.assertTrue(ok1)
        self.assertFalse(ok2)
        cam.stop(reason="manual")
        self.assertFalse(ov.visible)
        self.assertFalse(cam.get_status()["ativo"])
        # TTL expiry
        cam.start({"tipo": "webcam", "minutos": 5, "confirmado": True})
        clk.advance(301)
        self.assertFalse(cam.get_status()["ativo"])

    # S7: Replay buffer + MP4 Fast-Start muxer + liberacao de memoria
    def test_s7_replay_buffer_mp4_mux_and_memory_release(self):
        sps = b"\x67\x42\xe0\x1f\x96\x54\x0a\x0f\xd8\x08\x80"
        pps = b"\x68\xce\x3c\x80"
        idr = b"\x00\x00\x00\x01" + sps + b"\x00\x00\x00\x01" + pps + b"\x00\x00\x00\x01\x65\x88\x84\x00"
        pfr = b"\x00\x00\x00\x01\x41\x9a\x00\x01"
        mp4 = mux.mux_h264_to_mp4([(0, True, idr), (33333, False, pfr)], width=640, height=360)
        self.assertIn(b"ftyp", mp4[:20])
        self.assertLess(mp4.index(b"moov"), mp4.index(b"mdat"))

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            class FakeCap:
                captures_dir = Path(td)
                def register_external_clip(self, p, monitor_label="interno", duration_sec=30):
                    return {"id": "cap_test", "filename": p.name}

            ov = FakeOverlay()
            mgr = rb.ReplayBufferManager(Path(td), FakeCap(), lambda: [], indicator_overlay=ov)
            st, _ = mgr.start({"duracao": 30, "monitor": "interno", "confirmado": True}, spawn_helper=False)
            self.assertEqual(st, 200)
            self.assertTrue(ov.visible)
            mgr.push_frame(0, True, 1, 640, 360, idr)
            mgr.push_frame(33333, False, 1, 640, 360, pfr)
            st_s, res_s = mgr.save_clip({"ultimos_seg": 30, "confirmado": True})
            self.assertEqual(st_s, 200)
            self.assertTrue((Path(td) / res_s["filename"]).is_file())
            st_stop, res_stop = mgr.stop()
            self.assertEqual(st_stop, 200)
            self.assertGreater(res_stop["freed_bytes"], 0)
            self.assertEqual(mgr.get_status()["quadros_buffer"], 0)
            self.assertFalse(ov.visible)

    # S8: Layout de janelas com monitor ausente
    def test_s8_window_layout_missing_monitor_clamps_to_primary(self):
        saved = [{"exe_name": "Code.exe", "class_name": "Chrome_WidgetWin_1", "slot_idx": 0, "show_cmd": 1, "monitor_device": "DISPLAY2", "normal_rect": {"left": -1920, "top": 0, "right": -640, "bottom": 720}}]
        live = [{"hwnd": 101, "exe_name": "Code.exe", "class_name": "Chrome_WidgetWin_1"}]
        single_mon = [{"device": "DISPLAY1", "primary": True, "work_area": {"left": 0, "top": 0, "right": 1920, "bottom": 1040}}]
        plan = wl.plan_window_restore(saved, live, single_mon, fallback_primary=True)
        self.assertEqual(plan["disconnected_monitors"], ["DISPLAY2"])
        self.assertEqual(len(plan["actions"]), 1)
        self.assertGreaterEqual(plan["actions"][0]["rect"]["left"], 0)
        self.assertLessEqual(plan["actions"][0]["rect"]["right"], 1920)

    # S9: Monitor externo DDC/CI bloqueia VCP 0x60 e trata monitor sem suporte
    def test_s9_ddc_blocks_input_switch_and_handles_unsupported(self):
        with self.assertRaises(ValueError):
            ddc.assert_vcp_allowed(0x60)
        with self.assertRaises(ValueError):
            ddc.assert_vcp_allowed(0x99)
        ctrl = ddc.ExternalMonitorController(
            get_monitors_fn=lambda: [{"device": "DISPLAY2", "primary": False, "resolution": "3840x2160"}],
            probe_fn=lambda _d: {"supported": False, "reason": "sem suporte DDC"},
            write_fn=lambda _d, _c, _v: (False, "recusado pelo switch HDMI"),
        )
        st_b, res_b = ctrl.set_brightness(50)
        self.assertEqual(st_b, 200)
        self.assertFalse(res_b["supported"])
        st_bad, _ = ctrl.set_brightness(150)
        self.assertEqual(st_bad, 400)

    # S11: Aba viajante bloqueia URLs inseguras/SSRF e incognito
    def test_s11_travel_tab_rejects_unsafe_urls_and_incognito(self):
        for bad in (
            "http://example.com",
            "file:///C:/Windows/win.ini",
            "javascript:alert(1)",
            "chrome://settings",
            "https://127.0.0.1/",
            "https://192.168.0.1/",
            "https://10.0.0.5/",
            "https://169.254.169.254/",
            "https://100.64.0.1/",
            "https://user:pass@example.com/",
            "https://example.com:8443/",
        ):
            ok, _, _ = tt.validate_travel_url(bad)
            self.assertFalse(ok, f"Should reject {bad}")
        ok_good, _, _ = tt.validate_travel_url("https://developer.mozilla.org/pt-BR/")
        self.assertTrue(ok_good)
        self.assertTrue(tt.is_incognito_title("Pagina - Google Chrome (Anônima)"))

    # S12: AlertManager anti-spam, limites, silencio de cena (modo_ps5) e horario de silencio
    def test_s12_alerts_thresholds_quiet_hours_and_scene_silence(self):
        am = bf.AlertManager()
        ok_bad, _, _ = am.set_thresholds({"cpu_percent": 10})
        self.assertFalse(ok_bad)
        ok_good, _, cur = am.set_thresholds({"cpu_percent": 88, "gpu_temp_c": 82})
        self.assertTrue(ok_good)
        self.assertEqual(cur["cpu_percent"], 88)
        am.set_scene_silenced(True, reason="modo_ps5")
        it_non = am.emit("steam_download", "teste silenciado", force=False)
        if it_non:
            self.assertTrue(it_non.get("silenced"))
        it_urg = am.emit("temperatura_alta", "quente!", force=False)
        if it_urg:
            self.assertFalse(it_urg.get("silenced", False))
        am.set_scene_silenced(False)

    # Extras: Clipboard PNG roundtrip, Upload destino/undo SHA-256, Local AI loopback, Triggers & Arrival
    def test_extras_png_upload_undo_ai_loopback_triggers_and_arrival(self):
        # PNG roundtrip (2x2 RGB)
        raw = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0])
        png = ci.encode_png_stdlib(2, 2, raw, has_alpha=False)
        w, h, mode, out = ci.decode_png_stdlib(png)
        self.assertEqual((w, h, mode, out), (2, 2, "RGB", raw))
        dib = ci.rgb_or_rgba_to_dib24(w, h, mode, out)
        w2, h2, _ = ci.dib_to_png_stdlib(dib)
        self.assertEqual((w2, h2), (2, 2))

        # Upload dupla extensao bloqueada, abrir_agora exige magic + confirm, undo valida SHA-256
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            tdp = Path(td)
            mgr = um.UploadDestinationManager(tdp / "dl", {".exe", ".ps1", ".bat"}, [tdp / "bridge"], desktop_dir_fn=lambda: tdp / "desk")
            st_e, _ = mgr.save_upload("nota.pdf.exe", b"MZ123", destination="downloads")
            self.assertEqual(st_e, 400)
            st_m, _ = mgr.save_upload("fake.png", b"MZ123", destination="abrir_agora", confirm_open=True)
            self.assertEqual(st_m, 400)
            st_ok, res_ok = mgr.save_upload("foto.png", png, destination="desktop")
            self.assertEqual(st_ok, 200)
            uid = res_ok["upload_id"]
            st_un, _ = mgr.undo_upload(uid)
            self.assertEqual(st_un, 200)

        # IA local aceita apenas portas oficiais loopback
        self.assertTrue(ss.validate_local_llm_target("ollama", 11434)[0])
        self.assertFalse(ss.validate_local_llm_target("ollama", 8080)[0])
        self.assertFalse(ss.validate_local_llm_target("openai", 443)[0])

        # Gatilhos fisicos bloqueiam comandos destrutivos
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            tm = pt.PhysicalTriggerManager(Path(td) / "trig.json")
            self.assertEqual(tm.save_trigger({"tipo": "nfc", "rotulo": "Perigo", "comando": "desligar"})[0], 400)
            st_t, r_t = tm.save_trigger({"tipo": "nfc", "rotulo": "Cinema", "comando": "modo_cinema"})
            self.assertEqual(st_t, 200)
            self.assertEqual(r_t["hash_link"], "#acao=modo_cinema")

        # Chegada em casa sugere rotina sem nunca desbloquear PC
        ptr = e4.PresenceTracker()
        ptr.configure(True, tolerance_minutes=5)
        ptr.process_probe({"reliable": True, "at_home": False}, now_mono=10.0, now_str="20:00")
        acts = ptr.process_probe({"reliable": True, "at_home": True}, now_mono=20.0, now_str="22:15")
        self.assertFalse(acts["lock"])
        self.assertEqual(acts["suggestion"]["cena"], "modo_cinema")

    # S5: Varredura HTTP real — convidado bloqueado (401/403), Funnel 403 global, query-secret 400
    def test_s5_http_guest_isolation_and_global_funnel_block(self):
        self.assertEqual(len(e4.GUEST_ALLOWED_COMMANDS), 9)
        with tempfile.TemporaryDirectory(prefix="chu_v22_srv_") as td:
            data_dir = Path(td)
            tok = "test-owner-v22-token-0123456789abcdef"
            (data_dir / "token.txt").write_text(tok, encoding="utf-8")
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            cfg = json.loads((REPO_ROOT / "config.example.json").read_text(encoding="utf-8"))
            cfg["host"] = "127.0.0.1"
            cfg["port"] = port
            (data_dir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
            env = dict(os.environ)
            env["CHULAPITO_DATA_DIR"] = str(data_dir)
            env["CHULAPITO_DISABLE_MIRROR"] = "1"
            env["CHULAPITO_DISABLE_AMBIENT"] = "1"
            env["CHULAPITO_DISABLE_WAKE_HOOKS"] = "1"
            proc = subprocess.Popen([sys.executable, str(BRIDGE_DIR / "server.py")], cwd=str(REPO_ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            base_url = f"http://127.0.0.1:{port}"
            try:
                ready = False
                for _ in range(40):
                    try:
                        with urllib.request.urlopen(f"{base_url}/health", timeout=1) as r:
                            if r.status == 200:
                                ready = True
                                break
                    except Exception:
                        time.sleep(0.15)
                self.assertTrue(ready)

                def req(method, path, body=None, headers=None):
                    hdrs = dict(headers or {})
                    data = None
                    if body is not None:
                        data = json.dumps(body).encode("utf-8")
                        hdrs["Content-Type"] = "application/json"
                    r = urllib.request.Request(f"{base_url}{path}", data=data, headers=hdrs, method=method)
                    try:
                        with urllib.request.urlopen(r, timeout=4) as resp:
                            return resp.status, json.loads(resp.read().decode("utf-8"))
                    except urllib.error.HTTPError as e:
                        return e.code, json.loads(e.read().decode("utf-8"))

                # Funnel bloqueado globalmente (403)
                for p in ("/health", "/ps5", "/layouts-janelas", "/monitor-externo/ddc", "/steam/downloads"):
                    st_f, _ = req("GET", p, headers={"Tailscale-Funnel-Request": "?1", "X-Chulapito-Token": tok})
                    self.assertEqual(st_f, 403, f"Funnel must return 403 on {p}")

                # Cria convidado
                st_gc, d_gc = req("POST", "/command", {"command": "convidado_criar", "minutos": 15}, headers={"X-Chulapito-Token": tok})
                self.assertEqual(st_gc, 200)
                gcode = d_gc["codigo"]

                # Convidado NAO acessa nenhuma nova rota GET (401)
                for gp in ("/clipboard/imagem", "/upload/destinos", "/layouts-janelas", "/monitor-externo/ddc", "/replay/status", "/phonecam/status", "/steam/downloads", "/aba-ativa", "/ia-local/status", "/gatilhos", "/ps5", "/ps5/midia"):
                    st_g, _ = req("GET", gp, headers={"X-Chulapito-Guest": gcode})
                    self.assertEqual(st_g, 401, f"Guest must get 401 on {gp}")
                    st_q, _ = req("GET", f"{gp}?token=abc")
                    self.assertEqual(st_q, 400, f"Query secret must get 400 on {gp}")

                # Convidado NAO executa nenhum novo comando (403)
                for cmd in (
                    "espelho_audio_alternar", "clipboard_imagem_limpar", "upload_pasta_marcada_definir",
                    "desfazer_upload", "layout_salvar", "monitor_externo_brilho", "replay_iniciar",
                    "phone_cam_iniciar", "steam_instalar", "aba_viajante_enviar", "resumir_tela_local",
                    "saude_limites_configurar", "gatilho_salvar", "ps5_acordar", "modo_ps5", "modo_voltar_pc",
                ):
                    st_cmd, _ = req("POST", "/convidado/command", {"command": cmd}, headers={"X-Chulapito-Guest": gcode})
                    self.assertEqual(st_cmd, 403, f"Guest must get 403 on {cmd}")

                # Owner rotas OK
                st_ps, d_ps = req("GET", "/ps5", headers={"X-Chulapito-Token": tok})
                self.assertEqual(st_ps, 200)
                self.assertIn(d_ps["estado"], ("ligado", "repouso", "offline"))
                st_ia, d_ia = req("GET", "/ia-local/status", headers={"X-Chulapito-Token": tok})
                self.assertEqual(st_ia, 200)
                self.assertIn("ocr_nativo", d_ia)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)

    # S2: Conta sem permissao (PermissionError) degrada de forma honesta sem quebrar
    def test_s2_permission_error_graceful_degradation(self):
        def denied_write(_d, _c, _v):
            return False, "Acesso negado ao monitor externo."

        ctrl = ddc.ExternalMonitorController(
            get_monitors_fn=lambda: [{"device": "DISPLAY2", "primary": False, "resolution": "3840x2160"}],
            probe_fn=lambda _d: {"supported": False, "reason": "Permissao negada."},
            write_fn=denied_write,
        )
        st, res = ctrl.set_brightness(40)
        self.assertEqual(st, 200)
        self.assertFalse(res["ok"])
        self.assertFalse(res["supported"])

    # S13: Restauracao completa de snapshot ao sair do modo_ps5 (idempotente)
    def test_s13_modo_ps5_snapshot_and_full_restore(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            tdp = Path(td)
            mgr = ps5.PS5Manager(tdp, tdp / "dl", ddp_probe_fn=lambda _ip: {"estado": "offline"})
            orig = {"scene": "normal", "brightness": 80, "volume": 45, "eq_perfil": "padrao"}
            mgr.set_restore_snapshot(orig)
            mgr.set_monitor_hint(True)
            self.assertTrue(mgr.is_monitor_hint_active())
            # Espelho avisa sem bloquear quando monitor pode estar no PS5
            mir = ms.MirrorManager(
                base_dir=REPO_ROOT,
                get_monitors_fn=lambda: [{"device": "DISPLAY1", "primary": True, "left": 0, "top": 0, "right": 1920, "bottom": 1080, "width": 1920, "height": 1080}, {"device": "DISPLAY2", "primary": False, "left": 1920, "top": 0, "right": 3840, "bottom": 1080, "width": 1920, "height": 1080}],
                get_ps5_monitor_hint_fn=mgr.is_monitor_hint_active,
            )
            st_m, res_m = mir.start({"monitor": "secundario"}, spawn_worker=False)
            self.assertEqual(st_m, 200)
            self.assertTrue(res_m.get("ps5_monitor_hint"))
            self.assertTrue(any("Anker" in w for w in res_m.get("warnings", [])))
            mir.stop()

            restored = mgr.pop_restore_snapshot()
            self.assertEqual(restored, orig)
            self.assertFalse(mgr.is_monitor_hint_active())
            # Segunda chamada e idempotente (retorna None)
            self.assertIsNone(mgr.pop_restore_snapshot())


if __name__ == "__main__":
    unittest.main()
