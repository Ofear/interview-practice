from datetime import date
from unittest.mock import patch

from robin.jobs import research
from tests.practice_room import PracticeRoom

TODAY = date(2026, 12, 1)
LEAD = "https://www.fdehub.org/p/one-conversation"


class HiringLeadTests(PracticeRoom):
    def test_live_lead_uses_the_read_article_and_keeps_writer_questions_out(self):
        body = ("Head of FDE at Example\nA journalist asks: What do you love about your work?\n"
                "In the way we do interviews, coming from the decomposition style of interview, the case changes.")
        def read(company, role):
            return research.live_reports(company, role, TODAY)
        with patch("robin.jobs.research.discover_fde", return_value=[LEAD]), patch("robin.jobs.research.discover_web", return_value=([], 0)), \
             patch("robin.jobs.research.discover_dev", return_value=[]), patch("robin.jobs.research.read_article", return_value=("A talk", "2026-11-17", body)):
            found, errors = read("Example", "FDE")
            self.assertEqual((len(found), errors), (1, 0))
            self.assertEqual((found[0].kind, found[0].quote, found[0].origin), ("Hiring lead", "", "Found online"))
            self.assertFalse(read("Other", "FDE")[0])
            self.assertFalse(read("Example", "Designer")[0])
        self.assertTrue(research.supported_url(LEAD))

    def test_other_hiring_lead_comparison_and_journalist_prompts(self):
        body = "Director of FDE at Example\nDo you give a coding exercise?\nWe ask candidates to design a system."
        article = ("An interview", "2026-11-20", body)
        with patch("robin.jobs.research.read_article", return_value=article):
            report = research.report_from_article(LEAD, "Example", "FDE", TODAY)
            self.assertEqual((report.theme, report.quote), ("design", ""))
        with patch("robin.jobs.research.read_article", return_value=(*article[:2], body.replace("We ask", "We never ask"))):
            self.assertIsNone(research.report_from_article(LEAD, "Example", "FDE", TODAY))

    def test_denied_company_rounds_do_not_supply_questions(self):
        for line in ("Our interviews include no coding exercise.",
                     "We ask candidates to explain why we no longer run a coding exercise.",
                     "We ask candidates about teamwork instead of a coding exercise.",
                     "Our interviews include everything except a coding exercise.",
                     "We ask candidates to talk about their previous interviews, such as the system design round at another company."):
            self.assertIsNone(research.hiring_lead_report(LEAD, "A talk", "2026-11-17",
                "Head of FDE at Example\n" + line, "Example", "FDE"))
