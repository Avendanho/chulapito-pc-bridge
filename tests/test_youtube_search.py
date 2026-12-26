import json
import pathlib
import sys
import unittest
from unittest import mock

BRIDGE_DIR = pathlib.Path(__file__).resolve().parent.parent / "bridge"
sys.path.insert(0, str(BRIDGE_DIR))

import youtube_search


class YouTubeSearchTests(unittest.TestCase):
    def test_builds_direct_video_url_with_seconds(self):
        self.assertEqual(
            youtube_search.build_video_url("aqz-KE-bpKQ", 750),
            "https://www.youtube.com/watch?v=aqz-KE-bpKQ&t=750s",
        )

    def test_timestamp_replaces_old_time_and_preserves_other_parameters(self):
        url, applied = youtube_search.apply_youtube_timestamp(
            "https://youtu.be/aqz-KE-bpKQ?si=sample&t=12s&start=4",
            750,
        )
        self.assertTrue(applied)
        self.assertIn("si=sample", url)
        self.assertIn("t=750s", url)
        self.assertNotIn("start=", url)
        self.assertEqual(
            youtube_search.youtube_timestamp_seconds("https://www.youtube.com/watch?v=aqz-KE-bpKQ&t=12m30s"),
            750,
        )

    def test_rejects_non_youtube_links_and_invalid_video_ids(self):
        unchanged, applied = youtube_search.apply_youtube_timestamp(
            "https://evil.example/watch?v=aqz-KE-bpKQ",
            60,
        )
        self.assertFalse(applied)
        self.assertEqual(unchanged, "https://evil.example/watch?v=aqz-KE-bpKQ")
        with self.assertRaises(ValueError):
            youtube_search.build_video_url("not-a-video-id", 60)

    def test_resolves_best_video_by_title_and_channel(self):
        page_data = {
            "contents": [
                {
                    "videoRenderer": {
                        "videoId": "ZxYwVuTsRqP",
                        "title": {"runs": [{"text": "Big Buck Bunny"}]},
                        "ownerText": {"runs": [{"text": "Blender"}]},
                    }
                },
                {
                    "videoRenderer": {
                        "videoId": "aqz-KE-bpKQ",
                        "title": {"runs": [{"text": "Big Buck Bunny 4K"}]},
                        "ownerText": {"runs": [{"text": "Blender Studio"}]},
                    }
                },
            ]
        }
        page = "var ytInitialData = " + json.dumps(page_data) + ";</script>"
        with mock.patch.object(youtube_search, "_fetch_search_page", return_value=page):
            result, error = youtube_search.resolve_youtube_video("Big Buck Bunny", "Blender Studio")

        self.assertIsNone(error)
        self.assertEqual(result["video_id"], "aqz-KE-bpKQ")
        self.assertEqual(result["channel"], "Blender Studio")
        self.assertFalse(result["uncertain"])

    def test_marks_close_results_uncertain_and_returns_best_candidate(self):
        page_data = {
            "contents": [
                {
                    "videoRenderer": {
                        "videoId": "aqz-KE-bpKQ",
                        "title": {"simpleText": "Big Buck Bunny"},
                        "ownerText": {"simpleText": "Blender"},
                    }
                },
                {
                    "videoRenderer": {
                        "videoId": "ZxYwVuTsRqP",
                        "title": {"simpleText": "Big Buck Bunny HD"},
                        "ownerText": {"simpleText": "Blender"},
                    }
                },
            ]
        }
        page = "var ytInitialData = " + json.dumps(page_data) + ";</script>"
        with mock.patch.object(youtube_search, "_fetch_search_page", return_value=page):
            result, error = youtube_search.resolve_youtube_video("Big Buck Bunny", "Blender")

        self.assertIsNone(error)
        self.assertEqual(result["video_id"], "aqz-KE-bpKQ")
        self.assertTrue(result["uncertain"])

    def test_deduplicates_same_video_id_without_false_uncertainty(self):
        renderer = {
            "videoId": "aqz-KE-bpKQ",
            "title": {"simpleText": "Big Buck Bunny"},
            "ownerText": {"simpleText": "Blender"},
        }
        page = "var ytInitialData = " + json.dumps(
            {"contents": [{"videoRenderer": renderer}, {"videoRenderer": renderer}]}
        ) + ";</script>"
        with mock.patch.object(youtube_search, "_fetch_search_page", return_value=page):
            result, error = youtube_search.resolve_youtube_video("Big Buck Bunny", "Blender")

        self.assertIsNone(error)
        self.assertEqual(result["video_id"], "aqz-KE-bpKQ")
        self.assertFalse(result["uncertain"])

    def test_normalizes_portuguese_accents_when_matching(self):
        page_data = {
            "contents": [
                {
                    "videoRenderer": {
                        "videoId": "AbCdEfGhIjK",
                        "title": {"simpleText": "Outro Video Qualquer"},
                        "ownerText": {"simpleText": "Canal X"},
                    }
                },
                {
                    "videoRenderer": {
                        "videoId": "LmNoPqRsTuV",
                        "title": {"simpleText": "Episódio de Demonstração"},
                        "ownerText": {"simpleText": "Estúdio Exemplo"},
                    }
                },
            ]
        }
        page = "var ytInitialData = " + json.dumps(page_data) + ";</script>"
        with mock.patch.object(youtube_search, "_fetch_search_page", return_value=page):
            result, error = youtube_search.resolve_youtube_video("Episodio de Demonstracao", "Estudio Exemplo")

        self.assertIsNone(error)
        self.assertEqual(result["video_id"], "LmNoPqRsTuV")
        self.assertFalse(result["uncertain"])

    def test_returns_fallback_reason_when_search_has_no_video(self):
        with mock.patch.object(youtube_search, "_fetch_search_page", return_value="<html></html>"):
            result, error = youtube_search.resolve_youtube_video("Big Buck Bunny", "Blender")
        self.assertIsNone(result)
        self.assertEqual(error, "sem_resultados")

    def test_returns_fallback_reason_when_search_times_out(self):
        with mock.patch.object(youtube_search, "_fetch_search_page", side_effect=TimeoutError):
            result, error = youtube_search.resolve_youtube_video("Big Buck Bunny", "Blender")
        self.assertIsNone(result)
        self.assertEqual(error, "indisponivel")


if __name__ == "__main__":
    unittest.main()
