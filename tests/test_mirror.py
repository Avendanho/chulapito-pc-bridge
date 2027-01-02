"""Testes abrangentes do Espelho em tempo real (16 cenarios + seguranca + geometria + empacotamento)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BRIDGE_DIR = REPO_ROOT / "bridge"
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

import mirror_geometry as mg
import mirror_stream as ms
import mirror_system as msys
import onboarding
import version


MON_SINGLE = [
    {"device": "\\\\.\\DISPLAY1", "primary": True, "left": 0, "top": 0, "right": 1920, "bottom": 1080, "width": 1920, "height": 1080, "scale_pct": 125},
]
MON_DUAL_NEG = [
    {"device": "\\\\.\\DISPLAY1", "primary": True, "left": 0, "top": 0, "right": 1920, "bottom": 1080, "width": 1920, "height": 1080, "scale_pct": 125},
    {"device": "\\\\.\\DISPLAY2", "primary": False, "left": -2560, "top": -180, "right": 0, "bottom": 1260, "width": 2560, "height": 1440, "scale_pct": 100},
]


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
        self.mode = "olhar"

    def show(self, modo="olhar"):
        self.visible = True
        self.mode = modo
        return {"visible": True, "excluded_from_capture": True}

    def update_mode(self, modo):
        self.mode = modo

    def hide(self):
        self.visible = False

    def stop(self):
        self.visible = False

    def is_excluded(self):
        return True

    def get_hwnd(self):
        return 999999 if self.visible else None


class TestMirror16Scenarios(unittest.TestCase):
    def _make_manager(self, monitors=None, desktop_state=None, sunshine_running=False, scene="normal", clock=None, history=None, send_mouse=None, send_text=None, send_vk=None):
        clk = clock or FakeClock()
        hist = history if history is not None else []
        dstate = desktop_state or {"state": "default", "capturable": True, "message": ""}
        mgr = ms.MirrorManager(
            base_dir=REPO_ROOT,
            get_monitors_fn=lambda: monitors if monitors is not None else MON_DUAL_NEG,
            get_active_scene_fn=lambda: scene,
            is_sunshine_installed_fn=lambda: True,
            is_sunshine_running_fn=lambda: sunshine_running,
            desktop_state_fn=lambda: dstate,
            send_mouse_fn=send_mouse,
            send_unicode_text_fn=send_text,
            send_virtual_key_fn=send_vk,
            indicator_overlay=FakeOverlay(),
            history_fn=lambda ev, ok, msg: hist.append((ev, ok, msg)),
            clock_fn=clk,
        )
        return mgr, clk, hist

    # 1. Monitor unico
    def test_01_single_monitor_only(self):
        mgr, _, _ = self._make_manager(monitors=MON_SINGLE)
        pub = mgr.get_monitors_public()
        self.assertEqual(pub["disponiveis"], ["interno"])
        self.assertFalse(pub["tem_secundario"])
        st, res = mgr.start({"monitor": "secundario"}, spawn_worker=False)
        self.assertEqual(st, 400)
        st2, res2 = mgr.start({"monitor": "interno"}, spawn_worker=False)
        self.assertEqual(st2, 200)
        self.assertEqual(res2["modo"], "olhar")
        mgr.stop()

    # 2. Segundo monitor
    def test_02_secondary_monitor(self):
        mgr, _, _ = self._make_manager(monitors=MON_DUAL_NEG)
        st, res = mgr.start({"monitor": "secundario"}, spawn_worker=False)
        self.assertEqual(st, 200)
        self.assertEqual(res["capture_rect"]["left"], -2560)
        self.assertEqual(res["capture_rect"]["width"], 2560)
        self.assertEqual(res["capture_rect"]["height"], 1440)
        mgr.stop()

    # 3. Ambos os monitores lado a lado
    def test_03_both_monitors_virtual_bounds(self):
        geom, err = mg.resolve_mirror_geometry(MON_DUAL_NEG, "ambos")
        self.assertIsNone(err)
        self.assertEqual(geom.capture_rect.left, -2560)
        self.assertEqual(geom.capture_rect.right, 1920)
        self.assertEqual(geom.capture_rect.top, -180)
        self.assertEqual(geom.capture_rect.bottom, 1260)
        self.assertEqual(len(geom.active_monitors), 2)
        self.assertEqual(geom.active_monitors[0]["id"], "secundario")
        self.assertEqual(geom.active_monitors[1]["id"], "interno")

    # 4. Coordenadas negativas e DPI misto -> SendInput VIRTUALDESK
    def test_04_negative_coords_and_mixed_dpi_mapping(self):
        geom, _ = mg.resolve_mirror_geometry(MON_DUAL_NEG, "ambos")
        # Canto superior esquerdo (-2560, -180) -> (0, 0)
        px0, py0, dead0 = mg.normalized_to_physical_pixel(geom, 0.0, 0.0)
        self.assertEqual((px0, py0, dead0), (-2560, -180, False))
        ax0, ay0 = mg.physical_pixel_to_sendinput_abs(px0, py0, geom.virtual_screen)
        self.assertEqual((ax0, ay0), (0, 0))
        # Canto inferior direito da area morta (sob monitor primario 1080p) clampa para o monitor valido
        px1, py1, dead1 = mg.normalized_to_physical_pixel(geom, 0.99, 0.99, clamp_dead_zone=True)
        self.assertTrue(dead1)
        self.assertLessEqual(py1, 1079)
        self.assertGreaterEqual(px1, 0)
        # Rejeita NaN e fora de [0..1]
        ok, _, _ = mg.validate_mirror_input_payload("click", {"x": 1.2, "y": 0.5})
        self.assertFalse(ok)
        ok_nan, _, _ = mg.validate_mirror_input_payload("move", {"x": float("nan"), "y": 0.5})
        self.assertFalse(ok_nan)

    # 5. Clique simples e duplo com limites
    def test_05_click_double_and_bounds(self):
        events = []
        mgr, _, _ = self._make_manager(send_mouse=lambda *a: events.append(a))
        mgr.start({"monitor": "interno", "modo": "controlar"}, spawn_worker=False)
        st, r = mgr.handle_input("click", {"x": 0.5, "y": 0.5, "botao": "left", "duplo": True})
        self.assertEqual(st, 200)
        self.assertTrue(r["ok"])
        self.assertGreaterEqual(len(events), 4)
        st_bad, _ = mgr.handle_input("click", {"x": -0.1, "y": 0.5})
        self.assertEqual(st_bad, 400)
        mgr.stop()

    # 6. Clique direito, arrasto com soltura automatica e rolagem
    def test_06_right_click_drag_autorelease_and_scroll(self):
        events = []
        clk = FakeClock()
        mgr, _, _ = self._make_manager(clock=clk, send_mouse=lambda *a: events.append(a))
        mgr.start({"monitor": "interno", "modo": "controlar"}, spawn_worker=False)
        st_r, _ = mgr.handle_input("click", {"x": 0.3, "y": 0.4, "botao": "right", "duplo": False})
        self.assertEqual(st_r, 200)
        st_d1, _ = mgr.handle_input("drag", {"fase": "start", "botao": "left", "x": 0.2, "y": 0.2})
        self.assertEqual(st_d1, 200)
        self.assertIn("left", mgr.input_ctrl.held_buttons())
        # Watchdog de ociosidade (4s) solta o botao automaticamente
        clk.advance(5.0)
        mgr.input_ctrl.check_drag_watchdog()
        self.assertEqual(mgr.input_ctrl.held_buttons(), set())
        # Novo arrasto tambem eh solto no stop()
        mgr.handle_input("drag", {"fase": "start", "botao": "left", "x": 0.2, "y": 0.2})
        mgr.stop()
        self.assertEqual(mgr.input_ctrl.held_buttons(), set())
        # Rolagem fora do limite e rejeitada
        ok_sc, _, _ = mg.validate_mirror_input_payload("scroll", {"dy": 9999, "dx": 0})
        self.assertFalse(ok_sc)

    # 7. Teclado virtual com lista fechada de teclas seguras
    def test_07_virtual_keyboard_closed_allowlist(self):
        typed = []
        vks = []
        mgr, _, _ = self._make_manager(send_text=lambda t, press_enter=False: typed.append((t, press_enter)), send_vk=lambda v: vks.append(v))
        mgr.start({"monitor": "interno", "modo": "controlar"}, spawn_worker=False)
        st_t, _ = mgr.handle_input("text", {"texto": "ola mundo", "enviar_enter": True})
        self.assertEqual(st_t, 200)
        self.assertEqual(typed, [("ola mundo", True)])
        st_k, _ = mgr.handle_input("key", {"tecla": "enter"})
        self.assertEqual(st_k, 200)
        self.assertEqual(vks, [0x0D])
        # Bloqueia combinacoes perigosas
        for banned in ("alt_f4", "win_r", "ctrl_alt_del", "cmd", "powershell"):
            st_b, _ = mgr.handle_input("key", {"tecla": banned})
            self.assertEqual(st_b, 400)
        # Rejeita caracteres de controle no texto
        st_c, _ = mgr.handle_input("text", {"texto": "abc\x00def"})
        self.assertEqual(st_c, 400)
        mgr.stop()

    # 8. Modo Somente olhar bloqueia entrada no servidor com 403
    def test_08_view_only_blocks_input_403(self):
        mgr, _, _ = self._make_manager()
        st, res = mgr.start({"monitor": "interno"}, spawn_worker=False)
        self.assertEqual(st, 200)
        self.assertEqual(res["modo"], "olhar")
        for act, body in (
            ("move", {"x": 0.5, "y": 0.5}),
            ("click", {"x": 0.5, "y": 0.5}),
            ("text", {"texto": "teste"}),
            ("key", {"tecla": "enter"}),
        ):
            st_i, _ = mgr.handle_input(act, body)
            self.assertEqual(st_i, 403)
        mgr.stop()

    # 9. Encerramento limpo libera sessao, indicador e tickets
    def test_09_clean_stop_releases_resources(self):
        mgr, _, _ = self._make_manager()
        _, res = mgr.start({"monitor": "interno"}, spawn_worker=False)
        self.assertTrue(mgr.indicator.visible)
        ticket = res["stream_ticket"]
        mgr.stop(reason="manual")
        self.assertFalse(mgr.indicator.visible)
        self.assertFalse(mgr.get_status()["ativo"])
        _, ok, _ = mgr.consume_ticket(ticket)
        self.assertFalse(ok)

    # 10. Qualidade adaptativa com histerese
    def test_10_adaptive_quality_hysteresis(self):
        clk = FakeClock()
        aq = ms.AdaptiveQualityController("automatico", clock_fn=clk)
        self.assertEqual(aq.active_tier, "equilibrado")
        # Pico curto nao oscila
        self.assertFalse(aq.record_telemetry(rtt_ms=250, decode_queue=4))
        clk.advance(0.5)
        self.assertFalse(aq.record_telemetry(rtt_ms=250, decode_queue=4))
        # Apos 2s reduz bitrate, apos 4s desce tier
        clk.advance(2.0)
        self.assertTrue(aq.record_telemetry(rtt_ms=250, decode_queue=4))
        clk.advance(2.5)
        self.assertTrue(aq.record_telemetry(rtt_ms=250, decode_queue=4))
        self.assertEqual(aq.active_tier, "leve")
        # Recuperacao exige estabilidade >= 8s
        self.assertFalse(aq.record_telemetry(rtt_ms=20, decode_queue=0))
        clk.advance(8.5)
        self.assertTrue(aq.record_telemetry(rtt_ms=20, decode_queue=0))
        self.assertEqual(aq.active_tier, "equilibrado")

    # 11. Tela de bloqueio / UAC pausa entrada e reporta estado
    def test_11_lock_screen_uac_blocks_input(self):
        dstate = {"state": "locked", "capturable": False, "message": "Notebook bloqueado."}
        mgr, _, _ = self._make_manager(desktop_state=dstate)
        mgr.start({"monitor": "interno", "modo": "controlar"}, spawn_worker=False)
        st, res = mgr.handle_input("click", {"x": 0.5, "y": 0.5})
        self.assertEqual(st, 403)
        self.assertIn("bloqueado", res["error"].lower())
        mgr.stop()

    # 12. Convivencia com Sunshine / Moonlight
    def test_12_coexistence_with_sunshine(self):
        mgr, _, _ = self._make_manager(sunshine_running=True, scene="modo_jogo_celular")
        st, res = mgr.start({"monitor": "interno"}, spawn_worker=False)
        self.assertEqual(st, 409)
        self.assertTrue(res.get("needs_confirmation"))
        self.assertEqual(res.get("conflict"), "sunshine")
        st2, res2 = mgr.start({"monitor": "interno", "confirmar_sunshine": True}, spawn_worker=False)
        self.assertEqual(st2, 200)
        self.assertTrue(res2.get("warnings"))
        mgr.stop()

    # 13. Expiracao automatica da sessao (TTL)
    def test_13_session_ttl_expiry(self):
        clk = FakeClock()
        mgr, _, hist = self._make_manager(clock=clk)
        st, _ = mgr.start({"monitor": "interno", "minutos": 5}, spawn_worker=False)
        self.assertEqual(st, 200)
        st_bad_ttl, _ = mgr.start({"monitor": "interno", "minutos": 120}, spawn_worker=False)
        self.assertEqual(st_bad_ttl, 400)
        clk.advance(301)
        self.assertFalse(mgr.get_compact_state()["ativo"])
        self.assertTrue(any(ev == "espelho_parar" for ev, _, _ in hist))

    # 14. Ticket uso unico 60s + WebSocket helpers + privacidade historico
    def test_14_ticket_single_use_and_history_privacy(self):
        clk = FakeClock()
        mgr, _, hist = self._make_manager(clock=clk)
        _, res = mgr.start({"monitor": "interno", "modo": "controlar"}, spawn_worker=False)
        tk = res["stream_ticket"]
        st1, ok1, sid1 = mgr.consume_ticket(tk, res["session_id"])
        self.assertEqual(st1, 200)
        self.assertTrue(ok1)
        # Reuso negado
        st2, ok2, _ = mgr.consume_ticket(tk, res["session_id"])
        self.assertEqual(st2, 401)
        self.assertFalse(ok2)
        # Ticket expirado apos 60s
        _, tnew = mgr.issue_fresh_ticket()
        clk.advance(61)
        st3, ok3, _ = mgr.consume_ticket(tnew["stream_ticket"])
        self.assertEqual(st3, 401)
        self.assertFalse(ok3)
        # RFC 6455 Sec-WebSocket-Accept vetor oficial
        self.assertEqual(ms.ws_compute_accept("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
        # Historico contem apenas inicio/fim (sem texto ou coordenadas)
        mgr.handle_input("text", {"texto": "SEGREDO_PRIVADO_123"})
        mgr.stop()
        joined = json.dumps(hist)
        self.assertNotIn("SEGREDO_PRIVADO_123", joined)

    # 15. Regras estaticas de UI/SW/diagnostico (sem backdrop-filter/eval/emoji)
    def test_15_ui_sw_and_diagnostics_contract(self):
        sw = (REPO_ROOT / "web" / "sw.js").read_text(encoding="utf-8")
        self.assertIn("chulapito-shell-v28", sw)
        self.assertIn('"/espelho"', sw)
        panel = (REPO_ROOT / "web" / "painel.html").read_text(encoding="utf-8")
        self.assertIn('id="page-espelho"', panel)
        self.assertIn('id="mirror-tech-details"', panel)
        self.assertNotIn("backdrop-filter:", panel)
        self.assertNotIn("eval(", panel)
        self.assertNotIn("new Function(", panel)
        mgr, _, _ = self._make_manager()
        rep = onboarding.build_diagnostics_report(
            cfg={},
            token_path=REPO_ROOT / "missing.txt",
            token_loaded=False,
            panel_path=REPO_ROOT / "web" / "painel.html",
            port=8765,
            uptime_sec=60,
            version=version.read_version(REPO_ROOT),
            apps_probe_fn=lambda: {},
            ts_probe_fn=lambda port=8765: {"instalado": False, "estado": "sem_tailscale", "mensagem": "ok"},
            autostart_probe_fn=lambda: {"ativo": True, "detalhe": "ok"},
            mirror_diag_item=mgr.get_diagnostics_item(),
        )
        self.assertEqual(len(rep["itens"]), 7)
        self.assertEqual(rep["itens"][-1]["id"], "espelho")
        self.assertIn("abrir_espelho", onboarding.ALLOWED_DIAG_FIX_IDS)

    # 16. Isolamento real via HTTP + convidado + query secret 400 + Funnel 403
    def test_16_http_auth_guest_query_and_funnel_isolation(self):
        with tempfile.TemporaryDirectory(prefix="chu_mirror_srv_") as td:
            data_dir = Path(td)
            tok = "test-owner-mirror-token-0123456789abcdef"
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
            proc = subprocess.Popen(
                [sys.executable, str(BRIDGE_DIR / "server.py")],
                cwd=str(REPO_ROOT),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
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
                self.assertTrue(ready, "Servidor de teste nao subiu")

                def req(method, path, body=None, headers=None):
                    hdrs = dict(headers or {})
                    data = None
                    if body is not None:
                        data = json.dumps(body).encode("utf-8")
                        hdrs["Content-Type"] = "application/json"
                    r = urllib.request.Request(f"{base_url}{path}", data=data, headers=hdrs, method=method)
                    try:
                        with urllib.request.urlopen(r, timeout=3) as resp:
                            return resp.status, json.loads(resp.read().decode("utf-8"))
                    except urllib.error.HTTPError as e:
                        return e.code, json.loads(e.read().decode("utf-8"))

                # Sem token -> 401
                st, _ = req("GET", "/espelho/status")
                self.assertEqual(st, 401)
                # Query com token/ticket -> 400
                st_q1, _ = req("GET", "/espelho/status?token=abc")
                self.assertEqual(st_q1, 400)
                st_q2, _ = req("GET", "/espelho/ws?ticket=abc")
                self.assertEqual(st_q2, 400)
                # Funnel -> 403
                st_f, _ = req("GET", "/espelho/status", headers={"Tailscale-Funnel-Request": "?1", "X-Chulapito-Token": tok})
                self.assertEqual(st_f, 403)
                # Owner ok -> 200
                st_ok, d_ok = req("GET", "/espelho/status", headers={"X-Chulapito-Token": tok})
                self.assertEqual(st_ok, 200)
                self.assertFalse(d_ok["ativo"])
                # Diagnostico com 7 itens incluindo espelho
                st_dg, d_dg = req("GET", "/diagnostico", headers={"X-Chulapito-Token": tok})
                self.assertEqual(st_dg, 200)
                self.assertEqual(len(d_dg["itens"]), 7)
                self.assertEqual(d_dg["itens"][-1]["id"], "espelho")
                # Convidado nao acessa espelho -> 403
                st_gc, d_gc = req("POST", "/command", {"command": "convidado_criar", "minutos": 15}, headers={"X-Chulapito-Token": tok})
                self.assertEqual(st_gc, 200)
                gcode = d_gc["codigo"]
                st_gb, _ = req("POST", "/convidado/command", {"command": "espelho_iniciar"}, headers={"X-Chulapito-Guest": gcode})
                self.assertEqual(st_gb, 403)
                st_gs, _ = req("GET", "/espelho/status", headers={"X-Chulapito-Guest": gcode})
                self.assertEqual(st_gs, 401)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)


class TestMirrorFixesAndDiagnostics(unittest.TestCase):
    def test_u1_cm_header_contract_and_sps_pps_prepend(self):
        # Annex-B SPS (720p avc1.42C01F) + PPS + IDR
        sps = b"\x00\x00\x00\x01\x67\x42\xc0\x1f\x95\xa0\x14\x01"
        pps = b"\x00\x00\x00\x01\x68\xce\x3c\x80"
        idr_only = b"\x00\x00\x00\x01\x65\x88\x84\x00"
        s, p, cstr = ms.extract_sps_pps_from_annexb(sps + pps + idr_only)
        self.assertEqual(cstr, "avc1.42C01F")
        self.assertIsNotNone(s)
        self.assertIsNotNone(p)
        # Keyframe sem SPS/PPS recebe cache automaticamente antes do IDR
        fixed, _, _, _ = ms.ensure_sps_pps_on_keyframe(idr_only, s, p)
        self.assertTrue(fixed.startswith(sps + pps + idr_only))

        # 1080p SPS -> avc1.42C028
        sps_1080 = b"\x00\x00\x00\x01\x67\x42\xc0\x28\x95\xa0"
        _, _, c1080 = ms.extract_sps_pps_from_annexb(sps_1080)
        self.assertEqual(c1080, "avc1.42C028")

    def test_u2_auto_jpeg_fallback_and_stage_diagnostics(self):
        clk = FakeClock()
        mgr = ms.MirrorManager(
            base_dir=REPO_ROOT,
            get_monitors_fn=lambda: [{"device": "DISPLAY1", "primary": True, "left": 0, "top": 0, "right": 1920, "bottom": 1080, "width": 1920, "height": 1080}],
            clock_fn=clk,
        )
        st, res = mgr.start({"monitor": "interno"}, spawn_worker=False)
        self.assertEqual(st, 200)
        fb = mgr.switch_to_jpeg_fallback("erro_decodificacao")
        self.assertTrue(fb["ok"])
        self.assertEqual(fb["codec"], "jpeg")
        st_info = mgr.get_status()
        dg = st_info["diagnostico_etapas"]
        self.assertTrue(dg["fallback_ativo"])
        self.assertEqual(dg["codificacao"], "jpeg")
        # Zero vazamento de ticket/token no diagnostico
        joined = json.dumps(dg)
        self.assertNotIn(res["stream_ticket"], joined)
        mgr.record_telemetry(rtt_ms=24.0, decoded=12, dropped=1, ttff_ms=280.0, codec_used="jpeg")
        dg2 = mgr.get_status()["diagnostico_etapas"]
        self.assertEqual(dg2["quadros_decodificados_cliente"], 12)
        self.assertEqual(dg2["ttff_ms"], 280.0)
        mgr.stop()

    def test_u3_ws_fragmentation_and_prebuf_drain(self):
        class FakeSock:
            def __init__(self, data: bytes):
                self._buf = bytearray(data)
            def recv(self, n: int) -> bytes:
                out = bytes(self._buf[:n])
                del self._buf[:n]
                return out

        def make_masked(fin, op, pl):
            mk = b"\x01\x02\x03\x04"
            b0 = (0x80 if fin else 0x00) | op
            b1 = 0x80 | len(pl)
            return bytes([b0, b1]) + mk + bytes(pl[i] ^ mk[i & 3] for i in range(len(pl)))

        frag = make_masked(False, 0x1, b'{"type":"pi') + make_masked(True, 0x0, b'ng","t":1}')
        # Split across prebuf + socket
        pre = bytearray(frag[:7])
        op, data = ms.ws_read_frame(FakeSock(frag[7:]), max_len=256, prebuf=pre)
        self.assertEqual(op, 0x1)
        self.assertEqual(json.loads(data.decode("utf-8")), {"type": "ping", "t": 1})
        self.assertEqual(len(pre), 0)

    def test_u4_10x_cycles_no_leak_and_helper_no_captureblt(self):
        cs = (REPO_ROOT / "installer" / "ChulapitoMirrorHelper.cs").read_text(encoding="utf-8")
        self.assertNotIn("SRCCOPY | Native.CAPTUREBLT", cs)
        self.assertIn("ensureJpegEncoder()", cs)
        clk = FakeClock()
        mgr = ms.MirrorManager(
            base_dir=REPO_ROOT,
            get_monitors_fn=lambda: [{"device": "DISPLAY1", "primary": True, "left": 0, "top": 0, "right": 1920, "bottom": 1080, "width": 1920, "height": 1080}],
            clock_fn=clk,
        )
        for _ in range(10):
            s1, _ = mgr.start({"monitor": "interno"}, spawn_worker=False)
            self.assertEqual(s1, 200)
            s2, _ = mgr.stop()
            self.assertEqual(s2, 200)
            self.assertIsNone(mgr._helper_proc)
            self.assertFalse(mgr.get_status()["ativo"])

    def test_u5_extended_vks_and_key_commands_and_mirror_input_panel(self):
        import re
        from collections import Counter

        srv = (BRIDGE_DIR / "server.py").read_text(encoding="utf-8")
        m_ext = re.search(r"EXTENDED_VKS\s*=\s*frozenset\(\{([^}]+)\}\)", srv)
        self.assertIsNotNone(m_ext)
        ext_vals = {int(tok.strip(), 0) for tok in m_ext.group(1).split(",") if tok.strip()}
        for vk in (0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E):
            self.assertIn(vk, ext_vals)
        self.assertIn("hold_seconds=0.025", srv)
        self.assertIn("hold_seconds=0.03", srv)

        expected_keys = {
            "tecla_apagar": 8,
            "tecla_del": 46,
            "tecla_home": 36,
            "tecla_end": 35,
            "tecla_page_up": 33,
            "tecla_page_down": 34,
        }
        for cmd, vk in expected_keys.items():
            self.assertIn(cmd, onboarding.BUILTIN_SYSTEM_COMMANDS)
            self.assertEqual(onboarding.BUILTIN_SYSTEM_COMMANDS[cmd], {"action": "send_key", "vk": vk})

        panel = (REPO_ROOT / "web" / "painel.html").read_text(encoding="utf-8")
        self.assertIn('id="espelho-input-slot"', panel)
        self.assertIn('id="shared-input-bundle"', panel)
        self.assertIn("function mountInputControls(target)", panel)
        self.assertIn("const MIRROR_KEY_TO_CMD =", panel)
        self.assertIn('id="mirror-kbd-btn">', panel)
        self.assertNotIn('id="mirror-kbd-btn" disabled', panel)
        ids = re.findall(r'\bid="([^"]+)"', panel)
        dups = [k for k, v in Counter(ids).items() if v > 1]
        self.assertEqual(dups, [], f"Duplicate DOM IDs found: {dups}")


if __name__ == "__main__":
    unittest.main()
