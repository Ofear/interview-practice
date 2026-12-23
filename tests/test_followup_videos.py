import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from face.tools.make_followup_videos import build_kokoro, render
from robin import figures
from robin.speech.speaking_avatar import FIXED_CLIPS


class StockBuildTests(unittest.TestCase):
    def run_render(self, replies, times):
        connection = Mock()
        connection.getresponse.side_effect = replies
        with patch("face.tools.make_followup_videos.LocalConnection", return_value=connection), \
             patch("face.tools.make_followup_videos.time.monotonic", side_effect=times), \
             patch("face.tools.make_followup_videos.time.sleep") as sleep:
            result = render(b"voice", True, "Hello")
        return result, connection, sleep

    def test_busy_worker_retries_the_same_line(self):
        busy = Mock(status=503)
        busy.getheader.return_value = "1"
        ok = Mock(status=200)
        video = bytes.fromhex("1a45dfa3")
        ok.read.return_value = video
        result, connection, sleep = self.run_render([busy, ok], [0, 1])
        self.assertEqual(result, video)
        sleep.assert_called_once_with(1)
        first, second = connection.request.call_args_list
        self.assertEqual(first, second)
        self.assertEqual(connection.close.call_count, 2)

    def test_failed_render_and_full_wait_stop_the_build(self):
        for header, now in [(None, 1), ("1", 90)]:
            with self.subTest(header=header, now=now):
                response = Mock(status=503)
                response.getheader.return_value = header
                with self.assertRaisesRegex(RuntimeError, "503"):
                    self.run_render([response], [0, now])

    def test_new_clips_go_where_the_app_looks_for_them(self):
        tools = "face.tools.make_followup_videos"
        for figure in figures.FIGURES.values():
            with tempfile.TemporaryDirectory() as folder, patch(f"{tools}.root", Path(folder)), patch(f"{tools}.Speech"), \
                    patch(f"{tools}.uses_kokoro", return_value=True), patch(f"{tools}.render", return_value=b"clip"), \
                    patch.dict("os.environ"), patch("builtins.print"):
                build_kokoro(figure["name"])
                app_folder = Path(folder) / "robin/static" / figure["folder"] / "kokoro"
                for clip in FIXED_CLIPS.values():
                    self.assertTrue((app_folder / clip).is_file(), clip)
