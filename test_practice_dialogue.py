import json
import threading
import unittest
from unittest.mock import Mock, patch

from practice_dialogue import AI, POST, PREPARED, practice_turn, review_turn
from checkpoints import valid_snapshot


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

    def test_voice_rephrase_writes_a_new_question_about_the_open_problem(self):
        self.model.filename = "spoken.gguf"
        self.model.process.poll.return_value = None
        self.model.call.return_value = {"choices":[{"message":{"content":"How would you check the first payment?"}}]}
        result = practice_turn(self.model, self.job, self.question,
                               {**self.data, "answer":"Could you ask that another way?", "waitMs":2400})
        self.assertEqual((result["move"], result["origin"]), ("explain", AI))
        self.assertEqual(self.model.call.call_count, 1)
        payload = self.model.call.call_args.args[1]
        self.assertEqual(payload["messages"][-1]["content"], self.data["prompt"])
        self.assertIn("grammar", payload)

    def test_spoken_explanation_uses_interviewer_notes_on_both_routes(self):
        self.model.filename = "spoken.gguf"
        self.model.process.poll.return_value = None
        line = "You can choose either customer for this exercise."
        for words, values in (
            ("Do you mean a new customer or an old customer?", [line]),
            ("Could we use a different customer?", ["explain", line])
        ):
            self.model.call.side_effect = [{"choices":[{"message":{"content":value}}]} for value in values]
            reply = practice_turn(self.model, self.job, self.question,
                                  {**self.data, "spoken": True, "answer": words})
            self.assertEqual(reply["say"], line)
            payload = self.model.call.call_args.args[1]
            self.assertIn(self.question["guide"], payload["messages"][0]["content"])
            self.assertIn('"You"', payload["grammar"])

    def test_unknown_exercise_detail_uses_only_the_scenario_in_the_spoken_reply(self):
        self.model.filename = "spoken.gguf"
        self.model.process.poll.return_value = None
        text = "You create a ticket. The reply never arrives. What do you do?"
        question = {"text":text, "skill":"recovery", "guide":"Check the original ticket."}
        for decision, asked in [("unknown", "Does the exercise say who can read the log?"),
                                ("unknown", "before i give my final answer does the exercise say who can read the log"),
                                ("known", "Does the exercise say whether we got a reply?")]:
            line = "The exercise only says the reply never arrived."
            self.model.call.side_effect = [{"choices":[{"message":{"content":value}}]} for value in [decision, line]]
            result = practice_turn(self.model, self.job, question, {**self.data, "spoken":True, "answer":asked})
            payload = self.model.call.call_args.args[1]
            self.assertEqual(result["say"], line)
            if decision == "unknown":
                self.assertEqual(payload["messages"][-1]["content"], "You create a ticket. The reply never arrives.")
                self.assertNotIn("read the log", str(payload))
            else:
                self.assertIn(text, payload["messages"][0]["content"])
                self.assertIn(asked, payload["messages"][-1]["content"])

    def test_candidate_asks_to_give_their_own_explanation(self):
        self.model.filename = "spoken.gguf"
        self.model.process.poll.return_value = None
        self.model.call.return_value = {"choices":[{"message":{"content":"Yes, please go ahead."}}]}
        data = {**self.data, "spoken":True, "answer":"Can I explain how I would check the two tickets?"}
        turn = practice_turn(self.model, self.job, self.question, data)
        self.assertEqual(turn["move"], "explain")
        self.assertIn("invite me to continue", self.model.call.call_args.args[1]["messages"][0]["content"])

    def test_social_turn_and_welcome_leave_the_interview_question_open(self):
        self.model.call.return_value = {"choices":[{"message":{"content":"Take your time."}}]}
        for phase in ("hello", "main", "follow"):
            result = self.turn("I feel a little nervous today.", phase)
            self.assertEqual((result["move"], result["origin"]), ("explain", AI))
        self.model.call.reset_mock()
        for ready in ("Hi, good morning.", "Hello everybody!", "Good afternoon Robin", "Hi Robin, I am ready.", "Yes.", "Let's get started.", "I'm ready to go.",
                      "Hello Robin, good to meet you. I am ready to begin."):
            self.assertEqual(self.turn(ready, "hello")["move"], "advance")
        self.model.call.assert_not_called()
        self.assertEqual(self.turn("I am not ready.", "hello")["move"], "explain")

    def test_unclear_spoken_greeting_asks_if_the_candidate_is_ready(self):
        self.model.call.return_value = {"choices":[{"message":{"content":"Are you ready to begin?"}}]}
        self.model.process.poll.return_value = None
        result = practice_turn(self.model, self.job, self.question, {**self.data,
            "phase":"hello","spoken":True,"answer":"All right, coats flown."})
        self.assertEqual(result["move"],"explain")
        messages = self.model.call.call_args.args[1]["messages"]
        self.assertIn("could not make out",messages[0]["content"])
        self.assertEqual(messages[-1]["role"], "user")

    def test_work_location_and_a_product_named_remote_are_different_questions(self):
        from practice_dialogue import job_question, is_question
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

    def test_live_failure_keeps_words_instead_of_a_prepared_reply(self):
        self.model.process.poll.return_value = None
        self.model.call.side_effect = OSError()
        for voice in ({"waitMs":2000},{"spoken":True}):
            with self.assertRaises(TimeoutError):
                practice_turn(self.model, self.job, self.question,
                              {**self.data, **voice, "answer":"Could you rephrase the question?"})

    def test_voice_reply_uses_one_time_limit_for_both_model_calls(self):
        self.model.filename = "spoken.gguf"
        self.model.process.poll.return_value = None
        data = {**self.data, "answer": "I would check the original order. " * 8,
                "phase": "follow", "waitMs": 1000}
        with patch("practice_dialogue.time.monotonic", return_value=10.0) as clock:
            def choose_probe(*args, **kwargs):
                clock.return_value = 11.1
                return {"choices": [{"message": {"content": "probe"}}]}

            self.model.call.side_effect = choose_probe
            with self.assertRaises(TimeoutError):
                practice_turn(self.model, self.job, self.question, data)
        self.model.call.assert_called_once()

    def test_live_probe_stays_with_the_answer_after_a_social_turn(self):
        self.model.filename = "spoken.gguf"
        self.model.process.poll.return_value = None
        self.model.call.return_value = {"choices":[{"message":{"content":"Which ledger entry would you check first?"}}]}
        data = {**self.data, "answer":("I would trace the payment through our ledger. " * 7).strip(),
                "history":[{"robin":"Take your time.","you":"Could you ask that another way?"}], "waitMs":2200}
        result = practice_turn(self.model,self.job,self.question,data)
        self.assertEqual(result["origin"],AI)
        messages = self.model.call.call_args.args[1]["messages"]
        last = json.loads(messages[-1]["content"])
        self.assertEqual(last,{"interview_question":data["prompt"],"candidate_answer":data["answer"]})
        self.assertNotIn("another way",json.dumps(messages))

    def test_social_clause_and_embedded_question_are_not_reviewed_as_requests(self):
        self.model.process.poll.return_value = None
        self.model.call.return_value = {"choices":[{"message":{"content":"Who could help check the order?"}}]}
        data = {**self.data,"spoken":True, "answer":"I would look at the time and check. who can safely look it up."}
        self.assertEqual(practice_turn(self.model,self.job,self.question,data)["move"], "probe")
        for answer, kept in (("I feel a little nervous today. Could you ask that another way?", []),
                             ("I checked one order. Could you ask that another way?", ["I checked one order."])):
            data["answer"] = answer
            self.assertEqual(practice_turn(self.model,self.job,self.question,data)["answerParts"], kept)

    def test_candidate_checklist_stays_with_the_answer(self):
        self.model.process.poll.return_value = None
        self.model.call.return_value = {"choices":[{"message":{"content":"Which record would you use?"}}]}
        checklist = "I would write down what they do. Did they find the order? Did they check its date?"
        data = {**self.data, "spoken": True, "answer": checklist}
        result = practice_turn(self.model, self.job, self.question, data)
        self.assertEqual(result["move"], "probe")
        self.assertNotIn("answerParts", result)
        data["answer"] = checklist + " Could you explain your question?"
        result = practice_turn(self.model, self.job, self.question, data)
        self.assertEqual(result["move"], "explain")
        self.assertIn("Did they find the order?", result["answerParts"])
        data["answer"] = "I start with a question I can test. Can an order still change after a timeout?"
        self.assertEqual(practice_turn(self.model, self.job, self.question, data)["move"], "probe")
        story = "I would trace the original request. " * 7
        data["answer"] = story + "Why tools still needs to deliver the receipt once? " + story
        self.assertEqual(practice_turn(self.model, self.job, self.question, data)["move"], "probe")
        data["answer"] = story + "How many receipts should we expect? " + story
        self.model_reply(move="explain", say="The exercise asks for one receipt per order.")
        self.assertEqual(practice_turn(self.model, self.job, self.question, data)["move"], "explain")

    def test_candidate_explains_their_own_measure(self):
        self.model.process.poll.return_value = None
        self.model.call.return_value = {"choices":[{"message":{"content":"Which payment records would you compare?"}}]}
        own_check = "I would watch a second number at the same time. Out of all valid payments, how many finished?"
        data = {**self.data, "spoken":True, "answer":own_check + " I would check those records daily."}
        self.assertEqual(practice_turn(self.model, self.job, self.question, data)["move"], "probe")
        data["answer"] = own_check + " Could you explain what you mean by valid?"
        reply = practice_turn(self.model, self.job, self.question, data)
        self.assertEqual(reply["move"], "explain")
        self.assertIn("Out of all valid payments, how many finished?", reply["answerParts"])

    def test_questions_quoted_in_a_project_story_keep_the_speaker_in_their_own_role(self):
        self.model.filename = "spoken.gguf"
        self.model.process.poll.return_value = None
        question = {"text":"How did you choose the controls?", "guide":"Ask about testing.", "skill":"discovery"}
        answer = ("Would people pay extra for that screen? We asked customers at the shop. "
                  "We showed each person two sample products and let them use both. "
                  "Some people wanted a bigger display so they could read it easily. "
                  "Others wanted to keep the price down and told us it was fine.")
        self.model.call.side_effect = [{"choices":[{"message":{"content":word}}]}
                                      for word in ("story","How did you test the display?")]
        turn = practice_turn(self.model, self.job, question, {**self.data,"prompt":question["text"],
                             "answer":answer, "spoken":True})
        self.assertEqual(turn["move"],"probe")
        self.assertNotIn("answerParts",turn)
        self.assertIn(answer,json.loads(self.model.call.call_args.args[1]["messages"][-1]["content"]).values())

    def test_survey_quotes_end_where_the_candidate_asks_for_help(self):
        self.model.filename = "spoken.gguf"
        self.model.process.poll.return_value = None
        self.model.call.return_value = {"choices":[{"message":{"content":"What did you learn?"}}]}
        story = ("We took two models to six shops and showed them to people who had time to try both. "
                 "We let the customers choose a screen size. We asked the same thing every time so we could "
                 "compare their replies across the two models and the six shops. ")
        for quote in ("We asked the following question. Would you pay extra for the larger screen?",
                      "Our last survey question was this. Would you pay extra for this display?",
                      "Is your team remote? We asked everyone that question about their team."):
            self.assertEqual(practice_turn(self.model,self.job,self.question,{**self.data,
                             "answer":story+quote,"spoken":True})["move"],"probe")
        for request in ("Should I focus on the price for my answer?", "Could I use an example instead?"):
            self.model.call.side_effect = [{"choices":[{"message":{"content":r}}]} for r in ("explain","You can use an example.")]
            answer = story + "We asked those questions in each session. " + request + " I can talk about the time too."
            result = practice_turn(self.model,self.job,self.question,{**self.data,"answer":answer,"spoken":True})
            self.assertEqual(result["move"],"explain")
            self.assertNotIn(request,result["answerParts"])

    def test_long_spoken_fragments_and_a_quoted_customer_do_not_ask_robin_for_help(self):
        self.model.filename = "spoken.gguf"
        self.model.process.poll.return_value = None
        self.model.call.return_value = {"choices":[{"message":{"content":"How did you test that choice?"}}]}
        story = ("We tried both choices with the same people and asked them to tell us which one "
                 "they found easier to use when the light in the room was low. ")
        for fragment in ("Which basically has two contacts so that the button on the front and the chip inside can "
                         "send the right message to the screen without adding another wire to the part of the case "
                         "that holds the battery.",
                         "Taking it to a shop and saying, look, my remote is broken, what should I do?"):
            data = {**self.data,"answer":fragment+" "+story*2,"spoken":True}
            self.assertEqual(practice_turn(self.model,self.job,self.question,data)["move"],"probe")
        reason=(" because the two examples show different costs for the screen and the battery and "
                "I want to use the right figure before choosing one of the options")*2
        for direct in ("How would you like me to explain the difference", "Which of the two designs meets the price limit",
                       "Which deadline applies to the first design review in your example", "What salary range applies to this role"):
            self.model.call.side_effect=[{"choices":[{"message":{"content":word}}]} for word in
                                         (["You can explain the difference."] if "explain" in direct or "example" in direct
                                          else ["explain","You can use the figures in the brief."])]
            result=practice_turn(self.model,self.job,self.question,{**self.data,"answer":direct+reason,"spoken":True})
            self.assertEqual(result["move"],"explain")

    def test_explicit_request_to_move_on_keeps_only_the_answer_for_feedback(self):
        answer = "I checked the bank event."
        self.assertEqual(self.turn(answer + " I would like to move on to the next topic now."),
                         {"move":"advance", "say":"", "origin":"Your request", "answerBeforeRequest":answer})
        self.assertEqual(self.turn(answer + " I would like to move on to the next topic. now.")["answerBeforeRequest"], answer)
        self.assertEqual(self.turn(answer + " Can we move on? to the next question.")["answerBeforeRequest"], answer)
        self.assertEqual(self.turn("Can we skip this question?", "follow")["answerBeforeRequest"], "")
        self.model.call.assert_not_called()
        self.model_reply(move="probe", say="Which rows would you keep?")
        self.assertNotIn("answerBeforeRequest", self.turn("I would skip the empty rows."))

    def test_recall_selects_the_relevant_statement_in_a_mixed_turn(self):
        from practice_dialogue import recalled_words
        query = "What did I say earlier about how long a bank keeps the same request key?"
        history = [{"you":"A timeout tells me that our service did not get the reply."},
                   {"you":"I would check how long it keeps the same request key. Does that help?"}]
        self.assertEqual(recalled_words(query, history),
                         "You said, “I would check how long it keeps the same request key.”")
        history.insert(0, {"you":"I would leave the second case open and check the report."})
        self.assertEqual(recalled_words("Before I check the second case, what did I say about the key?", history),
                         "You said, “I would check how long it keeps the same request key.”")

    def test_recall_with_topic_before_request(self):
        from practice_dialogue import recalled_words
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
        from practice_dialogue import confirmed_feedback
        navigation = "I meant the next topic. I would like to move on to the next question now."
        self.assertEqual(self.turn(navigation, "follow")["answerBeforeRequest"], "")
        self.model.call.side_effect = OSError()
        answer = "I compared the short release with the full release."
        note = confirmed_feedback(self.model, self.question, [answer, "I meant the next topic."])
        self.assertIn(note["quote"], answer)
        self.assertNotIn("changed your answer", note["note"])
        self.assertIsNone(confirmed_feedback(self.model, self.question, [navigation]))

    def test_coaching_reads_a_backup_choice_and_an_observed_check(self):
        from practice_dialogue import confirmed_feedback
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
        from practice_dialogue import recovery_fact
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

    def test_complete_answer_can_move_on_without_an_extra_question(self):
        self.model_reply(move="advance",say="You included a side-effect check.")
        data = {**self.data, "answer":"I would compare duplicate counts before and after, and also track successful orders."}
        answer = practice_turn(self.model, self.job, {"text":"How would you check the result?", "skill":"result"}, data)
        self.assertEqual((answer["move"],answer["origin"]), ("advance",AI))

    def test_spoken_followup_keeps_a_proposed_action_in_the_future(self):
        from practice_dialogue import probe_grammar, PROBE_GRAMMAR
        self.assertIn("What would you ", probe_grammar("I'd ask the support lead to show one order."))
        self.assertEqual(probe_grammar("I checked the payment yesterday."), PROBE_GRAMMAR)
        grammar = probe_grammar("I would try again with a new charge.", fact="The bank may have processed it.")
        self.assertIn('"the original "', grammar)

    def test_one_word_job_answer_gets_a_followup_and_thanks_stays_social(self):
        self.model.filename = "spoken.gguf"
        self.model.process.poll.return_value = None
        self.model.call.return_value = {"choices":[{"message":{"content":"What did you build with Python?"}}]}
        question = {"text":"What did you build with Python?", "skill":"ownership"}
        for words, expected in [("Python.","probe"), ("Thanks.","explain")]:
            with patch("practice_dialogue.social_intent", side_effect=AssertionError("unneeded classification")):
                turn = practice_turn(self.model, self.job, question,
                                     {**self.data, "prompt":question["text"], "spoken":True, "answer":words})
            self.assertEqual(turn["move"], expected)

    def test_report_replaces_an_invented_quote_with_feedback_on_the_saved_answer(self):
        from practice_dialogue import confirmed_feedback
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
        self.model_reply(quote="check the original ID", note="You corrected the assumption about the timeout.")
        proposal = self.model.call.return_value
        self.model.call.side_effect = [proposal, {"choices":[{"message":{"content":'"supported"'}}]}]
        self.assertIn("corrected", review_turn(self.model,self.question,answers)["note"])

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

    def test_narratives_and_unpunctuated_questions(self):
        from practice_dialogue import is_question
        for words in ("When I started, I checked the ledger.", "Sorry, I was wrong. I checked the ID."):
            self.assertFalse(is_question(words))
        self.assertTrue(is_question("does the bank retry it for us"))
        self.model.call.side_effect = OSError()
        turn = self.turn("I checked the order. Does the bank retry it for us?", "follow")
        self.assertEqual((turn["move"],turn["answerParts"]), ("explain",["I checked the order."]))
        reverse = self.turn("Does the bank retry it for us? I checked the order.", "follow")
        self.assertEqual(reverse["answerParts"], ["I checked the order."])
        self.assertFalse(is_question("When I saw the second charge, I called support."))

    def test_new_and_old_checkpoint_formats(self):
        base = dict(index=0,phase="main",entries=[],baseline=[],background="",termsText="")
        self.assertTrue(valid_snapshot(base, 3))
        row = dict(index=0,phase="main",kind="explain",you="Do you mean the bank?",robin="Start with what the customer saw.",origin=AI)
        self.assertTrue(valid_snapshot(dict(base,exchanges=[row],pendingWords="I would check…"), 3))
        self.assertFalse(valid_snapshot(dict(base,exchanges=[dict(row,index=3)]), 3))
