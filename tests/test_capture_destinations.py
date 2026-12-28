"""Testes unitarios e de seguranca para destinos de captura (capturas, clipboard CF_DIB, celular, nota)."""

import pathlib
import struct
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "bridge"))

import screen_capture  # noqa: E402


class CaptureDestinationsTests(unittest.TestCase):
    def test_build_cf_dib_from_bgr24_odd_width_padding_and_row_flip(self):
        # 3x2 pixels: stride alinhado em 4 bytes = (9 + 3) & ~3 = 12 bytes/linha
        row_top = bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 0, 0])
        row_bot = bytes([11, 12, 13, 14, 15, 16, 17, 18, 19, 0, 0, 0])
        dib = screen_capture._build_cf_dib_from_bgr24(row_top + row_bot, 12, 3, 2)
        self.assertEqual(len(dib), 40 + 24)
        bi_size, w, h, planes, bpp, comp, img_sz = struct.unpack_from("<IiiHHII", dib, 0)
        self.assertEqual(bi_size, 40)
        self.assertEqual(w, 3)
        self.assertEqual(h, 2)  # bottom-up positivo universal
        self.assertEqual(planes, 1)
        self.assertEqual(bpp, 24)
        self.assertEqual(comp, 0)
        self.assertEqual(img_sz, 24)
        # Na ordem bottom-up, linha 0 do DIB deve ser row_bot e linha 1 deve ser row_top
        self.assertEqual(dib[40:52], row_bot)
        self.assertEqual(dib[52:64], row_top)

    def test_copy_dib_to_clipboard_handle_lifecycle(self):
        dib = b"\x00" * 64

        def _make_mocks(open_ok=True, set_ok=True):
            calls = []
            k32 = mock.MagicMock()
            k32.GlobalAlloc.return_value = 0x1234
            k32.GlobalLock.return_value = 0x5678
            k32.GlobalUnlock.return_value = 1
            k32.GlobalFree.side_effect = lambda h: calls.append(("GlobalFree", h))

            u32 = mock.MagicMock()
            u32.OpenClipboard.side_effect = lambda _h: (calls.append(("OpenClipboard", _h)), 1 if open_ok else 0)[1]
            u32.EmptyClipboard.return_value = 1
            u32.SetClipboardData.side_effect = lambda fmt, h: (calls.append(("SetClipboardData", fmt)), h if set_ok else 0)[1]
            u32.CloseClipboard.side_effect = lambda: calls.append(("CloseClipboard",))
            return k32, u32, calls

        # Sucesso: Windows assume posse -> GlobalFree NAO pode ser chamado
        k32, u32, calls = _make_mocks(open_ok=True, set_ok=True)
        with mock.patch.object(screen_capture.ctypes, "WinDLL", side_effect=[k32, u32]), \
             mock.patch.object(screen_capture.ctypes, "memmove"):
            screen_capture._copy_dib_to_clipboard(dib)
        self.assertNotIn(("GlobalFree", 0x1234), calls)
        self.assertIn(("CloseClipboard",), calls)

        # Falha em OpenClipboard: GlobalFree DEVE ser chamado e CloseClipboard NAO
        k32, u32, calls = _make_mocks(open_ok=False, set_ok=True)
        with mock.patch.object(screen_capture.ctypes, "WinDLL", side_effect=[k32, u32]), \
             mock.patch.object(screen_capture.ctypes, "memmove"), \
             mock.patch.object(screen_capture.time, "sleep"):
            with self.assertRaises(OSError):
                screen_capture._copy_dib_to_clipboard(dib)
        self.assertIn(("GlobalFree", 0x1234), calls)
        self.assertNotIn(("CloseClipboard",), calls)

        # Falha em SetClipboardData: GlobalFree E CloseClipboard DEVEM ser chamados
        k32, u32, calls = _make_mocks(open_ok=True, set_ok=False)
        with mock.patch.object(screen_capture.ctypes, "WinDLL", side_effect=[k32, u32]), \
             mock.patch.object(screen_capture.ctypes, "memmove"):
            with self.assertRaises(OSError):
                screen_capture._copy_dib_to_clipboard(dib)
        self.assertIn(("GlobalFree", 0x1234), calls)
        self.assertIn(("CloseClipboard",), calls)

    def test_validation_privacy_gate_and_note_confinement(self):
        with tempfile.TemporaryDirectory(prefix="chulapito_capdest_", ignore_cleanup_errors=True) as td:
            root = pathlib.Path(td)
            bridge_dir = root / "bridge_repo"
            dl_dir = root / "downloads"
            bridge_dir.mkdir()
            dl_dir.mkdir()
            mgr = screen_capture.ScreenCaptureManager(
                dl_dir / "Capturas",
                bridge_base_dir=bridge_dir,
                state_path=root / "index.json",
                notes_dir=dl_dir / "Notas",
            )
            mons = [{"primary": True, "rect": {"left": 0, "top": 0, "width": 100, "height": 100}}]

            # Validacao 400
            self.assertEqual(mgr.capture_screenshot(mons, destino="nuvem", confirmado=True)[0], 400)
            self.assertEqual(mgr.capture_screenshot(mons, destino="capturas", nota_texto="x", confirmado=True)[0], 400)
            self.assertEqual(mgr.capture_screenshot(mons, destino="nota", nota_texto="a" * 201, confirmado=True)[0], 400)
            self.assertEqual(mgr.capture_screenshot(mons, destino="nota", nota_texto="abc\x00def", confirmado=True)[0], 400)

            # Privacy gate 409 bloqueia TODOS os 4 destinos antes de capturar/gravar
            with mock.patch.object(mgr, "detect_sensitive_window", return_value={"sensitive": True, "app_label": "Banco", "category": "banco"}), \
                 mock.patch.object(screen_capture, "_capture_rect_dib") as cap_mock:
                for dest in ("capturas", "clipboard", "celular", "nota"):
                    st, resp = mgr.capture_screenshot(mons, target="principal", confirmado=False, destino=dest)
                    self.assertEqual(st, 409, f"Esperava 409 para destino={dest}")
                    self.assertTrue(resp.get("needs_confirmation"))
                    self.assertEqual(resp.get("destino"), dest)
                cap_mock.assert_not_called()

            # Confinamento da pasta de notas (rejeita dentro de bridge_base_dir)
            bad_mgr = screen_capture.ScreenCaptureManager(
                dl_dir / "Capturas",
                bridge_base_dir=bridge_dir,
                state_path=root / "index2.json",
                notes_dir=bridge_dir / "Notas",
            )
            with self.assertRaises(ValueError):
                bad_mgr._ensure_safe_notes_dir()

            # Sanitizacao de quebra de linha e ausencia de caminho absoluto na nota
            info = mgr._append_capture_note("print_test.png", "Monitor principal", 100, 100, "Linha 1\n## Injetado")
            nf = dl_dir / "Notas" / info["arquivo"]
            txt = nf.read_text(encoding="utf-8")
            self.assertIn("Linha 1 ## Injetado", txt)
            self.assertNotIn("\n## Injetado", txt)
            self.assertNotIn(str(dl_dir), txt)

    def test_gitignore_excludes_captures_and_notes(self):
        gi = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        for pat in ("Capturas/", "Notas/", "capturas-*.md", "print_*.png", "gravacao_*.mp4"):
            self.assertIn(pat, gi, f"Falta padrao {pat} no .gitignore")


if __name__ == "__main__":
    unittest.main()
