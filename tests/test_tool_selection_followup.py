import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from assess_job import assess_job

def response(data=None, names=None):
    return SimpleNamespace(done_reason='stop', message=SimpleNamespace(content=json.dumps(data) if data else '',
        tool_calls=[SimpleNamespace(function=SimpleNamespace(name=n, arguments={})) for n in names or []]))

def content():
    return {'prediction':'genuine','rationale':'The supplied role has ordinary engineering duties.',
            'observations':[],'claims_to_verify':[],'limitations':[]}

def final():
    return {'prediction':'genuine','explanation':'The supplied posting describes ordinary engineering duties.','findings':[]}

class ToolSelectionFollowupTests(unittest.TestCase):
    def test_both_company_tools_can_run_in_one_round(self):
        client=Mock();client.chat.side_effect=[response(content()),response(names=['check_employer_association','get_company_domain_info']),response(final())]
        with patch('assess_job.check_employer_association',return_value={'status':'no_matching_posting','matches':[]}),patch('assess_job.get_domain_info',return_value={'lookup_success':False}):
            report=assess_job({'description':'Build software.','job_title':'Engineer','company_website':'https://example.com'},model='test:8b',client=client,include_trace=True)
        self.assertEqual(len(report['investigation']['tool_calls']),2)
        self.assertEqual(sum(c['stage']=='tool_selection' for c in report['investigation']['performance']['model_calls']),1)

    def test_duplicate_requests_do_not_repeat_tool_execution(self):
        client=Mock();client.chat.side_effect=[response(content()),response(names=['get_company_domain_info','get_company_domain_info']),response(final())]
        with patch('assess_job.get_domain_info',return_value={'lookup_success':False}) as checker:
            report=assess_job({'description':'Build software.','company_website':'https://example.com'},model='test:8b',client=client,include_trace=True)
        checker.assert_called_once()
        self.assertIn('error',report['investigation']['tool_calls'][1]['evidence'])

    def test_discovery_unlocks_both_company_tools(self):
        client = Mock()
        client.chat.side_effect = [response(content()), response(names=['find_company_website']),
            response(names=['get_company_domain_info', 'check_employer_association']), response(final())]
        finder = Mock(return_value={'status': 'candidate_found', 'company_website': 'https://example.com'})
        with patch('assess_job.get_domain_info', return_value={'lookup_success': False}) as domain, patch(
                'assess_job.check_employer_association', return_value={'status': 'not_found_in_checked_pages', 'matches': []}):
            report = assess_job({'company': 'Example', 'description': 'Build software.', 'job_title': 'Engineer'},
                model='test:8b', client=client, company_finder=finder, include_trace=True)
        first = client.chat.call_args_list[1].kwargs['tools']
        second = client.chat.call_args_list[2].kwargs['tools']
        self.assertEqual([t['function']['name'] for t in first], ['find_company_website'])
        self.assertEqual({t['function']['name'] for t in second}, {'get_company_domain_info', 'check_employer_association'})
        finder.assert_called_once()
        domain.assert_called_once_with('https://example.com')
        self.assertEqual([c['tool'] for c in report['investigation']['tool_calls']],
            ['find_company_website', 'get_company_domain_info', 'check_employer_association'])

    def test_discovery_is_optional_and_failed_discovery_cannot_repeat(self):
        for selected in [False, True]:
            client = Mock()
            client.chat.side_effect = [response(content()),
                response(names=['find_company_website'] if selected else []), response(final())]
            finder = Mock(return_value={'status': 'unavailable', 'company_website': None})
            report = assess_job({'company': 'Example', 'description': 'Build software.'},
                model='test:8b', client=client, company_finder=finder, include_trace=True)
            self.assertEqual(finder.call_count, int(selected))
            self.assertEqual(len(report['investigation']['tool_calls']), int(selected))
