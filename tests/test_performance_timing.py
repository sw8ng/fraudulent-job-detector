import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from performance_view import timing_parts


class TimingOrderTests(unittest.TestCase):
    def test_recorded_search_and_worker_overhead_are_separate(self):
        run = {'seconds': 70, 'model_calls': [
            {'stage': 'content_analysis', 'seconds': 3},
            {'stage': 'company_selection', 'seconds': 2},
            {'stage': 'final_assessment', 'seconds': 3}]}
        parts = timing_parts(run, [], company_search=True,
            steps=[{'stage': 'company_search', 'seconds': 60}], workflow_seconds=68.5)
        self.assertEqual([part['name'] for part in parts], ['content_analysis', 'company_search',
            'company_selection', 'final_assessment', 'worker_overhead', 'unmeasured'])
        self.assertAlmostEqual(sum(part['seconds'] for part in parts), 70)
        self.assertEqual(parts[-2]['seconds'], 1.5)
        self.assertEqual(parts[-1]['seconds'], .5)

    def test_old_search_interval_is_explicitly_estimated(self):
        run = {'seconds': 70, 'model_calls': [
            {'stage': 'content_analysis', 'seconds': 3, 'started_at': 100},
            {'stage': 'final_assessment', 'seconds': 5, 'started_at': 163}]}
        parts = timing_parts(run, [], company_search=True, workflow_seconds=68.5)
        search = next(part for part in parts if part['name'] == 'company_search_estimated')
        self.assertEqual(search['seconds'], 60)
        self.assertIn('Estimated', search['label'])
        self.assertAlmostEqual(sum(part['seconds'] for part in parts), 70)

    def test_no_search_is_invented_without_lookup_or_timestamps(self):
        run = {'seconds': 70, 'model_calls': [
            {'stage': 'content_analysis', 'seconds': 3, 'started_at': 100},
            {'stage': 'final_assessment', 'seconds': 5, 'started_at': 163}]}
        self.assertFalse(any(part['name'].startswith('company_search') for part in timing_parts(run, [])))
        self.assertFalse(any(part['name'].startswith('company_search') for part in timing_parts(
            {'seconds': 70, 'model_calls': [{'stage': 'content_analysis', 'seconds': 3}]}, [], company_search=True)))

    def test_tools_follow_the_selection_that_requested_them(self):
        run = {"seconds": 10, "model_calls": [
            {"stage": "content_analysis", "seconds": 1},
            {"stage": "tool_selection", "seconds": 1},
            {"stage": "tool_selection", "seconds": 1},
            {"stage": "final_assessment", "seconds": 1}]}
        tools = [{"tool": "check_employer_association", "round": 1, "seconds": 2},
                 {"tool": "get_company_domain_info", "round": 2, "seconds": 2}]
        parts = timing_parts(run, tools)
        self.assertEqual([p["name"] for p in parts], ["content_analysis", "tool_selection",
            "check_employer_association", "tool_selection", "get_company_domain_info", "final_assessment", "unmeasured"])
        self.assertEqual(sum(p["seconds"] for p in parts), 10)

    def test_older_requests_without_rounds_are_matched(self):
        run = {"seconds": 4, "model_calls": [
            {"stage": "tool_selection", "seconds": 1, "raw_tool_calls": [{"name": "check_employer_association"}]},
            {"stage": "final_assessment", "seconds": 1}]}
        parts = timing_parts(run, [{"tool": "check_employer_association", "seconds": 2}])
        self.assertEqual([p["name"] for p in parts], ["tool_selection", "check_employer_association", "final_assessment"])

    def test_unknown_order_is_explicit_and_not_dropped(self):
        parts = timing_parts({"seconds": 3}, [{"tool": "check_employer_association", "seconds": 1}])
        self.assertIn("order unrecorded", parts[0]["label"])
        self.assertIn("Unattributed", parts[1]["label"])
