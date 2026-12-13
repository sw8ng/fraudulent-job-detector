import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from benchmark_warmup import run_warmup, warmup_call
from compare_models import main
from posting_policy import POLICY_VERSION


class BenchmarkWarmupTests(unittest.TestCase):
    def setUp(self):
        browser = patch('compare_models.webbrowser.open', return_value=True)
        browser.start()
        self.addCleanup(browser.stop)

    def test_setup_call_uses_fixed_data_and_retains_native_measurements(self):
        response = SimpleNamespace(message=SimpleNamespace(content='Ready.', tool_calls=[]),
            load_duration=39_000_000_000, prompt_eval_count=20, eval_count=2)
        client = Mock(chat=Mock(return_value=response))
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'setup.json'
            with patch('benchmark_warmup.create_model_client', return_value=client):
                warmup_call('any:8b', output, 120)
            calls = json.loads(output.read_text())['model_calls']
            self.assertEqual(calls[0]['load_duration'], 39_000_000_000)
            self.assertEqual(calls[0]['stage'], 'benchmark_warmup')
            self.assertEqual(calls[0]['eval_count'], 2)
            self.assertNotIn('tools', client.chat.call_args.kwargs)
            self.assertEqual(client.chat.call_args.kwargs['options']['num_ctx'], 32768)

    def test_setup_worker_has_hard_deadline(self):
        with patch('benchmark_warmup.subprocess.run', side_effect=subprocess.TimeoutExpired('worker', 2)) as worker:
            result = run_warmup('any:8b', 2)
        self.assertEqual(result['status'], 'timed_out')
        self.assertEqual(worker.call_args.kwargs['timeout'], 2)

    def comparison(self, folder, status='completed'):
        inputs = folder / 'inputs'
        inputs.mkdir()
        for index in range(2):
            (inputs / (str(index) + '.json')).write_text(json.dumps({'description': 'Job ' + str(index)}))
        output = folder / 'results'
        argv = ['compare_models.py', '--models', 'any:8b', '--input-dir', str(inputs),
                '--output', str(output), '--max-total-seconds', '1000']
        events = []
        def setup(*args):
            events.append('warmup')
            return {'model': args[0], 'status': status, 'seconds': 40, 'model_calls': []}
        def case(*args, **kwargs):
            events.append('case')
            return {'model': args[1], 'case': args[0]['name'], 'source': args[0]['source'],
                    'repetition': 1, 'seconds': 3, 'status': 'completed', 'model_calls': []}
        with patch.object(sys, 'argv', argv), patch('compare_models.preflight_models'), \
             patch('compare_models.run_warmup', side_effect=setup), patch('compare_models.run_case', side_effect=case):
            main()
        return json.loads((output / 'comparison.json').read_text()), events

    def test_warmup_once_before_cases_without_subtracting_timings(self):
        with tempfile.TemporaryDirectory() as temporary:
            experiment, events = self.comparison(Path(temporary))
        self.assertEqual(events, ['warmup', 'case', 'case'])
        self.assertEqual([row['seconds'] for row in experiment['runs']], [3, 3])
        self.assertEqual(experiment['warmups'][0]['seconds'], 40)
        self.assertTrue(all(row['warmup_index'] == 0 for row in experiment['runs']))

    def test_failed_setup_is_not_retried_and_does_not_start_cases(self):
        with tempfile.TemporaryDirectory() as temporary:
            experiment, events = self.comparison(Path(temporary), 'timed_out')
        self.assertEqual(events, ['warmup'])
        self.assertTrue(all(row['status'] == 'not_run' for row in experiment['runs']))

    def test_all_saved_skips_warmup_without_modifying_original_timings(self):
        from assessment_report import build_report
        from saved_results import posting_fingerprint
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            source = folder / 'input.json'
            job = {'description': 'Job'}
            source.write_text(json.dumps(job))
            report = build_report(job, {'risk_level': 'low', 'explanation': 'Content screening.'},
                {'model': 'any:8b', 'policy_version': POLICY_VERSION, 'input_fingerprint': posting_fingerprint(job)})
            (folder / 'report-001.json').write_text(json.dumps(report))
            old = {'cases': [{'name': source.name, 'source': str(source.resolve()), 'job': job}],
                   'runs': [{'model': 'any:8b', 'case': source.name, 'source': str(source.resolve()),
                             'repetition': 1, 'status': 'completed', 'report': 'report-001.json', 'seconds': 89}]}
            (folder / 'comparison.json').write_text(json.dumps(old))
            argv = ['compare_models.py', '--models', 'any:8b', '--inputs', str(source),
                    '--output', str(folder)]
            with patch.object(sys, 'argv', argv), patch('compare_models.run_warmup') as setup, \
                 patch('compare_models.preflight_models') as preflight:
                main()
            setup.assert_not_called()
            preflight.assert_not_called()
            saved = json.loads((folder / 'comparison.json').read_text())
            self.assertEqual(saved['runs'][0]['seconds'], 89)
            self.assertNotIn('warmup_status', saved['runs'][0])


if __name__ == '__main__':
    unittest.main()
