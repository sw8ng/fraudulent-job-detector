"""Shared posting-only model context and evaluation labels kept outside it."""

from pathlib import Path

POLICY_VERSION = 'content-binary-v15'
CONTENT_FIELDS = ('company', 'company_website', 'job_title', 'location', 'description',
    'company_description', 'raw_salary', 'qualifications', 'education_requirements',
    'experience_requirements', 'employment_type', 'benefits', 'responsibilities',
    'payment_request_text', 'sensitive_information_request_text', 'raw_posting_text',
    'input_limitations', 'recruiter_name', 'posting_organization', 'claimed_employer',
    'posting_organization_quote', 'claimed_employer_quote', 'recruitment_type')


def model_posting(job):
    posting = {key: job[key] for key in CONTENT_FIELDS if key in job}
    text = posting.get('raw_posting_text')
    if isinstance(text, str):
        lines = []
        embedded_links = False
        for line in text.splitlines():
            if line.startswith('Embedded PDF links (page destinations; labels may be unavailable):'):
                embedded_links = True
                continue
            if embedded_links and line.startswith(('http://', 'https://', 'mailto:', 'tel:')):
                continue
            if line.strip():
                embedded_links = False
            lines.append(line)
        posting['raw_posting_text'] = '\n'.join(lines)
    return posting


def employer_target(job):
    """Use a quoted employer claim; old inputs retain their company target."""
    name = job.get('claimed_employer')
    quote = job.get('claimed_employer_quote')
    text = job.get('raw_posting_text') or job.get('description') or ''
    def normalize(value):
        return ' '.join(str(value or '').lower().split())
    if name and quote and normalize(name) in normalize(quote) and normalize(quote) in normalize(text):
        return {'name': name, 'role': 'claimed_employer', 'quote': quote}
    # An explicit unknown employer in the new schema must not become the agency.
    if 'claimed_employer' in job:
        role = 'undisclosed_employer' if not name else 'unsupported_employer_claim'
        return {'name': None, 'role': role, 'quote': None}
    return {'name': job.get('company'), 'role': 'legacy_company', 'quote': None}


def reference_label_details(job, source=None):
    """User filename labels are evaluation metadata, separate from model input."""
    for value in (source, job.get('source_file')):
        if value:
            name = Path(str(value).replace('\\', '/')).name
            if name.startswith('L_'):
                return 'genuine', 'User-supplied L_ source prefix'
            if name.startswith('F_'):
                return 'fraudulent', 'User-supplied F_ source prefix'
    return None, None


def reference_label(job, source=None):
    return reference_label_details(job, source)[0]
