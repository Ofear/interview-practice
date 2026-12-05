import unittest
from unittest.mock import Mock, patch

from make_followup_videos import render


class StockBuildTests(unittest.TestCase):
    def run_render(self, replies, times):
        connection = Mock()
        connection.getresponse.side_effect = replies
        with patch("make_followup_videos.LocalConnection", return_value=connection), \
             patch("make_followup_videos.time.monotonic", side_effect=times), \
             patch("make_followup_videos.time.sleep") as sleep:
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
