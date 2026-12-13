import json
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from find_company_website import bounded_company_website


class CompanySearchDeadlineTests(unittest.TestCase):
    def test_total_deadline_returns_no_fraud_evidence_and_does_not_retry(self):
        with patch('find_company_website.subprocess.run', side_effect=subprocess.TimeoutExpired('worker', 8)) as worker:
            result = bounded_company_website('Acme')
        worker.assert_called_once()
        self.assertEqual(worker.call_args.kwargs['timeout'], 8)
        self.assertEqual(result['status'], 'unavailable')
        self.assertEqual(result['assessment_impact'], 'none')
        self.assertIsNone(result['company_website'])

    def test_success_preserves_search_evidence(self):
        lookup = {'status': 'candidate_found', 'company_website': 'https://example.com/', 'candidates': []}
        with patch('find_company_website.subprocess.run', return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps(lookup))):
            result = bounded_company_website('Acme')
        self.assertEqual(result['company_website'], lookup['company_website'])
        self.assertEqual(result['lookup_limit_seconds'], 8)
