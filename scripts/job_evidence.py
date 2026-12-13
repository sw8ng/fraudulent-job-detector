"""Extract narrowly supported job facts without assigning fraud or identity labels."""

import json
import re
from html import unescape
from urllib.parse import urlsplit, parse_qs

from bs4 import BeautifulSoup


def url_job_id(url):
    """Read a job-path ID, keeping job-board identifiers out of employer evidence."""
    parsed = urlsplit(url or '')
    host = (parsed.hostname or '').lower()
    if any(host == board or host.endswith('.' + board)
           for board in ('linkedin.com', 'indeed.com', 'ziprecruiter.com', 'buildsubmarines.com')):
        return None
    if host == 'jobs.ashbyhq.com':
        parts = parsed.path.strip('/').split('/')
        if len(parts) == 2 and re.fullmatch(r'[a-fA-F0-9-]{36}', parts[1]):
            return parts[1]
    match = re.search(r'/(?:jobs?|positions?|listing)/(?:[^/]+/)*([A-Za-z0-9-]+?)/?$', parsed.path)
    if match and re.fullmatch(r'(?:[A-Za-z]{0,8}\d{3,}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})', match[1]):
        return match[1]
    return None


def posting_identifiers(posting):
    """Separate board IDs from employer IDs supported by links or explicit labels."""
    employer = []
    def add(value, source):
        if value and not any(item['value'].casefold() == value.casefold() for item in employer):
            employer.append({'value': value, 'source': source})
    url = posting.get('application_url') or ''
    # Decode only LinkedIn's explicit outbound URL field, without visiting it.
    parsed = urlsplit(url)
    if (parsed.hostname or '').lower() in ('www.linkedin.com', 'linkedin.com') and parsed.path == '/safety/go/':
        url = parse_qs(parsed.query).get('url', [''])[0]
    add(url_job_id(url), 'application_url')
    text = '\n'.join(str(posting.get(key) or '') for key in
                     ('description', 'responsibilities', 'qualifications', 'raw_posting_text'))
    for match in re.finditer(r'\b(?:requisition\s*(?:id|number|code|#)|job\s*(?:id|number|code|#))\s*[:#-]?\s*([A-Za-z0-9-]{3,80})\b', text, re.I):
        if any(char.isdigit() for char in match[1]):
            add(match[1], 'explicit_posting_label')
    supplied = posting.get('job_id')
    # An unqualified legacy job_id stays unclassified unless corroborated above.
    return {'employer': employer, 'legacy_job_id': supplied,
            'source_listing_id': supplied if str(posting.get('source_website') or '').casefold() == 'linkedin' else None,
            'source_listing_website': posting.get('source_website'),
            'legacy_id_scope': 'employer' if supplied and any(item['value'].casefold() == str(supplied).casefold() for item in employer) else 'unconfirmed'}


def identifier_match(expected, url, jobs, text=''):
    """Exact ID equality only; missing IDs are an optional, neutral result."""
    observed = []
    value = url_job_id(url)
    if value:
        observed.append(value)
    for job in jobs:
        identifier = job.get('identifier')
        if isinstance(identifier, dict):
            identifier = identifier.get('value')
        if isinstance(identifier, (str, int)):
            observed.append(str(identifier))
    # Explicit labels only: arbitrary numbers in descriptions are not identifiers.
    observed.extend(item['value'] for item in posting_identifiers({'description': text})['employer'])
    matched = [item for item in expected if item['value'].casefold() in {v.casefold() for v in observed}]
    return {'status': 'matched' if matched else 'not_established', 'matched': matched,
            'observed_ids': observed, 'affects_risk_when_missing': False}


def normalized(text):
    return ' '.join(re.findall(r'\w+', str(text or '').casefold()))


def location_matches(expected, observed):
    """Normalize common location formatting; never match on state alone."""
    if not expected:
        return True
    expected = re.sub(r'\([^)]*\)', '', expected)
    city = normalized(expected.split(',')[0])
    return bool(city and (' ' + city + ' ') in (' ' + normalized(observed) + ' '))


def title_matches(expected, observed):
    left, right = normalized(expected), normalized(observed)
    return bool(left and right and (' ' + left + ' ') in (' ' + right + ' '))


def structured_jobs(soup):
    """Read JobPosting JSON-LD, including arrays/graphs; never run page scripts."""
    jobs = []
    pending = []
    for tag in soup.find_all('script', type='application/ld+json')[:20]:
        try:
            pending.append(json.loads(tag.string or tag.get_text()))
        except (ValueError, TypeError):
            continue
    inspected = 0
    while pending and inspected < 500:
        item = pending.pop()
        inspected += 1
        if isinstance(item, list):
            pending.extend(item[:100])
        elif isinstance(item, dict):
            kind = item.get('@type', [])
            if kind == 'JobPosting' or isinstance(kind, list) and 'JobPosting' in kind:
                job = {key: item[key] for key in ('title', 'description', 'identifier',
                    'hiringOrganization', 'jobLocation', 'jobLocationType', 'validThrough',
                    'datePosted', 'url') if key in item}
                jobs.append(job)
            else:
                pending.extend(v for v in item.values() if isinstance(v, (dict, list)))
    return jobs[:20]


def job_text(job):
    description = BeautifulSoup(unescape(unescape(str(job.get('description') or ''))), 'html.parser').get_text(' ', strip=True)
    location = job.get('jobLocation') or job.get('location') or ''
    return '\n'.join([str(job.get('title') or ''), str(location), description]).strip()
