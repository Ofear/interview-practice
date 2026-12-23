import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from robin import figures
from robin.app import create_app
from robin.employer.app import create_employer_app
from robin.speech.speaking_avatar import FIXED_CLIPS, WELCOME, render_face
from tests.sample_plans import use_sample_model

MAN_FOLDER = Path(figures.__file__).with_name("static") / figures.FIGURES["man"]["folder"]
HAS_CLIPS = all((MAN_FOLDER.parent / folder / "welcome.webm").is_file() for folder in ("kokoro", "man/kokoro"))
NEEDS_CLIPS = unittest.skipUnless(HAS_CLIPS, "Build the stock clips with face/tools/make_followup_videos.py")


class FigureTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name) / "jobs.sqlite3"
        self.app = create_app(self.database, web_enabled=False)
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.token = session["token"]
        ready = patch("robin.figures.is_ready", side_effect=lambda name, _folder: name in self.ready)
        ready.start()
        self.addCleanup(ready.stop)
        self.ready = ["woman", "man"]

    def choose(self, figure, page=""):
        return self.client.post("/figure", data={"token": self.token, "figure": figure, "page": page})

    def speak(self, text="A new line.", accept="audio/wav", figure=""):
        with patch("robin.speech.voice.Speech.speak", return_value=b"wav") as voice:
            reply = self.client.post("/room/speak?figure=" + figure, json={"text": text}, headers={"X-Room-Token": self.token, "Accept": accept})
        return reply, voice

    def test_the_woman_is_the_default_and_nothing_changes_for_her(self):
        self.assertIn(b"/static/robin/robin.webp", self.client.get("/").data)
        _, voice = self.speak()
        voice.assert_called_once_with("A new line.")

    def test_the_choice_changes_face_words_and_voice_on_all_pages(self):
        self.assertEqual(self.choose("man").headers["Location"], "/")
        home, talk = self.client.get("/").data, self.client.get("/talk").data
        self.assertIn(b"/static/robin/man/robin.webp", home)
        self.assertIn(b"or let him teach you", home)
        self.assertIn(b"/static/robin/man/speech.webm", talk)
        self.assertIn(b"His other words come from local AI", talk)
        self.assertIn(b"He keeps a few", talk)
        self.assertIn(b"/room/speak?figure=man", talk)
        _, voice = self.speak()
        voice.assert_called_once_with("A new line.", figures.voice_of("man"))
        self.choose("woman")
        self.assertIn(b"/static/robin/speech.webm", self.client.get("/talk").data)

    def test_the_man_is_offered_only_when_his_files_are_there(self):
        self.assertIn(b'value="man"', self.client.get("/").data)
        self.choose("man")
        self.ready = ["woman"]
        page = self.client.get("/").data
        self.assertNotIn(b'value="man"', page)
        self.assertIn(b"/static/robin/robin.webp", page)
        self.assertEqual(self.choose("man").status_code, 400)

    def test_a_wrong_choice_or_page_goes_nowhere_else(self):
        self.assertEqual(self.choose("robot").status_code, 400)
        self.assertEqual(self.client.post("/figure", data={"figure": "man"}).status_code, 403)
        self.assertEqual(self.choose("man", "/talk?job=12ab").headers["Location"], "/talk?job=12ab")
        self.assertEqual(self.choose("man", "/talk?").headers["Location"], "/talk")
        for page in ("https://example.com", "//example.com/talk", "/talk\\x", "/talk\nX: y", "/talking"):
            self.assertEqual(self.choose("man", page).headers["Location"], "/")

    @NEEDS_CLIPS
    def test_the_man_never_gets_the_woman_s_prepared_video(self):
        self.choose("man")
        clips = {}
        with patch("robin.speech.speaking_avatar.uses_kokoro", return_value=True):
            for figure in ("woman", "man"):
                clips[figure] = self.speak(WELCOME, "video/webm", figure)[0].data
        folder = Path(self.app.static_folder) / "robin"
        self.assertEqual(clips["woman"], (folder / "kokoro/welcome.webm").read_bytes())
        self.assertEqual(clips["man"], (folder / "man/kokoro/welcome.webm").read_bytes())

    def test_all_the_man_s_pictures_are_in_the_app(self):
        for name in figures.PICTURES:
            self.assertTrue((MAN_FOLDER / name).is_file(), name)

    @NEEDS_CLIPS
    def test_all_the_man_s_clips_are_in_the_app(self):
        for clip in FIXED_CLIPS.values():
            self.assertTrue((MAN_FOLDER / "kokoro" / clip).is_file(), clip)

    def test_an_open_call_keeps_its_look(self):
        self.choose("man")
        _, voice = self.speak(figure="woman")
        voice.assert_called_once_with("A new line.")
        self.choose("woman")
        _, voice = self.speak(figure="man")
        voice.assert_called_once_with("A new line.", figures.voice_of("man"))
        _, voice = self.speak(figure="robot")
        voice.assert_called_once_with("A new line.")

    def test_the_job_page_says_he(self):
        use_sample_model(self)
        job = self.client.post("/jobs", data={"company": "Acme", "role": "FDE", "details": "SQL", "entry": "a" * 32, "token": self.token}).location
        with closing(sqlite3.connect(self.database)) as data, data:
            pack = {**json.loads(data.execute("SELECT pack FROM jobs").fetchone()[0]), "online": True}
            data.execute("UPDATE jobs SET pack=?", (json.dumps(pack),))
        self.app.config["WEB_ENABLED"] = True
        self.assertIn(b"She will check the web", self.client.get(job).data)
        self.choose("man")
        self.assertIn(b"He will check the web", self.client.get(job).data)
        self.assertIn(b"/room/speak?figure=man", self.client.get(job + "/room").data)

    def test_the_employer_room_shows_the_woman(self):
        with tempfile.TemporaryDirectory() as folder:
            employer = create_employer_app(Path(folder) / "employer.sqlite3")
            self.assertEqual(employer.jinja_env.globals["robin"]()["name"], "woman")

    def test_a_face_service_without_the_man_gives_only_sound(self):
        with patch("robin.speech.speaking_avatar.LocalConnection") as factory:
            reply = factory.return_value.getresponse.return_value
            reply.status, reply.read.return_value = 200, b"video"
            for shown, result in ((None, b""), ("man", b"video")):
                reply.getheader.side_effect = lambda name, default=None, shown=shown: shown if name == "X-Robin-Figure" else "flashhead"
                self.assertEqual(render_face(b"wav", Mock(), face="flashhead", figure="man"), result)
            self.assertEqual(factory.return_value.request.call_args.args[3]["X-Robin-Figure"], "man")


class ReadyTests(unittest.TestCase):
    def test_the_man_needs_all_pictures_and_both_voices(self):
        with tempfile.TemporaryDirectory() as folder:
            pictures = Path(folder) / "robin/man"
            pictures.mkdir(parents=True)

            def ready(*voices):
                with patch("robin.figures.uses_kokoro", side_effect=lambda voice=None: (voice or "woman's voice") in voices):
                    self.assertTrue(figures.is_ready("woman", folder))
                    return figures.is_ready("man", folder)
            both = ("woman's voice", figures.voice_of("man"))
            for name in figures.PICTURES:
                self.assertFalse(ready(*both))
                (pictures / name).touch()
            self.assertTrue(ready(*both))
            self.assertFalse(ready(both[0]))
            self.assertFalse(ready(both[1]))
            with patch.dict("os.environ", INTERVIEW_MAN="0"):
                self.assertFalse(ready(*both))


if __name__ == "__main__":
    unittest.main()
