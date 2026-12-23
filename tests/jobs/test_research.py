import json
import unittest
from datetime import date
from unittest.mock import patch

import requests

from robin.jobs import research as r
from tests.sample_plans import use_sample_model

TODAY = date(2026, 12, 1)
URL = "https://dev.to/writer/acme-interview"
ARTICLE = ("Acme Software Engineer Interview Experience", "2026-11-17",
           'I interviewed with the team. I was asked: “How would you test a payment system?” We had a coding round.')

CHECKED = json.dumps([
    {"company": "Acme", "role": "Forward Deployed Engineer", "place": "Global team",
     "title": "Acme hiring lead interview", "url": "https://example.com/lead", "published": "2026-11-17",
     "kind": "Hiring lead", "theme": "changing_case", "note": "The hiring lead describes a case."},
    {"company": "Acme", "role": "Forward Deployed Engineer", "place": "Berlin, Germany",
     "title": "Acme candidate report", "url": "https://example.com/candidate", "published": "2026-11-25",
     "kind": "Candidate report", "theme": "project", "note": "One candidate described a sample project."},
])


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.writer = use_sample_model(self)

    def read(self, article=ARTICLE, company="Acme", role="Software Engineer"):
        with patch.object(r, "read_article", return_value=article):
            return r.report_from_article(URL, company, role, TODAY)

    def test_short_verbatim_question_and_report_based_practice(self):
        report = self.read()
        with patch.object(r, "live_reports", return_value=([report, report], 0)):
            pack = r.build_pack("Acme", "Software Engineer", "Python", True, TODAY)
        self.assertEqual(len(pack["reports"]), 1)
        sourced = [(q["text"], q["origin"], q["source"]) for q in pack["questions"] if q["source"]]
        self.assertEqual(sourced, [
            ("How would you test a payment system?", "Reported question", URL),
            ("Two teams have different goals. How would you code a Python check for two equal payment IDs?", "AI practice from a report", URL),
        ])
        work = self.writer.call_args_list[1].args[1]
        self.assertEqual(work["kind"], "work")
        self.assertEqual(work["evidence"]["first"]["quote"], report.quote)
        self.assertIn("coding", work["evidence"]["first"]["note"])
        self.assertTrue(any("Python" in q["text"] for q in pack["questions"] if not q["source"]))

    def test_old_future_undated_and_wrong_company_role(self):
        for stamp in ["2025-11-30", "2026-12-02", "no date"]:
            with self.subTest(stamp=stamp):
                self.assertIsNone(self.read((ARTICLE[0], stamp, ARTICLE[2])))
        for company, role in [("Ac", "Software Engineer"), ("Acme", "Product Manager")]:
            self.assertIsNone(self.read(company=company, role=role))
        self.assertTrue(r.recent("2025-12-01", TODAY))
        self.assertEqual(r.year_ago(date(2024, 2, 29)), date(2023, 2, 28))

    def test_unattributed_or_hypothetical_text_is_not_a_reported_question(self):
        for body in ['I applied. A coding round followed. Try this: “What would you build?”',
                     'I interviewed. I was not asked: “What would you build?” We had a coding round.',
                     'I applied. I was asked to design a ledger.']:
            with self.subTest(body=body):
                self.assertEqual(self.read((ARTICLE[0], ARTICLE[1], body)).quote, "")
        self.assertIsNone(self.read(("Acme Software Engineer Mock Interview", ARTICLE[1], ARTICLE[2])))
        self.assertIsNone(self.read((ARTICLE[0], ARTICLE[1], "Our guide has a coding round.")))
        self.assertIsNone(self.read((ARTICLE[0], ARTICLE[1], "I applied. Here are my lunch plans.")))

    def test_recent_post_about_old_interview(self):
        for when in ["March 2020", "March 2027", "2019", "January 12, 2019", "2019-01-12"]:
            body = f"I interviewed at Acme in {when}. I had a coding round."
            self.assertIsNone(self.read((ARTICLE[0], ARTICLE[1], body)))
        body = "I interviewed in Nov 2026. I had a coding round."
        self.assertEqual(self.read((ARTICLE[0], ARTICLE[1], body)).interview_month, "November 2026")

    def test_evidence_is_specific_to_the_employer_and_an_actual_round(self):
        for body in ["I applied. We did not have a coding round.",
                     "I applied. I am preparing for a coding interview next week.",
                     'I interviewed with Acme last month. At my previous job at Beta, interviews were very different. I was asked: "How would you design a payment system?"',
                     'I interviewed with Acme. At Example I had a phone screen. I was asked: “Why do you want to work at Example?”']:
            with self.subTest(body=body):
                self.assertIsNone(self.read((ARTICLE[0], ARTICLE[1], body)))

    def test_distinct_reports_with_same_title_both_survive(self):
        from dataclasses import replace
        first = self.read()
        second = replace(first, url="https://dev.to/another/acme-interview", quote="What did you design?")
        with patch.object(r, "live_reports", return_value=([first, second], 0)):
            pack = r.build_pack("Acme", "Software Engineer", "", True, TODAY)
        self.assertEqual(len(pack["reports"]), 2)
        self.assertEqual(sum(q["origin"] == "Reported question" for q in pack["questions"]), 2)

    def test_role_names_preserve_special_terms(self):
        self.assertFalse(r.contains_name("C++ Developer interview", "C# Developer"))
        with patch.object(r.Path, "read_text", return_value=CHECKED):
            self.assertEqual(len(r.reviewed("Acme", "Forward Deployed Engineer (FDE)", TODAY)), 2)

    def test_unread_page_and_search_snippet_do_not_generate_a_source(self):
        with patch.object(r, "discover_web", return_value=([URL], 0)), patch.object(r, "discover_dev", return_value=[]), \
             patch.object(r, "read_article", side_effect=requests.Timeout):
            pack = r.build_pack("Acme", "Software Engineer", "", True, TODAY)
        self.assertTrue(pack["limited"])
        self.assertFalse(pack["reports"])
        self.assertTrue(all(q["origin"] == "AI practice from the job" for q in pack["questions"]))

    def test_only_public_company_and_role_reach_search(self):
        with patch.object(r, "discover_web", return_value=([], 0)) as search, patch.object(r, "discover_dev", return_value=[]):
            r.build_pack("Acme", "Engineer", "private note from resume", True, TODAY)
        search.assert_called_once_with("Acme", "Engineer")

    def test_offline_sources_match_role_and_age(self):
        with patch.object(r, "live_reports") as network, patch.object(r.Path, "read_text", return_value=CHECKED):
            pack = r.build_pack("Acme", "FDE", "", False, TODAY)
            self.assertEqual({x["place"] for x in pack["reports"]}, {"Global team", "Berlin, Germany"})
            self.assertFalse(r.build_pack("Acme", "Sales", "", False, TODAY)["reports"])
            self.assertFalse(r.build_pack("Acme", "FDE", "", False, date(2028, 1, 1))["reports"])
            network.assert_not_called()

    def test_partial_web_failure_is_visible_and_does_not_lose_a_good_report(self):
        with patch.object(r, "DDGS") as client, patch.object(r, "discover_dev", return_value=[]), \
                patch.object(r, "read_article", return_value=ARTICLE):
            client.return_value.text.side_effect = [requests.Timeout(), [{"href": URL}], []]
            result = r.collect_reports("Acme", "Software Engineer", True, TODAY)
        self.assertTrue(result["limited"])
        self.assertEqual([article["url"] for article in result["reports"]], [URL])
        self.assertEqual(client.return_value.text.call_count, 3)
        self.assertTrue(all(call.kwargs["timelimit"] == "y" for call in client.return_value.text.call_args_list))

    def test_search_results_use_only_supported_article_addresses(self):
        for invalid in ["http://localhost/a", "https://dev.to@localhost/a/b", "https://dev.to:123/a/b",
                        "https://www.glassdoor.com/Interview/company-list.htm", "https://evil.test/a/b"]:
            self.assertFalse(r.supported_url(invalid))
        self.assertTrue(r.supported_url(URL))


if __name__ == "__main__":
    unittest.main()
