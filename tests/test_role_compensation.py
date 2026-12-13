import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from analyze_content import analyze_content
from assessment_report import build_report
from assess_job import grounded_assessment_schema
from quality_evaluation import finding_supported


class RoleCompensationTests(unittest.TestCase):
    quote = 'Earnings come from customer signups; pay for analysis work is not specified.'

    def report(self, category='role_compensation', assessment='concern'):
        observation = {'category': category, 'quote': self.quote,
            'interpretation': 'Advertised analysis work is paid through unrelated signup sales.',
            'assessment': assessment}
        data = {'prediction': 'fraudulent', 'rationale': 'The advertised work and earnings mechanism conflict.',
                'observations': [observation], 'claims_to_verify': [], 'limitations': []}
        client = Mock(chat=Mock(return_value=SimpleNamespace(done_reason='stop',
            message=SimpleNamespace(content=json.dumps(data)))))
        job = {'job_title': 'Data Analyst', 'raw_posting_text': 'Data Analyst. ' + self.quote}
        content = analyze_content(job, model='any:8b', client=client)
        return build_report(job, {'prediction': 'fraudulent', 'explanation': data['rationale']},
                            {'content_analysis': content, 'tool_calls': []})

    def test_valid_conflict_retains_exact_quote_and_can_be_selected(self):
        report = self.report()
        schema, choices = grounded_assessment_schema(report)
        finding = {'id': 'role_compensation_conflict', 'quote': self.quote, 'evidence_ids': ['content-1']}
        self.assertTrue(finding_supported(report, finding))
        self.assertIn(finding, choices)
        self.assertEqual(report['investigation']['content_analysis']['observations'][0]['quote'], self.quote)

    def test_benign_compensation_context_cannot_be_tagged_as_conflict(self):
        report = self.report(assessment='context')
        self.assertFalse(finding_supported(report, {'id': 'role_compensation_conflict',
            'quote': self.quote, 'evidence_ids': ['content-1']}))
        self.assertFalse(any(choice['id'] == 'role_compensation_conflict'
                             for choice in grounded_assessment_schema(report)[1]))

    def test_fabricated_or_empty_quote_cannot_support_conflict(self):
        report = self.report()
        for quote in ('', 'Applicants must recruit ten paying members.'):
            self.assertFalse(finding_supported(report, {'id': 'role_compensation_conflict',
                'quote': quote, 'evidence_ids': ['content-1']}))

    def test_interview_or_reporting_details_cannot_be_pay_conflict_evidence(self):
        for quote in ('Written offers precede technical discussions.', 'No engineering manager is identified.',
                      'A certification course, paid for by the candidate, is required before an offer.'):
            report = self.report()
            report['evidence_sources'][1]['evidence']['quote'] = quote
            self.assertFalse(finding_supported(report, {'id': 'role_compensation_conflict',
                'quote': quote, 'evidence_ids': ['content-1']}))
