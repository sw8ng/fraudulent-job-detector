import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from assessment_report import build_report, validate_evidence_references


class ReportTests(unittest.TestCase):
    assessment = {"prediction": "genuine", "explanation": "The posting describes ordinary work."}

    def report(self, **investigation):
        return build_report({}, self.assessment, investigation)

    def test_skipped_claims_remain_not_checked(self):
        report = self.report(employer_association={"status": "not_requested"})
        self.assertEqual(report["claim_checks"]["job_on_company_careers_page"]["status"], "not_checked")
        self.assertNotIn("email_domain_consistency", report["claim_checks"])
        self.assertEqual(report["assessment"]["summary"], "The posting describes ordinary work.")
        self.assertEqual(report["unresolved"], [])
        self.assertEqual(len(report["not_checked"]), 2)

    def test_failed_association_is_unresolved_not_conflicting(self):
        report = self.report(employer_association={"status": "could_not_check", "errors": [{"message": "Timeout"}]})
        check = report["claim_checks"]["job_on_company_careers_page"]
        self.assertEqual(check["status"], "unresolved")
        self.assertEqual(check["evidence_ids"], ["association-1"])
        self.assertEqual([item["claim"] for item in report["unresolved"]], ["job_on_company_careers_page"])
        self.assertTrue(all(item["status"] == "not_checked" for item in report["not_checked"]))


    def test_matching_job_does_not_verify_identity(self):
        report = self.report(company_website_used="https://example.com", employer_association={
            "status": "matching_posting_found", "matches": [{"url": "https://ats.example.org/jobs/1"}]})
        self.assertEqual(report["claim_checks"]["job_on_company_careers_page"]["status"], "supported")
        self.assertNotIn("company_identity", report["claim_checks"])
        self.assertNotIn("recruiter_affiliation", report["claim_checks"])
        self.assertIn("identity", report["verification_limits"][0])


    def test_registry_result_has_source_scoped_support(self):
        report = self.report(tool_calls=[{'tool': 'get_company_domain_info', 'evidence': {
            'lookup_success': True, 'domain': 'example.com', 'domain_created': '2000-01-01'}}])
        self.assertEqual(report['claim_checks']['company_domain_registration']['status'], 'supported')
        self.assertEqual(len(report['key_findings']['supporting']), 1)
        self.assertEqual(report['assessment']['prediction'], 'genuine')
        self.assertFalse(any(name.startswith('application_') for name in report['claim_checks']))


    def test_missing_registration_date_is_not_established_history(self):
        report = self.report(tool_calls=[{"tool": "get_company_domain_info", "evidence": {"lookup_success": True}}])
        self.assertEqual(report["claim_checks"]["company_domain_registration"]["status"], "unresolved")


    def test_content_concerns_have_evidence_references_and_trace_is_preserved(self):
        investigation = {"content_analysis": {"observations": [{"assessment": "concern", "quote": "Pay a fee", "interpretation": "Applicant payment demand"}]}}
        report = self.report(**investigation)
        self.assertEqual(report["investigation"], investigation)
        self.assertEqual(report["key_findings"]["suspicious"][0]["evidence_ids"], ["content-1"])
        broken = copy.deepcopy(report)
        broken["key_findings"]["suspicious"][0]["evidence_ids"] = ["invented-1"]
        with self.assertRaisesRegex(ValueError, "unknown"):
            validate_evidence_references(broken)
