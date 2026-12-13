import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_pipeline


class PipelineTests(unittest.TestCase):
    def setUp(self):
        runtime = patch('run_pipeline.start_demo_runtime', return_value=None)
        runtime.start()
        self.addCleanup(runtime.stop)
        self.runtime_patch = runtime
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.inputs = self.root / "inputs"
        self.outputs = self.root / "outputs"
        self.results = self.root / "results"
        self.inputs.mkdir()
        self.outputs.mkdir()
        self.results.mkdir()
        for name in ("Job with spaces.html", "Job.pdf"):
            (self.inputs / name).write_text("source fixture")
        for name in ("Job with spaces.json", "Job.pdf.json", "stale.json"):
            (self.outputs / name).write_text("{}")
        (self.results / "comparison.html").write_text("visual")
        self.argv = ["run_pipeline.py", "--extract-model", "extract-model", "--models", "first-model", "second-model",
                     "--input-dir", str(self.inputs), "--extracted-dir", str(self.outputs), "--output", str(self.results)]

    def test_normal_run_starts_repaired_runtime_and_stops_it_after_failure(self):
        server = object()
        with patch.object(sys, 'argv', self.argv), \
             patch('run_pipeline.start_demo_runtime', return_value=server) as start, \
             patch('run_pipeline.stop_demo_runtime') as stop, \
             patch('run_pipeline.run_stages', return_value=1):
            self.assertEqual(run_pipeline.main(), 1)
        start.assert_called_once()
        stop.assert_called_once_with(server)

    def test_full_workflow_keeps_separate_steps_and_excludes_stale_outputs(self):
        with patch.object(sys, "argv", self.argv + ["--force"]), patch("run_pipeline.subprocess.run") as run, patch("run_pipeline.webbrowser.open") as browser:
            run.return_value = SimpleNamespace(returncode=0)
            self.assertEqual(run_pipeline.main(), 0)
        self.assertEqual(run.call_count, 2)
        extraction = run.call_args_list[0].args[0]
        comparison = run.call_args_list[1].args[0]
        self.assertIn("extract-model", extraction)
        self.assertNotIn("--force", extraction)
        self.assertIn("--force", comparison)
        self.assertIn(str(self.outputs / "Job with spaces.json"), comparison)
        self.assertIn(str(self.outputs / "Job.pdf.json"), comparison)
        self.assertNotIn(str(self.outputs / "stale.json"), comparison)
        browser.assert_called_once()

    def test_demo_selects_six_balanced_sources_and_opens_only_once(self):
        for prefix in ('F_', 'L_'):
            for index in range(4):
                name = prefix + str(index) + '.pdf'
                (self.inputs/name).write_text('source fixture')
                (self.outputs/(name+'.json')).write_text('{}')
        with patch.object(sys, 'argv', self.argv + ['--demo']), \
             patch('run_pipeline.start_demo_runtime', return_value=None), \
             patch('run_pipeline.subprocess.run', return_value=SimpleNamespace(returncode=0)) as run, \
             patch('run_pipeline.webbrowser.open') as browser:
            self.assertEqual(run_pipeline.main(), 0)
        extraction = run.call_args_list[0].args[0]
        selected = extraction[extraction.index('--inputs')+1:]
        self.assertEqual(len(selected), 6)
        self.assertEqual(sum(Path(p).name.startswith('F_') for p in selected), 3)
        self.assertEqual(sum(Path(p).name.startswith('L_') for p in selected), 3)
        self.assertNotIn(str(self.inputs/'F_3.pdf'), selected)
        self.assertIn('--no-open', run.call_args_list[1].args[0])
        browser.assert_called_once()

    def test_extraction_model_can_follow_explicitly_selected_local_model(self):
        command = list(self.argv)
        index = command.index('--extract-model')
        del command[index:index+2]
        with patch.object(sys, 'argv', command + ['--no-open']), \
             patch('run_pipeline.subprocess.run', return_value=SimpleNamespace(returncode=0)) as run:
            self.assertEqual(run_pipeline.main(), 0)
        extraction = run.call_args_list[0].args[0]
        self.assertEqual(extraction[extraction.index('--model')+1], 'first-model')

    def test_demo_selection_does_not_silently_run_an_unbalanced_set(self):
        with self.assertRaises(ValueError):
            run_pipeline.demo_sources([Path('F_only.pdf'), Path('L_only.pdf')])

    def test_private_runtime_respects_explicit_ollama_host(self):
        self.runtime_patch.stop()
        with patch.dict('run_pipeline.os.environ', {'OLLAMA_HOST': 'http://localhost:1234'}), \
             patch('run_pipeline.subprocess.Popen') as server:
            self.assertIsNone(run_pipeline.start_demo_runtime())
        server.assert_not_called()

    def test_extraction_force_is_separate_and_browser_can_be_disabled(self):
        with patch.object(sys, "argv", self.argv + ["--force-extraction", "--no-open"]), patch("run_pipeline.subprocess.run") as run, patch("run_pipeline.webbrowser.open") as browser:
            run.return_value = SimpleNamespace(returncode=0)
            self.assertEqual(run_pipeline.main(), 0)
        self.assertIn("--force", run.call_args_list[0].args[0])
        self.assertNotIn("--force", run.call_args_list[1].args[0])
        browser.assert_not_called()

    def test_extraction_failure_stops_before_comparison(self):
        with patch.object(sys, "argv", self.argv), patch("run_pipeline.subprocess.run") as run, patch("run_pipeline.webbrowser.open") as browser:
            run.return_value = SimpleNamespace(returncode=1)
            self.assertEqual(run_pipeline.main(), 1)
        self.assertEqual(run.call_count, 1)
        browser.assert_not_called()

    def test_extraction_timeout_stops_pipeline_and_keeps_existing_outputs(self):
        with patch.object(sys, "argv", self.argv + ["--max-total-seconds", "1"]), \
             patch("run_pipeline.subprocess.run", side_effect=subprocess.TimeoutExpired("extraction", 1)) as run:
            self.assertEqual(run_pipeline.main(), 124)
        self.assertEqual(run.call_count, 1)
        self.assertTrue((self.outputs / "Job.pdf.json").is_file())

    def test_missing_output_stops_before_comparison(self):
        (self.outputs / "Job.pdf.json").unlink()
        with patch.object(sys, "argv", self.argv), patch("run_pipeline.subprocess.run") as run:
            run.return_value = SimpleNamespace(returncode=0)
            self.assertEqual(run_pipeline.main(), 1)
        self.assertEqual(run.call_count, 1)

    def test_comparison_failure_does_not_open_visual(self):
        with patch.object(sys, "argv", self.argv), patch("run_pipeline.subprocess.run") as run, patch("run_pipeline.webbrowser.open") as browser:
            run.side_effect = [SimpleNamespace(returncode=0), SimpleNamespace(returncode=2)]
            self.assertEqual(run_pipeline.main(), 2)
        browser.assert_not_called()
