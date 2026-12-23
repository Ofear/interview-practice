import io
import json
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from robin import language_model

LINE = "Tell me about a project you are proud of."


def chunk_names(wav):
    names, at = [], 12
    while at + 8 <= len(wav):
        size = int.from_bytes(wav[at + 4:at + 8], "little")
        names.append(wav[at:at + 4])
        at += 8 + size + size % 2
    return names


def rate_and_seconds(wav):
    with wave.open(io.BytesIO(wav)) as sound:
        return sound.getframerate(), sound.getnframes() / sound.getframerate()


class SpokenModelTests(unittest.TestCase):
    def test_new_model_is_used_when_its_file_exists(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"INTERVIEW_MODELS": folder}):
            os.environ.pop("INTERVIEW_SPOKEN_FILE", None)
            self.assertEqual(language_model.spoken_file(), "spoken.gguf")
            (Path(folder) / language_model.NEW_SPOKEN_FILE).write_bytes(b"")
            self.assertEqual(language_model.spoken_file(), language_model.NEW_SPOKEN_FILE)
            with patch.dict(os.environ, {"INTERVIEW_SPOKEN_FILE": "spoken.gguf"}):
                self.assertEqual(language_model.spoken_file(), "spoken.gguf")

    def start_command(self, filename):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"INTERVIEW_MODELS": folder}), \
                patch("robin.language_model.subprocess.Popen") as popen, patch.object(language_model.LocalCoach, "call"):
            (Path(folder) / filename).write_bytes(b"")
            popen.return_value.poll.return_value = None
            coach = language_model.LocalCoach(filename)
            coach.start()
            command = [str(part) for part in popen.call_args.args[0]]
            coach.process = None
            coach.close()
            return command

    def test_old_files_keep_the_chatml_format(self):
        command = self.start_command("spoken.gguf")
        self.assertIn("--no-jinja", command)
        self.assertNotIn("--reasoning", command)

    def test_new_files_use_their_own_format_without_thinking(self):
        command = self.start_command(language_model.NEW_SPOKEN_FILE)
        self.assertIn("--jinja", command)
        self.assertEqual(command[command.index("--reasoning") + 1], "off")
        self.assertEqual(json.loads(command[command.index("--chat-template-kwargs") + 1])["enable_thinking"], False)
