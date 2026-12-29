import unittest

from robin.coach.after_interview import practice_question, questions_from, questions_in_talk


class AfterInterviewTests(unittest.TestCase):
    def test_reads_one_question_from_each_line(self):
        self.assertEqual(questions_from("1. how do you test?\n- Why us?\n\n  \n* Why us?\nok"), ["How do you test?", "Why us?"])

    def test_a_talk_line_becomes_a_question_to_you(self):
        self.assertEqual(questions_in_talk("It went well. They asked me how I test my code. Then I left."),
                         ["In your interview they asked you how you test your code. What is your answer now?"])
        self.assertEqual(questions_in_talk("The recruiter asked about my last job, and they also asked why I'm leaving."),
                         ["In your interview they asked you about your last job, and they also asked why you're leaving. What is your answer now?"])

    def test_the_exact_words_of_a_question_are_kept(self):
        self.assertEqual(questions_in_talk("They asked me what is your biggest weakness?"),
                         ["In your interview they asked you what is your biggest weakness. What is your answer now?"])

    def test_real_ways_to_tell_it(self):
        for line, rest in (("The manager asked me how I test my code.", "how you test your code"), ("Last month they asked me how I test.", "how you test"),
                           ("They asked me how I would test my code?", "how you would test your code"), ("They asked me how Node.js works.", "how Node.js works")):
            self.assertEqual(questions_in_talk(line), [f"In your interview they asked you {rest}. What is your answer now?"], line)

    def test_other_lines_are_not_questions(self):
        for line in ("They asked for coffee.", "I asked them about the team.", "They were nice to me.", "What if they asked me why I left?", "Last year the recruiter asked me to call.",
                     "They asked me to wait in the lobby.", "My wife was sad. She asked about dinner.", "If they asked about money, I would say no."):
            self.assertEqual(questions_in_talk(line), [], line)

    def test_guesses_the_skill_and_gives_a_guide(self):
        for text, skill in (("Tell me about a time something broke.", "recovery"), ("Why did you choose Python?", "choice"),
                            ("How do you measure success?", "result"), ("How do you talk to a client?", "discovery"), ("Tell me about yourself.", "ownership")):
            question = practice_question(text)
            self.assertEqual((question["skill"], question["origin"]), (skill, "Asked in your interview"))
            self.assertTrue(question["guide"])


if __name__ == "__main__":
    unittest.main()
