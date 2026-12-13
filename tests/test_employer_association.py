import json
from types import SimpleNamespace
from unittest.mock import Mock
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_employer_association import check_employer_association
from model_client import MeasuredClient


class AssociationTests(unittest.TestCase):
    def test_tracking_variants_do_not_consume_page_budget(self):
        requested = []
        def handler(request):
            requested.append(str(request.url))
            if request.url.path == '/':
                html = '<a href="/careers?utm_source=a">Careers</a><a href="/careers?utm_source=b">Careers</a>'
            elif request.url.path == '/careers':
                html = '<a href="/positions">Open positions</a>'
            elif request.url.path == '/positions':
                html = '<a href="/jobs/1">Software Engineer</a>'
            else:
                html = '<h1>Software Engineer</h1><p>San Mateo, CA</p>'
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        result = self.check(handler)
        self.assertEqual(result["status"], "matching_posting_found")
        self.assertEqual(len(requested), 4)

    def test_jobs_in_hostname_alone_is_not_a_careers_link(self):
        requested = []
        def handler(request):
            requested.append(str(request.url))
            return httpx.Response(200, text='<h1>Company</h1><a href="https://bountyjobs.com/">Our partner BountyJobs</a>', headers={"content-type": "text/html"})
        self.check(handler)
        self.assertFalse(any('bountyjobs.com' in url for url in requested))
    def test_exact_job_link_prioritized_after_large_index(self):
        def handler(request):
            html = ('<h1>Software Engineer</h1><p>San Mateo, CA</p>' if request.url.path == '/target'
                    else ''.join(f'<a href="/jobs/{i}">Careers</a>' for i in range(20)) +
                    '<a href="/target">Software Engineer</a>')
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        result = self.check(handler)
        self.assertEqual(result["status"], "matching_posting_found")
        self.assertEqual(len(result["pages_checked"]), 2)

    def check(self, handler):
        with httpx.Client(transport=httpx.MockTransport(handler)) as client, patch("check_employer_association.validate_public_url"):
            return check_employer_association("https://example.com/", "Software Engineer", "San Mateo, CA", client=client, respect_robots=False)

    def test_linked_hiring_platform_match_is_not_identity_verification(self):
        def handler(request):
            html = ('<footer><a href="https://ats.example.org/jobs/1">Software Engineer</a></footer>' if request.url.host == "example.com"
                    else '<h1>Software Engineer</h1><p>San Mateo, CA</p>')
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        result = self.check(handler)
        self.assertEqual(result["status"], "matching_posting_found")
        self.assertEqual(len(result["pages_checked"]), 2)
        self.assertFalse(result["verified"])
        self.assertIn({"from_url": "https://example.com/", "to_url": "https://ats.example.org/jobs/1", "label": "Software Engineer"}, result["discovered_links"])

    def test_title_only_elsewhere_is_not_a_matching_posting(self):
        result = self.check(lambda _: httpx.Response(200, text='<h1>Our company</h1><p>Software Engineer San Mateo, CA</p>', headers={"content-type": "text/html"}))
        self.assertEqual(result["status"], "not_found_in_checked_pages")

    def test_blocked_page_is_could_not_check(self):
        result = self.check(lambda _: httpx.Response(403))
        self.assertEqual(result["status"], "could_not_check")

    def test_page_limit_and_location_mismatch(self):
        counter = []
        def handler(request):
            counter.append(str(request.url))
            html = '<h1>Software Engineer</h1><p>Austin, TX</p>' + ''.join(f'<a href="/jobs/{i}">Careers</a>' for i in range(10))
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        result = self.check(handler)
        self.assertEqual(result["status"], "not_found_in_checked_pages")
        self.assertEqual(len(counter), 4)

    def guide(self, answers):
        model = Mock()
        model.chat.side_effect = [SimpleNamespace(message=SimpleNamespace(content=json.dumps(a))) for a in answers]
        return {'model': 'any:8b', 'client': MeasuredClient(model), 'remaining': 4, 'errors': [],
                'posting': {'job_title': 'Software Engineer', 'location': 'San Mateo, CA',
                            'description': 'Build reliable software integration tests.'}}

    def test_model_ranking_reaches_engineering_with_same_page_budget(self):
        def handler(request):
            pages = {'/': '<a href="/careers">Careers</a>',
                '/careers': '<a href="/careers/military">Military</a><a href="/careers/stores">Stores</a><a href="/careers/engineering">Engineering</a>',
                '/careers/engineering': '<a href="/jobs/1">Software Engineer</a>',
                '/jobs/1': '<h1>Software Engineer</h1><p>San Mateo, CA</p>'}
            return httpx.Response(200, text=pages.get(request.url.path, '<h1>Department</h1>'), headers={'content-type': 'text/html'})
        baseline = self.check(handler)
        self.assertEqual(baseline['status'], 'not_found_in_checked_pages')
        guide = self.guide([{'candidate_ids': [2, 0, 1]}])
        with httpx.Client(transport=httpx.MockTransport(handler)) as connection, patch('check_employer_association.validate_public_url'):
            result = check_employer_association('https://example.com', 'Software Engineer', 'San Mateo, CA',
                client=connection, respect_robots=False, guide=guide)
        self.assertEqual(result['status'], 'matching_posting_found')
        self.assertEqual(len(result['pages_checked']), 4)
        self.assertIn('/careers/engineering', result['pages_checked'][2]['url'])
        self.assertEqual(result['guidance_model_calls'][0]['stage'], 'careers_link_selection')

    def test_invalid_link_id_uses_existing_order(self):
        guide = self.guide([{'candidate_ids': [999]}])
        from check_employer_association import rank_careers_links
        links = [('https://example.com/careers/stores', 'Stores'), ('https://example.com/jobs/engineering', 'Engineering')]
        result = {'guidance': []}
        self.assertEqual(rank_careers_links(links, guide, result), links)
        self.assertEqual(len(guide['errors']), 1)

    def test_semantic_match_requires_same_record_quotes_and_location(self):
        from check_employer_association import compare_job_page
        for location, duty, accepted in [('San Mateo, CA', 'Build reliable software integration tests for devices.', True),
                ('Austin, TX', 'Build reliable software integration tests for devices.', False),
                ('San Mateo, CA', 'Invented duties never found on this page.', False)]:
            guide = self.guide([{'same_role': True, 'title_quote': 'Engineer, Software',
                'location_quote': location, 'duty_quote': duty}])
            result = {'guidance': [], 'matches': []}
            compare_job_page(guide, result, 'https://example.com/jobs/1', ['Engineer, Software'], [],
                'Engineer, Software. San Mateo, CA. Build reliable software integration tests for devices.')
            self.assertEqual(bool(result['matches']), accepted)

    def test_model_cannot_combine_quotes_across_job_records(self):
        from check_employer_association import compare_job_page
        answer = {'same_role': True, 'title_quote': 'Engineer, Software', 'location_quote': 'San Mateo, CA',
                  'duty_quote': 'Build reliable software integration tests for devices.'}
        guide = self.guide([answer, answer])
        jobs = [{'title': 'Engineer, Software', 'jobLocation': 'Austin, TX', 'description': answer['duty_quote']},
                {'title': 'Accountant', 'jobLocation': 'San Mateo, CA', 'description': 'Manage accounting records.'}]
        result = {'guidance': [], 'matches': []}
        compare_job_page(guide, result, 'https://example.com/jobs', [], jobs, '')
        self.assertEqual(result['matches'], [])

    def test_guidance_budget_stops_calls(self):
        from check_employer_association import rank_careers_links
        guide = self.guide([])
        guide['remaining'] = 0
        links = [('https://example.com/careers/stores', 'Stores'), ('https://example.com/jobs/engineering', 'Engineering')]
        self.assertEqual(rank_careers_links(links, guide, {'guidance': []}), links)
        guide['client'].client.chat.assert_not_called()

    def test_blocked_department_does_not_stop_other_discovered_links(self):
        def handler(request):
            if request.url.path == '/':
                return httpx.Response(200, text='<a href="/careers/blocked">Department A</a><a href="/careers/good">Department B</a>', headers={'content-type': 'text/html'})
            if request.url.path.endswith('blocked'):
                return httpx.Response(403)
            return httpx.Response(200, text='<h1>Software Engineer</h1><p>San Mateo, CA</p>', headers={'content-type': 'text/html'})
        result = self.check(handler)
        self.assertEqual(result['status'], 'matching_posting_found')
        self.assertEqual(result['errors'][0]['http_status'], 403)
        self.assertEqual(result['matches'][0]['url'], 'https://example.com/careers/good')

    def adaptive_result(self):
        return {'company_website': 'https://example.com', 'pages_checked': [{'url': 'https://example.com/'}],
                'errors': [], 'searches': [], 'matches': [], 'discovered_links': [], 'guidance': []}

    def action(self, action, terms='', candidate=-1):
        return {'action': action, 'terms': terms, 'candidate_id': candidate, 'scope_id': 0}

    def adaptive_check(self, answers, search, result=None, matching=True):
        from check_employer_association import targeted_job_search
        guide = self.guide(answers)
        result = result or self.adaptive_result()
        requests = []
        def handler(request):
            requests.append(str(request.url))
            html = '<h1>Software Engineer</h1><p>San Mateo, CA</p>' if matching else '<h1>Company</h1>'
            return httpx.Response(200, text=html, headers={'content-type': 'text/html'})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client, patch('check_employer_association.validate_public_url'):
            targeted_job_search(result, 'Software Engineer', 'San Mateo, CA', client, search, None, [], guide)
        return result, guide, requests

    def test_adaptive_search_then_model_selects_relevant_result(self):
        search = Mock(return_value=[{'url': 'https://example.com/marketing', 'title': 'Marketing'},
                                    {'url': 'https://example.com/jobs/engineer', 'title': 'Software Engineer'}])
        result, guide, requests = self.adaptive_check([
            self.action('search', 'Software Engineer platform San Mateo'), self.action('read', candidate=1)], search)
        self.assertEqual(result['status'], 'matching_posting_found')
        self.assertEqual(requests, ['https://example.com/jobs/engineer'])
        search.assert_called_once_with('site:example.com Software Engineer platform San Mateo')
        self.assertEqual([a['action'] for a in result['investigation_actions']], ['search', 'read'])
        self.assertTrue(all(a['selection'] == 'model' for a in result['investigation_actions']))
        self.assertEqual(guide['client'].calls[0]['stage'], 'careers_investigation_planning')

    def test_adaptive_query_changes_after_search_failure(self):
        search = Mock(side_effect=[ValueError('Search unavailable'), [{'url': 'https://example.com/jobs/1'}]])
        result, guide, requests = self.adaptive_check([
            self.action('search', 'Software Engineer San Mateo'),
            self.action('search', 'Software Engineer platform'), self.action('read', candidate=0)], search)
        self.assertEqual(result['status'], 'matching_posting_found')
        self.assertEqual(search.call_count, 2)
        self.assertNotEqual(search.call_args_list[0].args, search.call_args_list[1].args)
        state = json.loads(guide['client'].client.chat.call_args_list[1].kwargs['messages'][1]['content'])
        self.assertIn('unavailable', state['recent_errors'][0]['message'])
        self.assertEqual(state['remaining_budget']['searches'], 1)

    def test_repeated_query_is_rejected_without_repeat_request(self):
        search = Mock(side_effect=[[], [{'url': 'https://example.com/jobs/1'}]])
        result, _, _ = self.adaptive_check([
            self.action('search', 'Software Engineer platform'),
            self.action('search', 'Software Engineer platform'), self.action('read', candidate=0)], search)
        self.assertEqual(search.call_count, 2)
        self.assertNotEqual(search.call_args_list[0].args, search.call_args_list[1].args)
        self.assertTrue(any(a['action'] == 'rejected' for a in result['investigation_actions']))
        self.assertEqual(result['status'], 'matching_posting_found')

    def test_untrusted_search_results_are_not_fetched_or_counted_as_matches(self):
        search = Mock(return_value=[{'url': 'https://example.com.attacker.net/jobs/1', 'title': 'Software Engineer San Mateo'},
            {'url': 'https://jobs.other.net/company/jobs/1', 'title': 'Software Engineer'}])
        result, _, requests = self.adaptive_check([
            self.action('search', 'Software Engineer'), self.action('finish')], search)
        self.assertEqual(requests, [])
        self.assertEqual(result['matches'], [])
        self.assertEqual(result['investigation_actions'][-1]['action'], 'finish')

    def test_invalid_read_id_falls_back_to_known_candidate(self):
        search = Mock(return_value=[{'url': 'https://example.com/jobs/1'}])
        result, guide, requests = self.adaptive_check([
            self.action('search', 'Software Engineer'), self.action('read', candidate=999)], search)
        self.assertEqual(requests, ['https://example.com/jobs/1'])
        self.assertEqual(result['status'], 'matching_posting_found')
        self.assertEqual(len(guide['errors']), 1)
        self.assertEqual(result['investigation_actions'][-1]['selection'], 'fallback')

    def test_adaptive_actions_keep_search_and_fetch_budgets_when_model_unavailable(self):
        search = Mock(return_value=[{'url': f'https://example.com/jobs/{i}'} for i in range(10)])
        result, _, requests = self.adaptive_check([], search, matching=False)
        self.assertLessEqual(search.call_count, 2)
        self.assertEqual(len(requests), 3)
        self.assertEqual(len(set(requests)), 3)
        self.assertEqual(result['matches'], [])

    def test_model_can_read_discovered_link_without_search(self):
        result = self.adaptive_result()
        result['discovered_links'] = [{'to_url': 'https://example.com/jobs/1', 'label': 'Software Engineer'}]
        search = Mock()
        result, _, requests = self.adaptive_check([self.action('read', candidate=0)], search, result)
        search.assert_not_called()
        self.assertEqual(result['status'], 'matching_posting_found')

    def test_model_can_finish_without_inventing_findings(self):
        search = Mock()
        result, _, requests = self.adaptive_check([self.action('finish')], search)
        self.assertEqual(requests, [])
        self.assertEqual(result['matches'], [])
        search.assert_not_called()

    def test_redirect_alias_is_not_offered_as_an_unread_candidate(self):
        result = self.adaptive_result()
        result['pages_checked'].append({'requested_url': 'https://example.com/content/careers/tech',
            'url': 'https://example.com/careers/tech'})
        result['discovered_links'] = [
            {'to_url': 'https://example.com/content/careers/tech', 'label': 'Technology'},
            {'to_url': 'https://example.com/jobs/engineer', 'label': 'Software Engineer'}]
        search = Mock()
        result, guide, requests = self.adaptive_check([self.action('read', candidate=0)], search, result)
        self.assertEqual(requests, ['https://example.com/jobs/engineer'])
        state = json.loads(guide['client'].client.chat.call_args.kwargs['messages'][1]['content'])
        self.assertEqual(len(state['candidates']), 1)
        search.assert_not_called()

    def test_malformed_search_url_does_not_abort_investigation(self):
        search = Mock(return_value=[{'url': 'https://'}, {'url': 'https://example.com:invalid/jobs'},
                                    {'url': 'https://example.com/jobs/1'}])
        result, _, requests = self.adaptive_check([
            self.action('search', 'Software Engineer'), self.action('read', candidate=0)], search)
        self.assertEqual(requests, ['https://example.com/jobs/1'])
        self.assertEqual(result['status'], 'matching_posting_found')

    def test_no_search_when_no_page_read_budget_remains(self):
        result = self.adaptive_result()
        result['discovered_links'] = [{'to_url': f'https://example.com/jobs/{i}', 'label': 'Department'} for i in range(4)]
        search = Mock(return_value=[])
        result, _, requests = self.adaptive_check([self.action('read', candidate=0)] * 3,
            search, result, matching=False)
        self.assertEqual(len(requests), 3)
        search.assert_not_called()

    def test_new_search_results_are_not_hidden_by_old_navigation_links(self):
        result = self.adaptive_result()
        result['discovered_links'] = [{'to_url': f'https://example.com/careers/department/{i}',
            'label': 'Department'} for i in range(30)]
        search = Mock(return_value=[{'url': 'https://example.com/jobs/target', 'title': 'Software Engineer'}])
        result, guide, requests = self.adaptive_check([
            self.action('search', 'Software Engineer'), self.action('read', candidate=0)], search, result)
        self.assertEqual(requests, ['https://example.com/jobs/target'])
        state = json.loads(guide['client'].client.chat.call_args.kwargs['messages'][1]['content'])
        self.assertEqual(state['candidates'][0]['url'], 'https://example.com/jobs/target')

    def test_guidance_keeps_the_assessment_context_size(self):
        from check_employer_association import rank_careers_links
        guide = self.guide([{'candidate_ids': [1]}])
        rank_careers_links([('https://example.com/careers/stores', 'Stores'),
            ('https://example.com/careers/engineering', 'Engineering')], guide, {'guidance': []})
        self.assertEqual(guide['client'].client.chat.call_args.kwargs['options']['num_ctx'], 32768)


if __name__ == "__main__":
    unittest.main()
