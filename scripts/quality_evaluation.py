"""Source-backed finding validation and classification scoring."""

import json
import re
from pathlib import Path
from saved_results import posting_fingerprint
from posting_policy import reference_label_details

FINDING_IDS = ['company_registration_observed', 'applicant_payment_request',
               'job_match_found', 'role_compensation_conflict']

FINDINGS_SCHEMA = {"type": "array", "maxItems": 4, "items": {
    "type": "object", "additionalProperties": False,
    "properties": {"id": {"type": "string", "enum": FINDING_IDS},
                   "quote": {"type": "string"},
                   "evidence_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                                    "items": {"type": "string"}}},
    "required": ["id", "quote", "evidence_ids"]}}


def normalized(text):
    return " ".join(text.casefold().split())


def evidence_text(source):
    data = source.get("evidence", {})
    if isinstance(data, dict):
        return str(data.get("text") or data.get("quote") or "")
    return ""


def finding_supported(report, finding):
    """Validate the typed fact and its own evidence, not just the presence of a tag."""
    sources = {source["id"]: source for source in report.get("evidence_sources", [])}
    ids = finding.get("evidence_ids", [])
    if not ids or any(identifier not in sources for identifier in ids):
        return False
    cited = [sources[identifier] for identifier in ids]
    quote = finding.get("quote", "")
    if not cited:
        return False
    if quote and not any(normalized(quote) in normalized(evidence_text(source)) for source in cited):
        return False
    for source in cited:
        kind, data = source.get("type"), source.get("evidence", {})
        name = finding.get("id")
        if name == "job_match_found" and kind == "employer_association":
            if data.get("status") == "matching_posting_found" and data.get("matches"):
                return True
        if name == "company_registration_observed" and kind == "company_domain_registration":
            if data.get("lookup_success") and data.get("domain_created"):
                return True
        if name == "applicant_payment_request" and kind == "quoted_content_observation":
            if quote and data.get("assessment") == "concern" and data.get("category") == "payment":
                return True
        if name == 'role_compensation_conflict' and kind == 'quoted_content_observation':
            # This checks the topic of the quoted evidence, not whether the job is fraudulent.
            earnings_quote = re.search(r'\b(?:salary|salaries|compensation|earnings|income|commissions?|bonus|bonuses|wages?|stipends?|remuneration)\b', quote, re.I)
            if earnings_quote and data.get('assessment') == 'concern' and data.get('category') == 'role_compensation':
                return True
    return False


def classification_metrics(runs):
    """Binary classification, with failed attempts retained in overall accuracy."""
    scores = {}
    for row in runs:
        result = row.get('classification')
        if not result or not result.get('expected'):
            continue
        score = scores.setdefault(row.get('comparison_group', row['model']), dict(tp=0, fp=0, tn=0, fn=0, total=0, scored=0, failed=0))
        score['total'] += 1
        if result.get('prediction') not in ('genuine', 'fraudulent'):
            score['failed'] += 1
            continue
        score['scored'] += 1
        positive = result['prediction'] == 'fraudulent'
        actual = result['expected'] == 'fraudulent'
        score[('tp' if actual else 'fp') if positive else ('fn' if actual else 'tn')] += 1
    for score in scores.values():
        tp, fp, fn = score['tp'], score['fp'], score['fn']
        score['precision'] = tp / (tp + fp) if tp + fp else None
        score['recall'] = tp / (tp + fn) if tp + fn else None
        score['f1'] = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None
        score['accuracy'] = (tp + score['tn']) / score['total'] if score['total'] else None
    return scores






def attach_classification(experiment, folder):
    """Attach source-label comparisons after inference; never label model input."""
    experiment.pop('ground_truth_csv', None)
    for case in experiment['cases']:
        label, source = reference_label_details(case['job'], case['source'])
        case['reference_label'] = label
        case['label_source'] = source
    cases = {case['source']: case for case in experiment['cases']}
    for row in experiment['runs']:
        case = cases.get(row.get('source'))
        if case is None:
            matches = [item for item in cases.values() if item['name'] == row.get('case')]
            if len(matches) != 1:
                continue
            case = matches[0]
        fallback, fallback_source = reference_label_details(case['job'], case['source'])
        expected = fallback
        label_source = fallback_source
        prediction = row.get('risk') if row.get('status') == 'completed' and row.get('risk') in ('genuine', 'fraudulent') else None
        if expected is None:
            row['classification'] = {'expected': None, 'prediction': prediction, 'correct': None}
            continue
        filename = row.get('report', '')
        if row.get('status') == 'completed' and filename and Path(filename).name == filename:
            report = json.loads((Path(folder) / filename).read_text(encoding='utf-8'))
            if report['investigation'].get('input_fingerprint') != case.get('input_fingerprint', posting_fingerprint(case['job'])):
                raise ValueError('Saved classification input mismatch')
            prediction = report['assessment'].get('prediction')
        row['classification'] = {'expected': expected, 'prediction': prediction,
            'correct': prediction == expected if prediction and expected else None,
            'label_source': label_source}
    experiment['classification_metrics'] = classification_metrics(experiment['runs'])
    return experiment
