import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from robin.app import create_app
from robin.speech.job_words import JobWordReader, clean_words, merge_terms, terms_for
from robin.speech.live_words import LiveWords
from tests.sample_plans import use_sample_model


class JobWordsTests(unittest.TestCase):
    def test_keep_free_speech_and_check_only_job_terms(self):
        self.assertEqual(merge_terms("i use my son at work", "I use Python at work.", ["Python"]), "i use Python at work")
        self.assertEqual(merge_terms("we read a sequel", "We read a SQL.", ["SQL"]), "we read a sequel")
        self.assertEqual(merge_terms("we test", "Python SQL we test", ["SQL", "Python"]), "we test")
        self.assertEqual(merge_terms("my son likes books", "My son likes books.", ["Python"]), "my son likes books")
        self.assertEqual(merge_terms("done", "Python SQL queue", ["SQL", "Python", "queue"]), "done")
        self.assertEqual(merge_terms("queue", "Queue.", ["queue"]), "queue")
        with tempfile.TemporaryDirectory() as path:
            self.assertEqual(JobWordReader(path).read(b"", "hello", ["Python"]), "hello")

    def test_job_spelling_does_not_recategorize_ordinary_words(self):
        self.assertEqual(merge_terms("we use new relics at work", "We use New Relic at work.", ["New Relic"]),
                         "we use New Relic at work")
        self.assertEqual(merge_terms("must i go away", "Must I Go away?", ["Go"]), "must i go away")
        self.assertEqual(merge_terms("you must tell us", "You must tell US.", ["US"]), "you must tell us")

    def test_ordinary_corrections_need_clear_unhinted_neighbours(self):
        self.assertEqual(merge_terms("my little fun she said", "my little son she said", ["Python"],
            lambda: ["my", "little", "son", "she", "said"]), "my little son she said")
        self.assertEqual(merge_terms("this our spring", "this are spring", ["Python"],
            lambda: ["this", None, "spring"]), "this our spring")

    def test_clear_independent_reading_can_restore_a_verb_and_the_sentence(self):
        from types import SimpleNamespace
        from robin.speech.job_words import clear_reading
        words = ["The", "tool", "took", "more", "time."]
        def part(confidence):
            return SimpleNamespace(text="The tool took more time.", words=[
                SimpleNamespace(word=w, probability=p) for w, p in zip(words, confidence)])
        audio = [part([.99, .99, .80, .99, .99])]
        self.assertEqual(clear_reading("the tool to more time", audio, ["Python"]), "The tool took more time.")
        self.assertIsNone(clear_reading("the tool to more time", [part([.99,.99,.3,.99,.99])], ["Python"]))
        self.assertIsNone(clear_reading("we need help with the bank", audio, ["Python"]))

    def test_clear_speech_keeps_job_terms_and_does_not_reverse_meaning(self):
        from types import SimpleNamespace
        from robin.speech.job_words import clear_reading
        def reading(line):
            return [SimpleNamespace(text=line, words=[SimpleNamespace(word=w, probability=.99) for w in line.split()])]
        self.assertIsNone(clear_reading("we use Python at work", reading("We use bison at work."), ["Python"]))
        self.assertIsNone(clear_reading("we did pay them", reading("We did not pay them."), ["Python"]))
        self.assertEqual(merge_terms("We use pie thorn for that.", "We use Python for that.", ["Python"]),
                         "We use Python for that.")
        self.assertEqual(merge_terms("Q.", "Queue.", ["queue"]), "queue")
        self.assertEqual(merge_terms("we use no q today", "we use queue today", ["queue"]), "we use no q today")
        self.assertEqual(merge_terms("we use Python at work", "we use Java at work", ["Python","Java"]), "we use Python at work")

    def test_protected_job_name_does_not_hide_a_clear_correction_elsewhere(self):
        from types import SimpleNamespace
        from robin.speech.job_words import clear_reading
        heard = "We use bison and check the call."
        part = SimpleNamespace(text=heard, words=[SimpleNamespace(word=w, probability=.98) for w in heard.split()])
        self.assertEqual(clear_reading("we use Python and check the coal", [part], ["Python"]),
                         "We use Python and check the call.")
        heard = "We use New relics and check the call."
        part = SimpleNamespace(text=heard, words=[SimpleNamespace(word=w, probability=.98) for w in heard.split()])
        self.assertEqual(clear_reading("we use New Relic and check the coal", [part], ["New Relic"]),
                         "We use New Relic and check the call.")

    def test_fluent_speech_restores_a_phrase_and_preserves_doubtful_negation(self):
        from types import SimpleNamespace
        from robin.speech.job_words import fluent_reading
        def part(line):
            return SimpleNamespace(text=line,avg_logprob=-.2,no_speech_prob=.01,
                words=[SimpleNamespace(word=w,probability=.98) for w in line.split()])
        self.assertEqual(fluent_reading("hi plan", [part("Hi, good morning.")], []), "Hi, good morning.")
        self.assertIsNone(fluent_reading("we did pay them", [part("We did not pay them.")], []))
        for old, new, terms in [
            ("we did not deploy and we did test", "We did deploy and we did not test.", []),
            ("I did not approve the plan but I approved the budget",
             "I did approve the plan but I did not approve the budget.", []),
            ("we use Python here and use Python there", "We use Python here and use bison there.", ["Python"]),
            ("we used a notebook", "We used SQL and a notebook.", ["SQL"]),
        ]:
            self.assertIsNone(fluent_reading(old,[part(new)],terms))
        self.assertEqual(fluent_reading(
            "we shipped the bill last month and we did not approve it",
            [part("We shipped the build last month and we did approve it.")], []),
            "We shipped the build last month and we did not approve it.")
        quiet = part("Thank you.")
        quiet.no_speech_prob = .9
        self.assertIsNone(fluent_reading("", [quiet], []))

    def test_welcome_requires_matching_audio_and_never_overrides_a_pause(self):
        import numpy as np
        reader = JobWordReader()
        reader.check_enabled = True
        reader.word_check = Mock()
        audio = np.ones(12000, dtype="float32")
        normal = "Hi, good long."
        reader.word_check.create_stream.return_value.result.text = "Hi, good morning."
        for line in ["Wait", "No", "Hold on", "Not yet", "Stop", "I can't"]:
            self.assertEqual(reader.check_welcome(audio, normal, line), normal)
        for line in ["Good, wait.", "Hi, good stop.", "Good luck.", "I feel good today.", "Not good now.", "Bye."]:
            self.assertEqual(reader.check_welcome(audio, line, ""), line)
        reader.word_check.decode_stream.assert_not_called()
        self.assertEqual(reader.check_welcome(audio, normal, "hi"), "Hi, good morning.")
        reader.word_check.create_stream.side_effect = [
            Mock(result=Mock(text="Good evening.")), Mock(result=Mock(text="Good morning."))]
        self.assertEqual(reader.check_welcome(audio, normal, "hi"), normal)

        reader.word_check.create_stream.side_effect = RuntimeError("unavailable")
        self.assertEqual(reader.check_welcome(audio, normal, "hi"), normal)

    def test_second_reader_changes_only_an_uncertain_word_between_shared_words(self):
        from types import SimpleNamespace
        from robin.speech.job_words import check_uncertain_words
        words = ["Look", "at", "a", "coat", "on", "the", "desk."]
        original = " ".join(words)
        heard = "Look at the coal on the desk."
        def check(confidence, terms):
            parts = [SimpleNamespace(words=[SimpleNamespace(word=w,probability=confidence if w=="coat" else .98)
                                             for w in words])]
            return check_uncertain_words(parts,original,heard,terms)
        self.assertEqual(check(.55,[]),"Look at a coal on the desk.")
        self.assertEqual(check(.99,[]),original)
        self.assertEqual(check(.55,["coat"]),original)
        denied = "I did not approve the sale"
        parts = [SimpleNamespace(words=[SimpleNamespace(word=w, probability=.6) for w in denied.split()])]
        self.assertEqual(check_uncertain_words(parts, denied, "I did not approach the sale", []), denied)

    def test_a_second_reading_only_changes_the_recorded_part_of_a_long_phrase(self):
        from types import SimpleNamespace
        from robin.speech.job_words import check_uncertain_words
        text = "please check the coat now and later please check the coat now"
        parts = [SimpleNamespace(words=[SimpleNamespace(word=w,probability=.55,start=i,end=i+.8)
                                        for i,w in enumerate(text.split())])]
        corrected = check_uncertain_words(parts,text,"please check the coal now",[],(7,12))
        self.assertEqual(corrected,"please check the coat now and later please check the coal now")

    @patch("robin.speech.job_words.pronunciation", side_effect=lambda w: {"conceal": "kənsˈiːl", "can see": "kæn sˈiː"}.get(w, ""))
    def test_split_word_needs_matching_context_and_low_confidence(self, pronunciation):
        from types import SimpleNamespace
        from robin.speech.job_words import check_uncertain_words
        text = "owner conceal a lot of requests"
        alternative = "owner can see the log of requests"
        words = [SimpleNamespace(word=w, probability=.95) for w in text.split()]
        parts = [SimpleNamespace(words=words)]
        self.assertEqual(check_uncertain_words(parts, text, alternative, []), text)
        words[1].probability = .43
        self.assertEqual(check_uncertain_words(parts, text, alternative, []), "owner can see a log of requests")
        for name in ("log", "conceal", "can see"):
            self.assertEqual(check_uncertain_words(parts, text, alternative, [name]), text)
        self.assertEqual(check_uncertain_words(parts, text, "owner can not the log of requests", []), text)

    def test_weak_neighbours_do_not_replace_a_clear_different_noun(self):
        from types import SimpleNamespace
        from robin.speech.job_words import check_uncertain_words
        for original, other in [("cache", "case"), ("manager", "man")]:
            text = f"I built a {original} for speed"
            words = [SimpleNamespace(word=w, probability=.4 if w in ("I", "a") else .97)
                     for w in text.split()]
            self.assertEqual(check_uncertain_words([SimpleNamespace(words=words)], text,
                                                   text.replace(original, other), []), text)

    def test_isolated_job_terms_need_an_independent_reading(self):
        from robin.speech.job_words import isolated_term
        terms = ["queue","server","SQL","Python"]
        self.assertEqual(isolated_term("Sabah.","Server",terms,"sober"),"server")
        self.assertEqual(isolated_term("Sequel.","SQL",terms,"sequel"),"Sequel.")
        self.assertEqual(isolated_term("My son.","Python",terms,"my son"),"My son.")
        self.assertEqual(isolated_term("Nothing.","Server",terms,"nothing"),"Nothing.")
        self.assertEqual(isolated_term("Save.","Server",terms,"save"),"Save.")
        with patch("robin.speech.job_words.pronunciation",side_effect=lambda w:"kjū" if w in ("q","queue") else w):
            self.assertEqual(isolated_term("Q.","Q",terms,"q"),"queue")
            self.assertEqual(isolated_term("Q.","Q",["Python"],"q"),"Q.")

    def test_a_job_hint_cannot_overwrite_two_matching_short_readings(self):
        from types import SimpleNamespace
        reader = JobWordReader()
        reader.fluent = reader.clear_speech = True
        reader.model = Mock()
        reader.check_enabled = True
        reader.word_check = Mock()
        reader.word_check.create_stream.return_value.result.text = "Python"
        for draft in ("my son", "coffee"):
            def part(text):
                return SimpleNamespace(text=text,avg_logprob=-.2,no_speech_prob=0,
                    words=[SimpleNamespace(word=w,probability=.95,start=0,end=.3) for w in text.split()])
            reader.model.transcribe.side_effect = [([part(draft)],None),([part("Python")],None)]
            with patch.object(reader,"ready",return_value=True):
                self.assertEqual(reader.read(b"\x10\x01"*16000,draft,["Python"]),draft)

    def test_an_article_changes_only_when_both_acoustic_readings_agree(self):
        from types import SimpleNamespace
        from robin.speech.job_words import check_uncertain_words
        text = "please open the log now"
        part = SimpleNamespace(words=[SimpleNamespace(word=w,probability=.6) for w in "please open a log now".split()])
        self.assertEqual(check_uncertain_words([part],text,"please open a log now",[]),"please open a log now")
        self.assertEqual(check_uncertain_words([part],text,"please open an inn now",[]),text)

    def test_missing_gpu_reader_and_feature_off_keep_the_old_models(self):
        with tempfile.TemporaryDirectory() as tmp, patch("robin.speech.job_words.model_dir", return_value=Path(tmp)):
            normal = Path(tmp)/"job-whisper-small-en"
            larger = Path(tmp)/"job-whisper-distil-en"
            normal.mkdir()
            larger.mkdir()
            for name in JobWordReader.files:
                (normal/name).touch()
            for name in JobWordReader.fluent_files:
                (larger/name).touch()
            with patch.dict("os.environ", {"INTERVIEW_FLUENT_SPEECH":"1","INTERVIEW_SPEECH_DEVICE":"auto",
                                           "INTERVIEW_CLEAR_SPEECH":"1"}):
                reader = JobWordReader()
                self.assertTrue(reader.fluent)
                self.assertTrue(reader.ready())
                translator, whisper = Mock(), Mock()
                translator.get_cuda_device_count.return_value = 0
                reader.check_enabled = True
                with patch.dict("sys.modules", {"ctranslate2":translator, "faster_whisper":whisper}):
                    reader.warm()
                self.assertEqual(reader.directory, normal)
                self.assertFalse(reader.check_enabled)
                self.assertIsNone(reader.word_check)
                self.assertEqual(whisper.WhisperModel.call_args.kwargs["device"], "cpu")
                whisper.WhisperModel.return_value.transcribe.assert_not_called()
            for settings in ({"INTERVIEW_FLUENT_SPEECH":"0"},{"INTERVIEW_SPEECH_DEVICE":"cpu"}):
                with patch.dict("os.environ",settings):
                    reader = JobWordReader()
                    self.assertFalse(reader.fluent)
                    self.assertEqual(reader.directory, normal)
                    self.assertEqual(reader.read(b"", "", []), "")

    def test_reader_started_before_first_setup_can_see_new_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch("robin.speech.job_words.model_dir", return_value=Path(tmp)):
            reader = JobWordReader()
            self.assertFalse(reader.ready())
            folder = Path(tmp)/"job-whisper-small-en"
            folder.mkdir()
            for name in reader.files:
                (folder/name).touch()
            self.assertTrue(reader.ready())

    def test_words_from_details_and_edits(self):
        terms = terms_for({"role":"Data lead", "details":"Use Python, C++, FastAPI, IFRS and reconciliations."})
        self.assertEqual(terms, ["Python", "C++", "IFRS", "FastAPI"])
        self.assertEqual(clean_words(["C#", "SQL", "SQL"]), ("C#", "SQL"))
        for bad in (["a"*41], ["a"]*17, ["a\nb"], "Python", [None]):
            with self.assertRaises(ValueError):
                clean_words(bad)

    def test_stream_uses_first_context_and_ordered_audio(self):
        decoder = Mock()
        decoder.AcceptWaveform.side_effect = [True, False]
        decoder.Result.return_value = '{"text":"my"}'
        decoder.FinalResult.return_value = '{"text":"son"}'
        reader = Mock(return_value="Python")
        live = LiveWords(lambda: decoder, 20)
        self.assertEqual(live.read("record", 0, b"aa", False, reader), "my")
        self.assertEqual(live.read("record", 1, b"bb", True), "Python")
        reader.assert_called_once_with(b"aabb", "my son")
        self.assertFalse(live.active)
        decoder.PartialResult.assert_not_called()

    def test_room_uses_saved_job_and_respects_edits_off_and_invalid_data(self):
        use_sample_model(self)
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(Path(directory)/"jobs.db", False)
            app.config["ANSWER_READER"] = False
            client = app.test_client()
            client.get("/")
            with client.session_transaction() as state:
                token = state["token"]
            job = client.post("/jobs", data={"company":"Example","role":"Engineer","details":"Use Python.",
                "entry":uuid4().hex,"token":token}).location
            with patch("robin.interview.room.JobWordReader.ready", return_value=True), patch("robin.interview.room.Speech.hear", return_value="draft"), \
                    patch("robin.interview.room.JobWordReader.read", return_value="words") as read:
                def hear(extra=None, path=job):
                    return client.post(path+"/room/hear", headers={"X-Room-Token":token, **(extra or {})},
                        content_type="application/octet-stream",data=b"aa")
                self.assertIn((job+"/room/hear").encode(), client.get(job+"/room").data)
                self.assertEqual(hear().json["text"], "words")
                read.assert_called_with(b"aa", "draft", ("Python",))
                self.assertEqual(hear({"X-Job-Words":json.dumps(["SQL"])}).status_code, 200)
                read.assert_called_with(b"aa", "draft", ("SQL",))
                self.assertEqual(hear({"X-Job-Words":"[]"}).status_code, 200)
                read.assert_called_with(b"aa", "draft", ())
                self.assertEqual(hear({"X-Job-Words":"not json"}).status_code, 400)
                self.assertEqual(hear(path="/jobs/missing").status_code, 404)
                app.config["JOB_WORDS_ENABLED"] = False
                read.reset_mock()
                self.assertEqual(hear().json["text"],"draft")
                read.assert_not_called()
