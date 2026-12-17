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

class CompanyDomainTests(unittest.TestCase):
    def test_company_registration_is_supplied_as_context(self):
        client=Mock();client.chat.side_effect=[response(content()),response(names=['get_company_domain_info']),response(),response(final())]
        with patch('assess_job.get_domain_info',return_value={'lookup_success':True,'domain_created':'2000-01-01','domain':'example.com'}) as checker:
            report=assess_job({'description':'Build software.','job_title':'Engineer','company_website':'https://example.com'},model='test:8b',client=client,include_trace=True)
        checker.assert_called_once_with('https://example.com')
        self.assertEqual(report['assessment']['prediction'],'genuine')
        self.assertEqual(report['claim_checks']['company_domain_registration']['status'],'supported')

    def test_echoed_arguments_cannot_override_stored_website(self):
        selection = response(names=['get_company_domain_info'])
        selection.message.tool_calls[0].function.arguments = {'company_website': 'https://attacker.example'}
        client = Mock()
        client.chat.side_effect = [response(content()), selection, response(), response(final())]
        with patch('assess_job.get_domain_info', return_value={'lookup_success': True, 'domain_created': '2000-01-01', 'domain': 'example.com'}) as checker:
            report = assess_job({'description': 'Build software.', 'job_title': 'Engineer', 'company_website': 'https://example.com'}, model='test:8b', client=client, include_trace=True)
        checker.assert_called_once_with('https://example.com')
        call = report['investigation']['tool_calls'][0]
        self.assertEqual(call['arguments']['company_website'], 'https://attacker.example')
        self.assertNotIn('error', call['evidence'])
