import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from posting_policy import employer_target
from bounded_company_tools import run_company_tool
from assess_job import assess_job
from extract_job import ground_organization_roles
from test_tool_selection_followup import response, content, final


class EmployerTargetTests(unittest.TestCase):
    def test_explicit_client_label_corrects_header_bias_without_gold_data(self):
        text = 'Agency North\nBuild software.\nOrchard Motors | Client named by recruiter'
        job = ground_organization_roles({'company': 'Agency North',
            'posting_organization': 'Agency North', 'claimed_employer': 'Agency North',
            'recruitment_type': 'direct'}, text)
        self.assertEqual(job['claimed_employer'], 'Orchard Motors')
        self.assertEqual(job['recruitment_type'], 'third_party')
        job['raw_posting_text'] = text
        self.assertEqual(employer_target(job)['name'], 'Orchard Motors')

    def test_vendor_mention_does_not_create_client_claim(self):
        job = ground_organization_roles({'posting_organization': 'Agency North',
            'claimed_employer': None, 'recruitment_type': 'unknown'},
            'Agency North uses Orchard Motors software.')
        self.assertIsNone(job['claimed_employer'])

    def test_confidential_and_conflicting_labels_do_not_choose_a_client(self):
        for text in ['Client: confidential', 'Client: Employer One\nClient: Employer Two']:
            job = ground_organization_roles({'claimed_employer': None, 'recruitment_type': 'unknown'}, text)
            self.assertIsNone(job['claimed_employer'])

    def test_quoted_client_replaces_agency_as_target(self):
        text = 'Agency A recruits engineers for Client B.'
        job = {'company': 'Agency A', 'posting_organization': 'Agency A',
               'claimed_employer': 'Client B', 'claimed_employer_quote': text,
               'recruitment_type': 'third_party', 'raw_posting_text': text,
               'company_website': 'https://agency.example', 'job_title': 'Engineer'}
        client = Mock()
        client.chat.side_effect = [response(content()), response(names=['find_company_website']), response(names=['check_employer_association']),
                                  response(), response(final())]
        finder = Mock(return_value={'status': 'candidate_found', 'company_website': 'https://client.example'})
        with patch('assess_job.check_employer_association', return_value={'status': 'not_found_in_checked_pages', 'matches': []}) as check:
            report = assess_job(job, model='test:8b', client=client, company_finder=finder, include_trace=True)
        self.assertEqual(finder.call_args.args[0], 'Client B')
        self.assertEqual(check.call_args.kwargs['company_website'], 'https://client.example')
        self.assertEqual(report['investigation']['tool_calls'][0]['target']['name'], 'Client B')
        self.assertEqual(report['assessment']['prediction'], 'genuine')

    def test_missing_or_invented_client_never_becomes_agency(self):
        for name, quote in [(None, None), ('Invented', 'Agency recruits for Invented')]:
            job = {'company': 'Agency', 'recruitment_type': 'third_party',
                   'claimed_employer': name, 'claimed_employer_quote': quote,
                   'raw_posting_text': 'Agency recruits for an undisclosed client.'}
            self.assertIsNone(employer_target(job)['name'])

    def test_direct_and_legacy_inputs_remain_usable(self):
        self.assertEqual(employer_target({'company': 'Old employer'})['name'], 'Old employer')
        self.assertEqual(employer_target({'company': 'Direct', 'claimed_employer': 'Direct',
            'claimed_employer_quote': 'Direct is hiring.', 'raw_posting_text': 'Direct is hiring.'})['role'], 'claimed_employer')
        self.assertIsNone(employer_target({'company': 'Agency', 'claimed_employer': 'Client',
            'claimed_employer_quote': None, 'recruitment_type': 'direct'})['name'])

    def test_undisclosed_client_finishes_without_using_agency_website(self):
        client = Mock()
        client.chat.side_effect = [response(content()), response(final())]
        finder = Mock()
        report = assess_job({'company': 'Agency', 'claimed_employer': None,
            'recruitment_type': 'third_party', 'company_website': 'https://agency.example',
            'description': 'An agency recruits for an undisclosed client.'}, model='test:8b',
            client=client, company_finder=finder, include_trace=True)
        finder.assert_not_called()
        self.assertIsNone(report['investigation']['company_website_used'])
        self.assertEqual(report['investigation']['tool_calls'], [])
        self.assertEqual(report['assessment']['prediction'], 'genuine')

    def test_deadline_returns_once_without_retry(self):
        with patch('bounded_company_tools.subprocess.run', side_effect=subprocess.TimeoutExpired('check', 45)) as run:
            result = run_company_tool('check_employer_association', {'company_website': 'https://example.com'})
        run.assert_called_once()
        self.assertEqual(result['status'], 'unavailable')
        self.assertEqual(result['max_seconds'], 45)

    def test_printed_company_domain_is_usable_by_http_tool(self):
        client = Mock()
        client.chat.side_effect = [response(content()), response(names=['check_employer_association']),
                                  response(), response(final())]
        with patch('assess_job.check_employer_association', return_value={'status': 'not_found_in_checked_pages', 'matches': []}) as check:
            report = assess_job({'company': 'Example', 'company_website': 'example.com',
                'job_title': 'Engineer', 'description': 'Build software.'}, model='test:8b',
                client=client, include_trace=True)
        self.assertEqual(check.call_args.kwargs['company_website'], 'https://example.com')
        self.assertEqual(report['investigation']['company_website_used'], 'https://example.com')

    def test_tool_worker_result_is_returned(self):
        with patch('bounded_company_tools.subprocess.run', return_value=Mock(returncode=0, stdout=json.dumps({'status': 'matching_posting_found'}))):
            self.assertEqual(run_company_tool('check_employer_association', {})['status'], 'matching_posting_found')
