import json
import sys
import unittest
import copy
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))


class EvidenceFixTests(unittest.TestCase):
    def test_summary_cannot_authenticate_company_from_recorded_checks(self):
        from summary_grounding import observed_facts, summary_issues
        facts = observed_facts({'tool_calls': [], 'content_analysis': {'prediction': 'genuine', 'rationale': 'The posting describes ordinary duties.'}})
        self.assertTrue(summary_issues('The job posting is from a legitimate company.', facts))
        self.assertFalse(summary_issues('The evidence does not establish a legitimate company.', facts))

    def test_generation_schema_allows_only_recorded_finding_choices(self):
        from assess_job import final_assessment
        from jsonschema import validate, ValidationError
        job = {'job_title': 'Engineer'}
        investigation = {'tool_calls': [], 'employer_association': {
            'status': 'matching_posting_found', 'matches': [{'url': 'https://example.com/jobs/1'}]}}
        valid = {'prediction': 'genuine', 'explanation': 'A matching job was found.', 'findings': [
            {'id': 'job_match_found', 'quote': '', 'evidence_ids': ['association-1']}]}
        client = Mock()
        client.chat.return_value = SimpleNamespace(done_reason='stop', message=SimpleNamespace(content=json.dumps(valid)))
        final_assessment(job, investigation, model='test', client=client)
        schema = client.chat.call_args_list[0].kwargs['format']
        validate(valid, schema)
        with self.assertRaises(ValidationError):
            validate(dict(valid, findings=[{'id': 'job_match_found', 'quote': '', 'evidence_ids': ['invented']}]), schema)


    def test_location_variants_match_but_different_city_does_not(self):
        from job_evidence import location_matches
        self.assertTrue(location_matches('San Francisco, CA (Hybrid)', 'San Francisco, California, United States'))
        self.assertFalse(location_matches('San Francisco, CA', 'San Mateo, California'))

    def test_targeted_search_reads_same_company_job_not_snippet(self):
        from check_employer_association import check_employer_association
        def handler(request):
            html = ('<h1>Software Engineer</h1><p>San Francisco, California</p>'
                    if request.url.path == '/openings/123' else '<h1>Company</h1>')
            return httpx.Response(200, text=html, headers={'content-type': 'text/html'})
        searches = []
        def search(query):
            searches.append(query)
            return [{'url': 'https://example.com/openings/123', 'title': 'Software Engineer'},
                    {'url': 'https://imposter.org/jobs/123', 'title': 'Software Engineer'}]
        with httpx.Client(transport=httpx.MockTransport(handler)) as client, \
                patch('check_employer_association.validate_public_url'):
            result = check_employer_association('https://example.com/', 'Software Engineer',
                'San Francisco, CA', client=client, searcher=search)
        self.assertEqual(result['status'], 'matching_posting_found')
        self.assertIn('site:example.com', searches[0])
        self.assertFalse(any('imposter' in p['url'] for p in result['pages_checked']))
        self.assertTrue(result['searches'])


    def test_search_snippet_cannot_create_match_when_page_is_blocked(self):
        from check_employer_association import check_employer_association
        with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(403))) as client, \
                patch('check_employer_association.validate_public_url'):
            result = check_employer_association('https://example.com/', 'Engineer', 'San Francisco', client=client, respect_robots=False,
                searcher=lambda _: [{'url': 'https://example.com/jobs/1', 'description': 'Engineer San Francisco'}])
        self.assertNotEqual(result['status'], 'matching_posting_found')

    def test_targeted_careers_index_follows_exact_role_link(self):
        from check_employer_association import check_employer_association
        def handler(request):
            if request.url.path == '/index':
                text = '<h1>Careers</h1><a href="https://jobs.ashbyhq.com/acme/123">Software Engineer</a>'
            elif request.url.host == 'jobs.ashbyhq.com':
                text = '<h1>Software Engineer</h1><p>San Francisco, California</p>'
            else:
                text = '<h1>Company</h1>'
            return httpx.Response(200, text=text, headers={'content-type': 'text/html'})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client, \
                patch('check_employer_association.validate_public_url'):
            result = check_employer_association('https://example.com/', 'Software Engineer',
                'San Francisco, CA', client=client, respect_robots=False,
                searcher=lambda _: [{'url': 'https://example.com/index'}])
        self.assertEqual(result['matches'][0]['url'], 'https://jobs.ashbyhq.com/acme/123')
        self.assertFalse(result['verified'])



    def test_persistent_bad_findings_fall_back_without_fabricated_retention(self):
        from assess_job import final_assessment
        from saved_results import posting_fingerprint
        job = {'job_title': 'Engineer'}
        investigation = {'model': 'test', 'input_fingerprint': posting_fingerprint(job), 'tool_calls': [], 'content_analysis': {'prediction': 'genuine', 'rationale': 'The posting describes ordinary duties.'}}
        bad = {'prediction': 'genuine', 'explanation': 'Nothing found.', 'findings': [
            {'id': 'job_match_found', 'quote': '', 'evidence_ids': ['posting-1']}]}
        client = Mock()
        client.chat.return_value = SimpleNamespace(done_reason='stop', message=SimpleNamespace(content=json.dumps(bad)))
        assessment = final_assessment(job, investigation, model='test', client=client)
        self.assertEqual(assessment['findings'], [])
        self.assertEqual(investigation['summary_review']['status'], 'content_analysis_fallback')
        self.assertEqual(assessment['prediction'], 'genuine')




if __name__ == '__main__':
    unittest.main()
