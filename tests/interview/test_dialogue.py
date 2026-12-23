import json
import threading
import unittest
from unittest.mock import Mock

from robin.interview.checkpoints import valid_snapshot
from robin.interview.dialogue import AI, POST, PREPARED, practice_turn, review_turn


class PracticeDialogueTests(unittest.TestCase):
    def setUp(self):
        self.job = {"role": "Engineer", "details": "The team meets in Tel Aviv twice a week."}
        self.question = {"text": "What would you check after a payment timeout?", "skill": "recovery",
                         "guide": "Check the original operation first."}
        self.model = Mock()
        self.model.lock = threading.Lock()
        self.data = {"answer": "I would check the ledger.", "phase": "main", "prompt": self.question["text"]}

    def model_reply(self, **fields):
        self.model.call.return_value = {"choices": [{"message": {"content": json.dumps(fields)}, "finish_reason": "stop"}]}

    def turn(self, answer, phase="main"):
        return practice_turn(self.model, self.job, self.question, {**self.data, "phase":phase, "answer":answer})

    def test_social_turn_and_welcome_leave_the_interview_question_open(self):
        self.model.call.return_value = {"choices":[{"message":{"content":"Take your time."}}]}
        for phase in ("hello", "main", "follow"):
            result = self.turn("I feel a little nervous today.", phase)
            self.assertEqual((result["move"], result["origin"]), ("explain", "Interview plan"))
        self.model.call.reset_mock()
        for ready in ("Hi, good morning.", "Hello everybody!", "Good afternoon Robin", "Hi Robin, I am ready.", "Yes.", "Let's get started.", "I'm ready to go.",
                      "Hello Robin, good to meet you. I am ready to begin."):
            self.assertEqual(self.turn(ready, "hello")["move"], "advance")
        self.model.call.assert_not_called()
        self.assertEqual(self.turn("I am not ready.", "hello")["move"], "explain")

    def test_work_location_and_a_product_named_remote_are_different_questions(self):
        from robin.interview.dialogue import job_question, is_question
        self.assertFalse(job_question("Can someone program the remote control?"))
        self.assertFalse(job_question("How did you connect to a remote database?"))
        self.assertFalse(job_question("How does the remote work?"))
        self.assertTrue(job_question("Can I be fully remote?"))
        self.assertTrue(job_question("Are remote days allowed?"))
        self.assertTrue(is_question("Can I repeat the test, right?"))
        self.assertTrue(job_question("Is the role fully remote?"))
        self.assertTrue(job_question("Do people work remotely?"))
        self.assertTrue(job_question("Hybrid or remote?"))
        self.assertFalse(is_question("We picked the plastic one, you know?"))

    def test_spoken_self_answers_keep_the_candidate_in_charge_of_the_story(self):
        self.model.filename = "spoken.gguf"
        self.model.process.poll.return_value = None
        self.model.call.return_value = {"choices":[{"message":{"content":"How did you check the results?"}}]}
        story = ("We spoke to twenty people who used the old design every day at work. "
                 "Each person tried two ways to find the key and open the same file. "
                 "We wrote down the time they needed and asked them which one they preferred. ")
        for exchange in ("Does it need a switch? Would it take longer? And we didn't really look into that.",
                         "Something like that, is that? I always found that easy."):
            result = practice_turn(self.model, self.job, self.question,
                                   {**self.data, "answer":story+exchange, "spoken":True})
            self.assertEqual(result["move"], "probe")
            self.assertNotIn("answerParts",result)
            self.assertIn(exchange, self.model.call.call_args.args[1]["messages"][-1]["content"])

    def test_recall_selects_the_relevant_statement_in_a_mixed_turn(self):
        from robin.interview.dialogue import recalled_words
        query = "What did I say earlier about how long a bank keeps the same request key?"
        history = [{"you":"A timeout tells me that our service did not get the reply."},
                   {"you":"I would check how long it keeps the same request key. Does that help?"}]
        self.assertEqual(recalled_words(query, history),
                         "You said, “I would check how long it keeps the same request key.”")
        history.insert(0, {"you":"I would leave the second case open and check the report."})
        self.assertEqual(recalled_words("Before I check the second case, what did I say about the key?", history),
                         "You said, “I would check how long it keeps the same request key.”")

    def test_recall_with_topic_before_request(self):
        from robin.interview.dialogue import recalled_words
        history = [{"you": "I wrote Python tools."}, {"you": "I read the old case again in the interview."}]
        for query in ("About Python, what did I say earlier?", "About Python, do you remember what I said?",
                      "About Python, what did I say earlier, please?", "About Python, what did I say earlier in the interview?",
                      "About Python, what did I say earlier, if you recall?"):
            self.assertEqual(recalled_words(query, history), "You said, “I wrote Python tools.”")
        for missing in ("About Python, what did I say about Rust?",
                        "About Rust, what did I say earlier in the interview?",
                        "About Python, what did I say about Rust earlier in the interview?"):
            self.assertIn("Which earlier answer", recalled_words(missing, history))
        voice = {**self.data, "answer":"before i finish about python what did i say earlier please", "history":history, "spoken":True}
        self.assertEqual(practice_turn(self.model, self.job, self.question, voice)["say"], "You said, “I wrote Python tools.”")
        self.assertEqual(recalled_words("Before I finish, about Python, what did I say earlier, please?", history),
                         "You said, “I wrote Python tools.”")

    def test_request_to_change_topics_is_not_a_correction(self):
        from robin.interview.dialogue import confirmed_feedback
        navigation = "I meant the next topic. I would like to move on to the next question now."
        self.assertEqual(self.turn(navigation, "follow")["answerBeforeRequest"], "")
        self.model.call.side_effect = OSError()
        answer = "I compared the short release with the full release."
        note = confirmed_feedback(self.model, self.question, [answer, "I meant the next topic."])
        self.assertIn(note["quote"], answer)
        self.assertNotIn("changed your answer", note["note"])
        self.assertIsNone(confirmed_feedback(self.model, self.question, [navigation]))

    def test_coaching_reads_a_backup_choice_and_an_observed_check(self):
        from robin.interview.dialogue import confirmed_feedback
        self.model.call.side_effect = OSError()
        option = "I would start with live lookup. I would keep the overnight file as a second check."
        checked = "I would write down what they actually do. Did they check that the bank record matched that order?"
        note = confirmed_feedback(self.model, {"skill":"choice","text":"Which would you choose?"}, [option])
        self.assertIn("second option", note["note"])
        self.assertNotIn("Name another option", note["note"])
        self.assertNotIn("Give a reason", note["note"])
        note = confirmed_feedback(self.model, {"skill":"result","text":"How would you check the handover?"}, [checked])
        self.assertIn("described a way to check", note["note"])
        self.assertIn("bank record", note["quote"])
        self.assertNotIn("Give a result", note["note"])
        mere_question = confirmed_feedback(self.model, {"skill":"result","text":"What happened?"}, ["Did they check that order?"])
        self.assertNotIn("described a way to check", mere_question["note"])

    def test_grounded_job_facts_and_unknowns_do_not_consume_an_answer(self):
        known = self.turn("How often does the team go to Tel Aviv?", "follow")
        self.assertEqual(known, {"move":"explain","say":self.job["details"],"origin":POST})
        office = self.turn("Before I talk about the timeline, how often does the team meet in the office?")
        self.assertEqual(office["say"], self.job["details"])
        missing = self.turn("Who manages on-call at this company?")
        self.assertEqual(missing["move"], "explain")
        self.assertIn("doesn't say", missing["say"])
        self.model.call.assert_not_called()

    def test_unclear_spoken_question_is_kept_when_the_model_is_down(self):
        self.model.call.side_effect = OSError()
        result = self.turn("i do not understand what you mean", "follow")
        self.assertEqual((result["move"], result["origin"]), ("explain", PREPARED))

    def test_timeout_fact_distinguishes_a_wrong_answer_from_its_correction(self):
        from robin.interview.dialogue import recovery_fact
        question = {"skill":"recovery", "text":"A payment has an unknown status after the connection drops."}
        for wrong in ("A timeout means it failed.", "I think no response proves it failed.", "a timeout means the payment fail"):
            self.assertIn("may have gone through", recovery_fact(question, wrong, False))
        for good in ("The timeout could mean it failed, but I would look it up first.", "A timeout does not mean it failed.", "I was wrong to think a timeout means it failed."):
            self.assertEqual("", recovery_fact(question, good, False))
        self.assertIn("may have gone through", recovery_fact(question, "Could they have been charged?", True))

    def test_generated_probe_uses_history_guide_and_the_whole_latest_answer(self):
        self.model.call.return_value = {"choices":[{"message":{"content":"How did the ledger help you rule out a second charge?"}}]}
        self.data.update(history=[{"robin":"Which record?", "you":"The bank ledger."}],
                         answer="I traced the order. " * 100 + "The bank confirmed it once.")
        reply = practice_turn(self.model, self.job, self.question, self.data)
        self.assertEqual(reply["origin"], AI)
        messages = self.model.call.call_args.args[1]["messages"]
        self.assertEqual(messages[-1]["content"], self.data["answer"])
        self.assertEqual(messages[2]["content"], self.data["history"][0]["you"])
        self.assertIn("outcome unknown", messages[0]["content"])
        self.assertEqual(self.turn("I would ask the client what they saw.")["move"], "probe")

    def test_wrong_followup_still_gets_a_correction(self):
        self.model.call.return_value = {"choices":[{"message":{"content":"How would you check the first request?"}}]}
        q = {"text":"A payment has an unknown status.", "skill":"recovery"}
        r = practice_turn(self.model,self.job,q,{**self.data,"phase":"follow","answer":"A timeout means it failed."})
        self.assertEqual(r["move"],"probe")
        self.assertIn("may have gone through",r["say"])

    def test_unknown_name_at_start_of_note_is_not_presented_as_a_fact(self):
        self.model_reply(quote="I timed the calls",note="Kubernetes reduced the waiting time.")
        result = review_turn(self.model,self.question,["I timed the calls."])
        self.assertNotIn("Kubernetes",result["note"])

    def test_report_replaces_an_invented_quote_with_feedback_on_the_saved_answer(self):
        from robin.interview.dialogue import confirmed_feedback
        self.model_reply(quote="I used a dashboard.", note="You built a dashboard.")
        q = {"skill":"choice","text":"Which approach would you choose?"}
        actual = "I chose live lookup because the customer needs a result now."
        result = confirmed_feedback(self.model,q,[actual,""])
        self.assertIn(result["quote"],actual)
        self.assertIn("reason",result["note"])
        self.assertIn("option",result["note"])
        self.assertNotIn("dashboard",str(result))
        self.assertIsNone(confirmed_feedback(self.model,q,["  "]))
        observed = confirmed_feedback(self.model, {"skill":"result","text":"What changed?"}, ["The errors stopped."])
        self.assertNotIn("number", observed["note"])

    def test_quote_must_appear_in_a_confirmed_answer(self):
        answers = ["I thought a timeout meant failure.", "Now I would check the original ID."]
        self.model_reply(quote="I asked for help.", note="Say what you checked.")
        self.assertIsNone(review_turn(self.model, self.question, answers))
        self.model_reply(quote="check the original ID", note="You corrected the assumption about the timeout. Try naming the record you would check.")
        proposal = self.model.call.return_value
        self.model.call.side_effect = [proposal, {"choices":[{"message":{"content":'"supported"'}}]}]
        self.assertIn("corrected", review_turn(self.model,self.question,answers)["note"])

    def test_note_about_the_speaker_is_replaced_by_feedback_to_the_candidate(self):
        answers = ["I would check the original ID."]
        self.model_reply(quote="check the original ID", note="The speaker clearly explained the check. They showed strong judgment.")
        note = review_turn(self.model, self.question, answers)
        self.assertTrue(note["note"].startswith("You "))
        self.assertNotIn("speaker", note["note"])
        self.assertEqual(self.model.call.call_count, 1)

    def test_revised_answer_keeps_the_later_words(self):
        q = {"text":"A payment has an unknown status.","skill":"recovery"}
        revised = "Sorry, I was wrong about the timeout. I would check the original charge."
        note = review_turn(self.model, q, ["A timeout means the payment failed.", revised])
        self.assertIn("check the original charge", note["quote"])
        self.assertIn("may have gone through", note["note"])
        self.model.call.assert_not_called()

    def test_long_middle_and_unsupported_claim(self):
        words = "I checked the record. " * 80 + "I saved fifteen minutes." + " I checked the order." * 80
        self.model_reply(quote="I saved fifteen minutes.",note="You saved $1 million.")
        note = review_turn(self.model, self.question, [words])
        material = json.loads(self.model.call.call_args.args[1]["messages"][1]["content"])
        self.assertIn("I saved fifteen minutes.", material["answers"][0])
        self.assertNotIn("million", note["note"])

    def test_new_and_old_checkpoint_formats(self):
        base = dict(index=0,phase="main",entries=[],baseline=[],background="",termsText="")
        self.assertTrue(valid_snapshot(base, 3))
        row = dict(index=0,phase="main",kind="explain",you="Do you mean the bank?",robin="Start with what the customer saw.",origin=AI)
        self.assertTrue(valid_snapshot(dict(base,exchanges=[row],pendingWords="I would check…"), 3))
        self.assertFalse(valid_snapshot(dict(base,exchanges=[dict(row,index=3)]), 3))
        self.assertTrue(valid_snapshot(dict(base,ownWordsText="Jest, Svelte"), 3))
        self.assertFalse(valid_snapshot(dict(base,ownWordsText="x" * 301), 3))
        self.assertFalse(valid_snapshot(dict(base,ownWordsText=["Jest"]), 3))
