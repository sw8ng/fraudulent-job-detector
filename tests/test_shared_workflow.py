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

class SharedWorkflowTests(unittest.TestCase):
    def test_qwen_and_llama_use_the_same_binary_policy(self):
        for model in ('qwen3.5:9b','llama3.1:8b'):
            client=Mock();client.chat.side_effect=[response(content()),response(final())]
            report=assess_job({'description':'Build software.','application_url':'https://excluded.test'},model=model,client=client,include_trace=True)
            self.assertEqual(report['assessment']['prediction'],'genuine')
            self.assertEqual(report['investigation']['tool_calls'],[])
            self.assertTrue(all(c.kwargs['model']==model for c in client.chat.call_args_list))
