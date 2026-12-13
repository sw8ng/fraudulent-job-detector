"""Build scoped claim results from actual tool evidence."""

from job_evidence import posting_identifiers
from posting_policy import reference_label





def build_report(job, assessment, investigation):
    sources = []
    findings = {"suspicious": [], "supporting": []}

    def evidence(identifier, kind, data, url=None):
        sources.append({"id": identifier, "type": kind, "url": url, "evidence": data})
        return identifier

    def claim(status, reason, ids=None):
        return {"status": status, "reason": reason, "evidence_ids": ids or []}

    evidence("posting-1", "supplied_posting", {
        key: job.get(key) for key in ("source_file", "company", "job_title", "location", "company_website", "application_url",
            "posting_organization", "claimed_employer", "recruitment_type", "posting_organization_quote", "claimed_employer_quote")}, job.get("source_url"))
    checks = {
        "company_domain_registration": claim("not_checked", "Company-domain registration was not checked."),
        "job_on_company_careers_page": claim("not_checked", "Employer association was not executed."),
    }
    lookup = investigation.get("company_lookup")
    if lookup:
        evidence("company-search-1", "company_discovery", lookup)
    content = investigation.get("content_analysis") or {}
    for index, observation in enumerate(content.get("observations", []), 1):
        identifier = evidence(f"content-{index}", "quoted_content_observation", observation)
        if observation.get("assessment") == "concern":
            findings["suspicious"].append({"finding": observation["interpretation"], "evidence_ids": [identifier]})
    association = investigation.get("employer_association") or {}
    if association.get("status") not in (None, "not_requested"):
        evidence("association-1", "employer_association", association, association.get("company_website"))
        if association.get("status") == "matching_posting_found" and association.get("matches"):
            reason = "A matching heading/location was found on the candidate site or a hiring page linked from it; employer identity remains unverified."
            checks["job_on_company_careers_page"] = claim("supported", reason, ["association-1"])
            findings["supporting"].append({"finding": reason, "evidence_ids": ["association-1"]})
        else:
            checks["job_on_company_careers_page"] = claim("unresolved", "The bounded check did not establish a match (" + str(association.get("status")) + "); absence or failed access is not a contradiction.", ["association-1"])
    for index, call in enumerate(investigation.get("tool_calls", []), 1):
        if call.get("tool") == "get_company_domain_info":
            result = call.get("evidence", {})
            identifier = evidence(f"company-domain-{index}", "company_domain_registration", result, result.get("rdap_source_url"))
            if result.get("lookup_success") and result.get("domain_created"):
                checks["company_domain_registration"] = claim("supported", "Registry evidence returned a registration date for " + str(result.get("domain")) + ": " + str(result["domain_created"]) + ". This is domain history, not the company's founding date or identity verification.", [identifier])
            elif checks["company_domain_registration"]["status"] != "supported":
                checks["company_domain_registration"] = claim("not_checked" if result.get("error") else "unresolved", "Registration date was not established; lookup failure is not fraud evidence.", [identifier])
            continue
    for name in ("company_domain_registration",):
        check = checks[name]
        if check["status"] == "supported":
            findings["supporting"].append({"finding": check["reason"], "evidence_ids": check["evidence_ids"]})
    unresolved = [{"claim": name, "status": check["status"], "reason": check["reason"], "evidence_ids": check["evidence_ids"]}
                  for name, check in checks.items() if check["status"] == "unresolved"]
    not_checked = [{"claim": name, "status": check["status"], "reason": check["reason"], "evidence_ids": check["evidence_ids"]}
                   for name, check in checks.items() if check["status"] == "not_checked"]
    action = ("Pause the application and independently verify the employer before paying or sharing sensitive information."
              if findings["suspicious"] else
              "Confirm the posting and application destination through an independently established employer channel before sharing sensitive information. This assessment does not verify legitimacy.")
    report = {"assessment": {"risk_level": assessment.get("risk_level"), "summary": assessment["explanation"]},
              "claim_checks": checks, "key_findings": findings, "unresolved": unresolved, "not_checked": not_checked,
              "evidence_sources": sources, "recommended_action": action,
              "candidate_company_website": investigation.get("company_website_used"),
              "job_identifiers": posting_identifiers(job),
              "verification_limits": ["Company identity, website ownership and recruiter identity are not independently authenticated by these tools. Supported results apply only to the specific claims above."],
              "investigation": investigation}
    if 'prediction' in assessment:
        report['assessment'].pop('risk_level', None)
        report['assessment']['prediction'] = assessment['prediction']
        expected = reference_label(job)
        report['evaluation'] = {'reference_label': expected,
            'label_source': ('User-supplied L_ source prefix' if expected == 'genuine' else 'User-supplied F_ source prefix') if expected else None,
            'prediction': assessment['prediction'],
            'correct': assessment['prediction'] == expected if expected and assessment['prediction'] else None,
            'label_excluded_from_model': True}
        report['assessment_schema_version'] = 3
    validate_evidence_references(report)
    if (investigation.get("summary_review") or {}).get("status") == "factual_fallback":
        report["findings_status"] = "unavailable_after_factual_fallback"
    if "findings" in assessment:
        # Preserve model output for evaluation; never add tags from tool results.
        report["assessment"]["findings"] = assessment["findings"]
        report["assessment_schema_version"] = 3 if 'prediction' in assessment else 2
    report['conclusion'] = evidence_conclusion(job, report)
    validate_evidence_references(report)
    return report


def evidence_conclusion(job, report):
    """Report useful match/availability facts independently of the model risk label."""
    availability = {'status': 'unknown', 'reason': 'Available evidence does not establish posting availability.', 'evidence_ids': []}
    match = {'status': 'not_established', 'reason': 'A matching employer-linked posting was not established.', 'evidence_ids': []}
    for source in report['evidence_sources']:
        if source['type'] == 'employer_association' and source['evidence'].get('status') == 'matching_posting_found' and source['evidence'].get('matches'):
            match = {'status': 'employer_linked_match',
                     'identifier_checks': [item.get('identifier_check') for item in source['evidence']['matches'] if item.get('identifier_check')], 'reason': 'A matching title/location was found within the candidate company or its linked careers path; identity remains unverified.', 'evidence_ids': [source['id']]}
    return {'posting_match': match, 'availability': availability,
            'risk': {'status': report['assessment'].get('prediction', report['assessment'].get('risk_level')), 'reason': report['assessment']['summary']},
            'identity_authenticated': False}


def validate_evidence_references(report):
    ids = {source["id"] for source in report["evidence_sources"]}
    if len(ids) != len(report["evidence_sources"]):
        raise ValueError("Duplicate evidence source IDs")
    entries = list(report["claim_checks"].values()) + report["unresolved"] + report.get("not_checked", [])
    entries += report.get("assessment", {}).get("findings", [])
    conclusion = report.get('conclusion') or {}
    entries += [conclusion[key] for key in ('availability', 'posting_match') if key in conclusion]
    entries += report["key_findings"]["suspicious"] + report["key_findings"]["supporting"]
    for entry in entries:
        if any(identifier not in ids for identifier in entry["evidence_ids"]):
            raise ValueError("Assessment references an unknown evidence source")
