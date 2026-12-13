import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from assess_job import assess_job, ASSESSMENT_SCHEMA, assessment_packet
from assessment_report import build_report
from posting_policy import model_posting, reference_label
from quality_evaluation import classification_metrics


def response(data=None, tools=None):
    return SimpleNamespace(done_reason='stop', message=SimpleNamespace(
        content=json.dumps(data) if data is not None else '', tool_calls=tools or []))


def content(prediction='genuine'):
    return {'prediction': prediction, 'rationale': 'The posting describes ordinary engineering duties.',
            'observations': [], 'claims_to_verify': [], 'limitations': []}


class BinaryWorkflowTests(unittest.TestCase):
    def test_only_binary_predictions_are_allowed(self):
        self.assertEqual(ASSESSMENT_SCHEMA['properties']['prediction']['enum'], ['genuine', 'fraudulent'])

    def test_labels_and_application_urls_never_reach_model(self):
        job = {'description': 'An engineering job.', 'source_file': 'L_SECRET.pdf',
               'fraudulent': 0, 'label': 'genuine', 'application_url': 'https://excluded.test'}
        client = Mock()
        client.chat.side_effect = [response(content()), response({'prediction': 'genuine',
            'explanation': 'The supplied content describes ordinary engineering work.', 'findings': []})]
        with patch('assess_job.find_company_website') as finder:
            report = assess_job(job, model='test:8b', client=client, include_trace=True)
        finder.assert_not_called()
        self.assertEqual(report['evaluation']['reference_label'], 'genuine')
        self.assertTrue(report['evaluation']['correct'])
        self.assertNotIn('risk_level', report['assessment'])
        for call in client.chat.call_args_list:
            text = str(call.kwargs['messages'])
            self.assertNotIn('L_SECRET', text)
            self.assertNotIn('excluded.test', text)
            self.assertNotIn('"label":', text)
        self.assertEqual(report['investigation']['tool_calls'], [])
        packet = json.loads(client.chat.call_args.kwargs['messages'][1]['content'])
        self.assertEqual(packet['content_analysis']['prediction'], 'genuine')
        self.assertEqual(packet['content_analysis']['rationale'], content()['rationale'])

    def test_known_label_does_not_force_correct_prediction(self):
        client = Mock()
        client.chat.side_effect = [response(content('fraudulent')), response({'prediction': 'fraudulent',
            'explanation': 'The source has concerning recruitment instructions.', 'findings': []})]
        report = assess_job({'source_file': 'L_job.pdf', 'description': 'Job text.'}, model='test:8b',
                            client=client, include_trace=True)
        self.assertFalse(report['evaluation']['correct'])
        self.assertEqual(report['evaluation']['reference_label'], 'genuine')
        self.assertEqual(report['assessment']['prediction'], 'fraudulent')

    def test_fake_source_label_is_scored_without_forcing_prediction(self):
        client = Mock()
        client.chat.side_effect = [response(content()), response({'prediction': 'genuine',
            'explanation': 'The posting describes ordinary work.', 'findings': []})]
        report = assess_job({'source_file': 'F_SECRET.pdf', 'description': 'Job text.'}, model='test:8b',
            client=client, include_trace=True)
        self.assertEqual(report['evaluation']['reference_label'], 'fraudulent')
        self.assertEqual(report['evaluation']['label_source'], 'User-supplied F_ source prefix')
        self.assertFalse(report['evaluation']['correct'])
        for call in client.chat.call_args_list:
            self.assertNotIn('F_SECRET', str(call.kwargs['messages']))

    def test_company_tool_failure_does_not_prevent_classification(self):
        request = SimpleNamespace(function=SimpleNamespace(name='check_employer_association', arguments={}))
        client = Mock()
        client.chat.side_effect = [response(content()), response(tools=[request]), response(),
            response({'prediction': 'genuine', 'explanation': 'The posting describes ordinary engineering duties and coherent requirements.', 'findings': []})]
        with patch('assess_job.check_employer_association', side_effect=RuntimeError('blocked')):
            report = assess_job({'description': 'Build software.', 'job_title': 'Engineer',
                'company_website': 'https://example.com'}, model='test:8b', client=client, include_trace=True)
        self.assertEqual(report['assessment']['prediction'], 'genuine')
        self.assertEqual(report['investigation']['tool_calls'][0]['evidence']['status'], 'unavailable')
        packet = json.loads(client.chat.call_args.kwargs['messages'][1]['content'])
        self.assertFalse(any(source['type'] == 'employer_association' for source in packet['sources']))
        self.assertIn('Do not mention failed', client.chat.call_args.kwargs['messages'][0]['content'])
        for call in client.chat.call_args_list:
            offered = [tool['function']['name'] for tool in call.kwargs.get('tools', [])]
            self.assertNotIn('inspect_application_url', offered)
            self.assertNotIn('collect_application_page', offered)

    def test_company_discovery_exception_is_neutral(self):
        client = Mock()
        client.chat.side_effect = [response(content()), response(tools=[SimpleNamespace(function=SimpleNamespace(name='find_company_website', arguments={}))]), response({'prediction': 'genuine',
            'explanation': 'The supplied posting describes coherent work and requirements.', 'findings': []})]
        report = assess_job({'description': 'Build software.', 'company': 'Acme'}, model='test:8b',
            client=client, company_finder=Mock(side_effect=RuntimeError('offline')), include_trace=True)
        self.assertEqual(report['assessment']['prediction'], 'genuine')
        self.assertEqual(report['investigation']['company_lookup']['status'], 'unavailable')
        self.assertEqual(report['investigation']['tool_calls'][0]['tool'], 'find_company_website')

    def test_search_timing_does_not_double_count_candidate_model_selection(self):
        clock = [0.0]
        client = Mock()
        def select(**kwargs):
            clock[0] += 5
            return response({'selected_url': 'https://example.com/', 'match_strength': 'tentative',
                'reason': 'Candidate context matches.', 'remaining_uncertainty': 'Candidate only.'})
        client.chat.side_effect = [response(content()), response(tools=[SimpleNamespace(function=SimpleNamespace(name="find_company_website", arguments={}))]), select, response(), response({
            'prediction': 'genuine', 'explanation': 'The posting describes ordinary engineering work.', 'findings': []})]
        def chat(**kwargs):
            result = responses.pop(0)
            return result(**kwargs) if callable(result) else result
        responses = list(client.chat.side_effect)
        client.chat.side_effect = chat
        def finder(*args, **kwargs):
            clock[0] += 2
            return {'status': 'ambiguous', 'candidates': [
                {'name_match': True, 'website': 'https://example.com/'}]}
        with patch('assess_job.time.perf_counter', side_effect=lambda: clock[0]):
            report = assess_job({'description': 'Build software.', 'company': 'Acme'}, model='test:8b',
                client=client, company_finder=finder, include_trace=True)
        performance = report['investigation']['performance']
        self.assertEqual(report['investigation']['tool_calls'][0]['seconds'], 2)
        selection = next(call for call in performance['model_calls'] if call['stage'] == 'company_selection')
        self.assertEqual(selection['seconds'], 5)
        self.assertEqual(performance['total_seconds'], 7)

    def test_evaluation_keeps_execution_failures_in_accuracy(self):
        rows = [{'model': 'm', 'classification': {'expected': 'genuine', 'prediction': 'genuine'}},
                {'model': 'm', 'classification': {'expected': 'genuine', 'prediction': None}}]
        metrics = classification_metrics(rows)['m']
        self.assertEqual(metrics['accuracy'], .5)
        self.assertEqual(metrics['failed'], 1)
        self.assertIsNone(metrics['recall'])

    def test_summary_packet_keeps_successful_evidence_and_omits_empty_checks(self):
        job = {'description': 'Build software.', 'job_title': 'Engineer'}
        investigation = {'content_analysis': content(), 'company_lookup': {'status': 'no_matching_candidate'},
            'employer_association': {'status': 'no_matching_posting', 'matches': []},
            'tool_calls': [{'tool': 'get_company_domain_info', 'evidence': {
                'lookup_success': True, 'domain': 'example.com', 'domain_created': '2026-12-01', 'domain_age_days': 1}}]}
        report = build_report(job, {'prediction': 'genuine', 'explanation': 'Content assessment.'}, investigation)
        packet = assessment_packet(job, report)
        kinds = [source['type'] for source in packet['sources']]
        self.assertNotIn('company_discovery', kinds)
        self.assertNotIn('employer_association', kinds)
        self.assertIn('company_domain_registration', kinds)
        source = next(source for source in packet['sources'] if source['type'] == 'company_domain_registration')
        self.assertEqual(source['evidence']['domain_age_days'], 1)
        self.assertEqual(report['investigation']['employer_association']['status'], 'no_matching_posting')


if __name__ == '__main__':
    unittest.main()
