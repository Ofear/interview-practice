from unittest.mock import Mock

from robin.speech.live_words import LiveWords
from tests.practice_room import PracticeRoom


class LiveWordsTests(PracticeRoom):
    def test_live_words_order_and_cleanup(self):
        decoder = Mock()
        decoder.AcceptWaveform.return_value = False
        decoder.PartialResult.return_value = '{"partial":"hel"}'
        decoder.FinalResult.return_value = '{"text":"hello"}'
        stream = LiveWords(lambda: decoder, 30)
        self.assertEqual(stream.read("one", 0, b"aa", False), "hel")
        with self.assertRaises(ValueError): stream.read("one", 0, b"aa", False)
        self.assertEqual(stream.read("one", 1, b"", True), "hello")
        self.assertFalse(stream.active)
        with self.assertRaises(ValueError): stream.read("one", 2, b"", True)
        stream.read("one", 0, b"aa", False)
        stream.discard("one")
        self.assertFalse(stream.active)
