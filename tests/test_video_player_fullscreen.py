import importlib.util
import json
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
TEST_TOKEN = "ci-fs-test-token-not-real-00000000"


class VideoPlayerFullscreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_obj = tempfile.TemporaryDirectory(prefix="chulapito_fs_test_")
        cls.work_dir = pathlib.Path(cls.tmp_obj.name)
        cls.bridge_dir = cls.work_dir / "bridge"
        shutil.copytree(REPO_ROOT / "bridge", cls.bridge_dir)
        cfg = json.loads((REPO_ROOT / "config.example.json").read_text(encoding="utf-8"))
        cfg["host"] = "127.0.0.1"
        cfg["port"] = 0
        cfg["downloads_dir"] = str(cls.work_dir / "downloads_test")
        (cls.work_dir / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        (cls.work_dir / "token.txt").write_text(TEST_TOKEN, encoding="utf-8")

        cls._orig_sys_path = list(sys.path)
        cls._module_names = ("bridge_server_fs_test", "win_audio", "win_system", "bridge_features", "youtube_search")
        cls._orig_modules = {name: sys.modules.get(name) for name in cls._module_names}
        for name in cls._module_names:
            sys.modules.pop(name, None)

        sys.path.insert(0, str(cls.bridge_dir))
        spec = importlib.util.spec_from_file_location("bridge_server_fs_test", cls.bridge_dir / "server.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["bridge_server_fs_test"] = module
        spec.loader.exec_module(module)
        cls.bridge_server = module

    @classmethod
    def tearDownClass(cls):
        for name in cls._module_names:
            prev = cls._orig_modules.get(name)
            if prev is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prev
        sys.path[:] = cls._orig_sys_path
        cls.tmp_obj.cleanup()

    def test_requests_player_fullscreen_after_focusing_window(self):
        srv = self.bridge_server
        with (
            mock.patch.object(srv.time, "sleep"),
            mock.patch.object(srv.user32, "IsWindow", return_value=True),
            mock.patch.object(srv, "get_window_title", return_value="Big Buck Bunny - YouTube - Google Chrome"),
            mock.patch.object(srv, "focus_window_safely", return_value=True) as focus,
            mock.patch.object(srv, "send_virtual_key") as send_key,
        ):
            self.assertTrue(srv.request_video_player_fullscreen(123))

        focus.assert_called_once_with(123)
        send_key.assert_called_once_with(srv.VK_F)

    def test_does_not_send_shortcut_when_window_cannot_be_focused(self):
        srv = self.bridge_server
        with (
            mock.patch.object(srv.time, "sleep"),
            mock.patch.object(srv.user32, "IsWindow", return_value=True),
            mock.patch.object(srv, "get_window_title", return_value="Big Buck Bunny - YouTube - Google Chrome"),
            mock.patch.object(srv, "focus_window_safely", return_value=False),
            mock.patch.object(srv, "send_virtual_key") as send_key,
        ):
            self.assertFalse(srv.request_video_player_fullscreen(123))

        send_key.assert_not_called()


if __name__ == "__main__":
    unittest.main()
