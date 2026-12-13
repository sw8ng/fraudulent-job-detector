import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from posting_policy import reference_label_details, model_posting
from quality_evaluation import classification_metrics
from compare_models import evaluation_cases, evaluate_saved
from assessment_report import build_report


class ReferenceLabelTests(unittest.TestCase):
    def test_filename_labels_are_separate_from_model_input(self):
        job = {'source_file': 'F_role.pdf', 'description': 'Build software.'}
        self.assertEqual(reference_label_details(job), ('fraudulent', 'User-supplied F_ source prefix'))
        self.assertEqual(model_posting(job), {'description': 'Build software.'})
        self.assertEqual(reference_label_details({'source_file': 'L_role.pdf'})[0], 'genuine')
        self.assertEqual(reference_label_details({'source_file': 'unknown.pdf'}), (None, None))

    def test_saved_scoring_ignores_reference_csv_and_old_csv_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root/'F_role.pdf.json'
            job = {'source_file': 'F_role.pdf', 'description': 'Build software.'}
            source.write_text(json.dumps(job))
            cases = evaluation_cases([source])
            cases[0]['reference_label'] = 'genuine'
            cases[0]['label_source'] = 'Ground-truth CSV'
            report = build_report(job, {'prediction': 'genuine', 'explanation': 'Ordinary work.'}, {
                'model': 'any:8b', 'input_fingerprint': cases[0]['input_fingerprint'], 'tool_calls': []})
            original = root/'report-001.json'
            original.write_text(json.dumps(report))
            comparison = root/'comparison.json'
            comparison.write_text(json.dumps({'models': ['any:8b'], 'cases': cases,
                'ground_truth_csv': 'old.csv', 'runs': [{
                'case': source.name, 'source': cases[0]['source'], 'model': 'any:8b',
                'report': original.name, 'status': 'completed', 'risk': 'genuine'}]}))
            (root/'mixed_employer_ground_truth.csv').write_text('filename,expected_label\nF_role.pdf,genuine\n')
            before = original.read_bytes()
            with patch('compare_models.run_bounded_assessment') as model:
                result = evaluate_saved(comparison, root/'scored')
            model.assert_not_called()
            self.assertFalse(result['runs'][0]['classification']['correct'])
            self.assertEqual(result['runs'][0]['classification']['expected'], 'fraudulent')
            self.assertNotIn('ground_truth_csv', result)
            self.assertEqual(original.read_bytes(), before)

    def test_precision_recall_f1_and_confusion_counts_on_balanced_six(self):
        rows = []
        for expected, prediction in [('fraudulent','fraudulent'), ('fraudulent','fraudulent'),
                ('fraudulent','genuine'), ('genuine','fraudulent'), ('genuine','genuine'), ('genuine','genuine')]:
            rows.append({'model': 'any:8b', 'classification': {'expected': expected, 'prediction': prediction}})
        score = classification_metrics(rows)['any:8b']
        self.assertEqual((score['tp'],score['fp'],score['tn'],score['fn']), (2,1,2,1))
        for field in ['precision','recall','f1','accuracy']:
            self.assertAlmostEqual(score[field], 2/3)

    def test_failed_run_counts_in_accuracy_without_invented_prediction(self):
        score = classification_metrics([{'model': 'any:8b',
            'classification': {'expected': 'fraudulent', 'prediction': None}}])['any:8b']
        self.assertEqual(score['failed'], 1)
        self.assertEqual(score['accuracy'], 0)
        self.assertIsNone(score['f1'])
