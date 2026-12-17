import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class ExtractionReuseTests(unittest.TestCase):
    def test_changed_source_stops_before_model_and_preserves_output(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            source = directory / 'posting.html'
            source.write_text('<p>Updated job description.</p>', encoding='utf-8')
            output = directory / 'posting.json'
            original = json.dumps({'raw_posting_text': 'Earlier description.'})
            output.write_text(original, encoding='utf-8')
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/extract_job.py'), '--model', 'unused-test-model', '--inputs', str(source), '--output-dir', folder], capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 1)
            self.assertIn('Source changed', result.stderr)
            self.assertNotIn('Extracting with', result.stdout)
            self.assertEqual(output.read_text(encoding='utf-8'), original)

    def test_unchanged_source_reuses_output_without_model(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            source = directory / 'posting.html'
            source.write_text('<p>Ordinary job description.</p>', encoding='utf-8')
            output = directory / 'posting.json'
            output.write_text(json.dumps({'raw_posting_text': 'Ordinary job description.'}), encoding='utf-8')
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/extract_job.py'), '--model', 'unused-test-model', '--inputs', str(source), '--output-dir', folder], capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('saved extraction matches source', result.stdout)
