import json
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from robin.figures import FIGURES
from robin.interview.group import group_people, mixed_questions, next_speaker, share_questions, who_and_style
from robin.interview.interviewer import reply_messages
from tests.practice_room import PracticeRoom

LOOKS = [FIGURES["woman"], FIGURES["man"]]


def people(voices=True):
    with patch("robin.interview.group.uses_kokoro", return_value=voices):
        return group_people(LOOKS[0], LOOKS)


class GroupTests(unittest.TestCase):
    def test_two_or_three_people_join(self):
        self.assertEqual([person["name"] for person in people()], ["Robin", "Daniel", "Emma"])
        self.assertEqual([person["name"] for person in people(voices=False)], ["Robin", "Daniel"])
        with patch("robin.interview.group.uses_kokoro", return_value=False):
            self.assertEqual([person["name"] for person in group_people(LOOKS[1], LOOKS)], ["Robin", "Sofia"])
            self.assertEqual(group_people(LOOKS[0], LOOKS[:1]), [])

    def test_everyone_asks_the_same_number_of_questions_in_turns(self):
        questions = [{"text": str(number), "skill": skill} for number, skill in enumerate(["result"] * 3 + ["ownership", "discovery", "choice"])]
        shared = share_questions(questions, people())
        self.assertEqual([question["person"] for question in shared], ["lead", "partner", "third"] * 2)
        self.assertEqual(sorted(question["text"] for question in shared), list("012345"))
        self.assertEqual(share_questions([], people()), [])

    def test_a_group_gets_new_questions_and_some_of_the_job(self):
        saved = [{"text": "Old " + skill, "skill": skill} for skill in ("result", "choice", "recovery", "discovery")] + [{"text": "Task", "exercise": "x"}]
        mixed = mixed_questions([{"text": "New", "skill": "result"}, {"text": "Old choice", "skill": "choice"}], saved)
        self.assertEqual([question["text"] for question in mixed], ["New", "Old choice", "Old recovery", "Old discovery", "Old result"])

    def test_another_person_asks_the_second_follow_up(self):
        question, keys = {"person": "partner"}, ["lead", "partner"]
        self.assertEqual(next_speaker(question, keys, "main", "probe"), "partner")
        self.assertEqual(next_speaker(question, keys, "follow", "probe"), "lead")
        self.assertEqual(next_speaker(question, [*keys, "third"], "follow", "probe"), "third")
        self.assertEqual(next_speaker(question, keys, "follow", "explain"), "partner")
        self.assertEqual(next_speaker(question, keys, "follow", "explain", extra=True), "lead")
        self.assertIsNone(next_speaker({}, keys, "follow", "probe"))
        self.assertIsNone(next_speaker(question, [], "follow", "probe"))

    def test_each_person_has_an_own_style_in_the_prompt(self):
        job, data = {"role": "Engineer"}, {"prompt": "Why?", "answer": "Because."}
        plain = reply_messages("probe", job, "Why?", "", data)[0]["content"]
        self.assertIn("You are Robin, a warm, professional interviewer in", plain)
        data["speakers"] = {"asks": who_and_style("partner", {"partner": "Daniel"}), "explains": None}
        group = reply_messages("probe", job, "Why?", "", data)[0]["content"]
        self.assertIn("You are Daniel, a direct senior engineer", group)
        self.assertIn("something important they left out: a number, a proof, or what could go wrong.", group)
        self.assertIn("left out: a reason, a number, their own part, a risk or how they checked it.", plain)
        self.assertIn("You are Robin", reply_messages("explain", job, "Why?", "", data)[0]["content"])


class GroupRoomTests(PracticeRoom):
    def setUp(self):
        super().setUp()
        self.app.jinja_env.globals["figures"] = lambda: LOOKS
        voices = patch("robin.interview.group.uses_kokoro", return_value=True)
        voices.start()
        self.addCleanup(voices.stop)
        page = BeautifulSoup(self.client.get(self.job).data, "html.parser")
        plan = page.select_one('#round-picker [name="plan"]')["value"]
        self.added = self.client.post(self.job + "/rounds", data={"token": self.token, "kind": "group", "title": "Group interview", "plan": plan})
        page = BeautifulSoup(self.client.get(self.job).data, "html.parser")
        self.room_url = next(item for item in page.select("#rounds > details") if "Group" in item.summary.text).a["href"]
        self.room = BeautifulSoup(self.client.get(self.room_url).data, "html.parser")

    def test_the_room_shows_the_people_and_their_questions(self):
        self.assertEqual(self.added.status_code, 303)
        self.assertEqual([tile["data-person"] for tile in self.room.select(".group-people li")], ["lead", "partner", "third"])
        group = json.loads(self.room.select_one("#group-data").string)
        self.assertEqual([bool(person["film"]) for person in group], [True, True, False])
        questions = json.loads(self.room.select_one("#question-data").string)
        self.assertEqual([question["person"] for question in questions], ["lead", "partner", "third"] * 2)

    def test_the_reply_names_the_person_who_says_it(self):
        base, query = self.room_url.split("?")
        data = {"plan": self.room.select_one("#room")["data-plan"], "index": 1, "phase": "main", "prompt": "Why?", "answer": "I built it."}
        with patch("robin.interview.room.practice_turn", return_value={"move": "probe", "say": "How many?", "origin": "x"}) as turn:
            reply = self.post(f"{base}/dialogue?{query}", {**data, "speakers": {"asks": ["a hacker", ""]}}).json
        self.assertEqual(reply["person"], "partner")
        self.assertIn("Daniel", turn.call_args[0][3]["speakers"]["asks"][0])

    def test_each_person_speaks_with_an_own_voice(self):
        with patch("robin.speech.voice.Speech.speak", return_value=b"sound") as speak, patch("robin.speech.speaking_avatar.render_face", return_value=b""):
            for person, voice in (("partner", "am_michael"), ("third", "bf_emma")):
                self.assertEqual(self.post("/room/speak", {"text": "Hello.", "person": person}).data, b"sound")
                self.assertEqual(speak.call_args[0][1], voice)
            self.post("/room/speak", {"text": "Hello.", "person": "nobody"})
            self.assertEqual(speak.call_args[0], ("Hello.",))

    def test_a_normal_room_has_no_group(self):
        room = BeautifulSoup(self.client.get(self.job + "/room").data, "html.parser")
        self.assertEqual(json.loads(room.select_one("#group-data").string), [])
        self.assertIsNone(room.select_one(".group-people"))
