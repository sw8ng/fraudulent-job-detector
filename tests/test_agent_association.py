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

class AgentAssociationTests(unittest.TestCase):
    def test_requested_association_is_recorded_and_supports_binary_assessment(self):
        client=Mock(); client.chat.side_effect=[response(content()),response(names=['check_employer_association']),response(),response(final())]
        with patch('assess_job.check_employer_association',return_value={'status':'no_matching_posting','matches':[]}) as checker:
            report=assess_job({'description':'Build software.','job_title':'Engineer','company_website':'https://example.com'},model='test:8b',client=client,include_trace=True)
        self.assertTrue(all(call.kwargs['options']['num_ctx'] == 32768 for call in client.chat.call_args_list))
        checker.assert_called_once_with(company_website='https://example.com',job_title='Engineer',location=None,model='test:8b',posting={'company':None,'description':'Build software.'})
        self.assertEqual(report['assessment']['prediction'],'genuine')
        self.assertEqual(len(report['investigation']['tool_calls']),1)

    def test_association_is_optional(self):
        client=Mock(); client.chat.side_effect=[response(content()),response(),response(final())]
        with patch('assess_job.check_employer_association') as checker:
            assess_job({'description':'Build software.','job_title':'Engineer','company_website':'https://example.com'},model='test:8b',client=client)
        checker.assert_not_called()
