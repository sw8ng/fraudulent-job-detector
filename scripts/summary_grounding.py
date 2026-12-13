"""Scope observed facts and check a few mechanically verifiable summary errors."""

import re
from check_employer_association import page_key


def observed_facts(investigation):
    association = investigation.get("employer_association") or {}
    website = investigation.get("company_website_used")
    website_statuses = [p["http_status"] for p in association.get("pages_checked", [])
                        if p.get("http_status") and website and page_key(p["url"]) == page_key(website)]
    return {"content_concern_quotes": [item["quote"] for item in (investigation.get("content_analysis") or {}).get("observations", [])
                                       if item.get("assessment") == "concern" and item.get("quote")],
            "company_website_http_statuses": website_statuses,
            "company_domain_observations": [call["evidence"] for call in investigation.get("tool_calls", [])
                if call.get("tool") == "get_company_domain_info" and not call.get("evidence", {}).get("error")],
            "association_page_results": association.get("pages_checked", []),
            "association_page_errors": association.get("errors", []),
            "company_website_is_unverified": True,
            "company_website_used": investigation.get("company_website_used"),
            "association_status": association.get("status", "not_requested"),
            "association_pages_checked": [p["url"] for p in association.get("pages_checked", [])],
            "association_matches": association.get("matches", [])}


def summary_issues(summary, facts):
    issues = []
    if facts.get('company_website_is_unverified', True):
        pattern = (r'\blegitimate\s+(?:company|employer|recruitment practice)\b|'
                   r'\b(?:company|employer|posting|job)\s+is\s+(?:verified|authentic|legitimate)\b|'
                   r'\b(?:supporting|supports|establishing|establishes|proving|proves|confirming|confirms)\s+'
                   r'(?:the\s+)?(?:domain|company|employer|recruiter|posting)\s+(?:legitimacy|authenticity)\b')
        for match in re.finditer(pattern, summary, re.I):
            preceding = summary[max(0, match.start() - 60):match.start()]
            if not re.search(r'\b(?:no|not|never|cannot|without|whether|unclear|unknown|if)\b[^.!?]*$', preceding, re.I):
                issues.append('The recorded checks do not independently authenticate the employer or posting.')
                break
    if any(200 <= code < 300 for code in facts.get("company_website_http_statuses", [])):
        pattern = r"\b(?:company\s+(?:website|site|homepage)|homepage)\b([^.!?;]{0,120})\b(?:404|unavailable|inaccessible)\b([^.!?;]{0,80})"
        if any(not re.search(r"\bcareers?\b|/jobs|\bpaths\b|\bapplication\b", match.group(1) + match.group(2), re.I)
               for match in re.finditer(pattern, summary, re.I)):
            issues.append("The candidate company webpage was successfully read; errors on application or careers paths must not be attributed to that webpage.")
    if facts.get("association_status") in (None, "not_requested") and re.search(r"\bno\b[^.!?]{0,80}\b(?:job listing|matching (?:job|posting))\b[^.!?]{0,30}\bfound\b", summary, re.I):
        issues.append("No employer-association check ran; do not describe an unperformed search as a missing job match.")
    for match in re.finditer(r"\bdefinitive\b[^.!?]{0,40}\b(?:fraud|scam)\b", summary, re.I):
        preceding = summary[max(0, match.start() - 40):match.start()]
        if not re.search(r"\b(?:no|not|without|absence of|lack of)\b[^.!?]*$", preceding, re.I):
            issues.append("Describe observed requests and assessed risk without claiming definitive proof of fraud.")
            break
    for match in re.finditer(r"\b(?:official|verified|legitimate|trusted|authentic)\s+(?:company\s+)?(?:site|website|domain)\b", summary, re.I):
        preceding = summary[max(0, match.start() - 50):match.start()]
        if not re.search(r"\b(?:no|not|never|without|unverified|absence of|lack of)\b[^.!?]*$", preceding, re.I):
            issues.append("A candidate website is described as official/verified; website identity was not independently verified.")
            break
    return issues
