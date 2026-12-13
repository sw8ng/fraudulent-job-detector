import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from assess_job import assess_job
from bounded_assessment import run_bounded_assessment
from compare_models import main, find_saved_run, open_results
from quality_evaluation import classification_metrics


def response(data):
    return SimpleNamespace(done_reason='stop', message=SimpleNamespace(content=json.dumps(data)))


class ToolAblationTests(unittest.TestCase):
    def setUp(self):
        browser = patch('compare_models.webbrowser.open', return_value=True)
        browser.start()
        self.addCleanup(browser.stop)

    def test_finished_dashboard_opens_once_and_can_be_disabled(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder/'comparison.html').write_text('Saved dashboard')
            with patch('compare_models.webbrowser.open') as browser:
                open_results(folder)
                browser.assert_called_once_with((folder/'comparison.html').resolve().as_uri())
            with patch('compare_models.webbrowser.open') as browser:
                open_results(folder, no_open=True)
                browser.assert_not_called()

    def test_content_only_skips_all_external_work_even_with_available_website(self):
        for website in (None, 'https://example.com'):
            client = Mock()
            client.chat.side_effect = [response({'prediction': 'genuine', 'rationale': 'Ordinary role.',
                'observations': [], 'claims_to_verify': [], 'limitations': []}),
                response({'prediction': 'genuine', 'explanation': 'Ordinary role.', 'findings': []})]
            with patch('assess_job.find_company_website') as finder, \
                 patch('assess_job.check_employer_association') as association, \
                 patch('assess_job.get_domain_info') as domain:
                report = assess_job({'company': 'Example', 'company_website': website,
                    'job_title': 'Engineer', 'description': 'Build software.'}, model='any:8b',
                    client=client, configuration='content_only', include_trace=True)
            for tool in (finder, association, domain):
                tool.assert_not_called()
            self.assertEqual([c['stage'] for c in report['investigation']['performance']['model_calls']],
                             ['content_analysis', 'final_assessment'])
            self.assertEqual(report['investigation']['configuration'], 'content_only')
            self.assertEqual(report['investigation']['tool_calls'], [])
            self.assertNotIn('tools', client.chat.call_args_list[0].kwargs)

    def test_worker_receives_configuration_and_retains_it_on_failure(self):
        with patch('bounded_assessment.subprocess.run', return_value=SimpleNamespace(returncode=1, stderr='Stopped')) as worker:
            report = run_bounded_assessment({'description': 'A role.'}, model='any:8b', configuration='content_only')
        self.assertIn('content_only', worker.call_args.args[0])
        self.assertEqual(report['investigation']['configuration'], 'content_only')
        self.assertIsNone(report['assessment']['prediction'])

    def test_configuration_mismatch_cannot_reuse_saved_run(self):
        previous = {'cases': [{'source': str(Path('posting.json').resolve()), 'job': {}, 'name': 'posting.json'}],
            'runs': [{'model': 'any:8b', 'repetition': 1, 'configuration': 'full_agent',
                      'status': 'completed', 'source': str(Path('posting.json').resolve())}]}
        case = dict(previous['cases'][0])
        self.assertIsNone(find_saved_run(previous, case, 'any:8b', 1, Path('.'), 'content_only'))

    def test_metrics_do_not_pool_configurations_of_the_same_model(self):
        rows = [dict(model='any:8b', comparison_group='any:8b | Content Only',
                     classification={'expected': 'fraudulent', 'prediction': 'genuine'}),
                dict(model='any:8b', comparison_group='any:8b | Full Agent',
                     classification={'expected': 'fraudulent', 'prediction': 'fraudulent'})]
        scores = classification_metrics(rows)
        self.assertEqual(scores['any:8b | Content Only']['fn'], 1)
        self.assertEqual(scores['any:8b | Full Agent']['tp'], 1)

    def test_existing_runner_pairs_cases_and_alternates_starting_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            inputs = folder/'inputs'
            inputs.mkdir()
            for name in ('F_one.json', 'L_two.json'):
                (inputs/name).write_text(json.dumps({'description': 'Posting text.'}), encoding='utf-8')
            def run(case, model, repetition, output, index, **options):
                return {'case': case['name'], 'source': case['source'], 'model': model,
                        'repetition': repetition, 'status': 'completed', 'seconds': 1,
                        'reused': False, 'risk': 'genuine', 'model_calls': []}
            command = ['compare_models.py', '--models', 'any:8b', '--input-dir', str(inputs),
                       '--configurations', 'content_only', 'full_agent', '--output', str(folder/'results'),
                       '--force', '--max-seconds', '10', '--max-total-seconds', '1000']
            with patch.object(sys, 'argv', command), patch('compare_models.preflight_models'), \
                 patch('compare_models.run_warmup', return_value={'model': 'any:8b', 'status': 'completed', 'seconds': 0}), \
                 patch('compare_models.run_case', side_effect=run):
                main()
            experiment = json.loads((folder/'results/comparison.json').read_text())
            self.assertEqual(experiment['models'], ['any:8b'])
            self.assertEqual([r['configuration'] for r in experiment['runs']],
                             ['content_only', 'full_agent', 'full_agent', 'content_only'])
            self.assertEqual(len(experiment['classification_metrics']), 2)
            html = (folder/'results/comparison.html').read_text(encoding='utf-8')
            self.assertIn('Content Only', html)
            self.assertIn('Full Agent', html)
            self.assertIn('Configuration <select', html)
