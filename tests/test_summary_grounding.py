import sys
import unittest
import json
from types import SimpleNamespace
from unittest.mock import Mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from summary_grounding import observed_facts, summary_issues
from assess_job import assess_job


class SummaryTests(unittest.TestCase):


    def facts(self):
        return observed_facts({'tool_calls': []})

    def test_candidate_site_is_not_authenticated_by_a_name_match(self):
        self.assertTrue(summary_issues('The official website is example.com.', self.facts()))
        self.assertFalse(summary_issues('We did not establish an official website.', self.facts()))

    def test_registration_does_not_establish_domain_legitimacy(self):
        self.assertTrue(summary_issues(
            'Registry evidence confirms dhl.com was registered in 1989, supporting domain legitimacy.', self.facts()))
        self.assertFalse(summary_issues(
            'Registry evidence confirms a 1989 registration date, without establishing domain legitimacy.', self.facts()))
        self.assertFalse(summary_issues(
            'Domain registration does not establish employer legitimacy.', self.facts()))

    def test_an_unverified_agency_claim_is_not_legitimate_recruitment(self):
        self.assertTrue(summary_issues(
            'This third-party agency listing represents a legitimate recruitment practice rather than fraud.', self.facts()))
        self.assertFalse(summary_issues(
            'Third-party recruitment can be legitimate, but this agency relationship is unverified.', self.facts()))


    def test_application_404_must_not_be_attributed_to_successful_company_page(self):
        facts = observed_facts({"company_website_used": "https://example.com", "employer_association": {
            "status": "not_found_in_checked_pages", "pages_checked": [{"url": "https://example.com", "http_status": 200}],
            "errors": [{"url": "https://example.com/careers", "http_status": 404}]}})
        self.assertTrue(summary_issues("The application shares the domain with the supplied company website, but both return HTTP 404 errors.", facts))
        self.assertFalse(summary_issues("The company website was read successfully; the application returned 404.", facts))
        self.assertFalse(summary_issues("The company website returned 404 errors for standard careers paths.", facts))
        self.assertEqual(facts["association_page_errors"][0]["http_status"], 404)

    def test_unperformed_search_and_overcertainty_are_detected(self):
        self.assertTrue(summary_issues("No matching job was found.", self.facts()))
        self.assertTrue(summary_issues("These are definitive indicators of fraud.", self.facts()))
        self.assertTrue(summary_issues("These are definitive fraud indicators.", self.facts()))
        self.assertTrue(summary_issues("These are definitive scam indicators.", self.facts()))
        self.assertTrue(summary_issues("This is a legitimate domain registered in 2004.", self.facts()))
