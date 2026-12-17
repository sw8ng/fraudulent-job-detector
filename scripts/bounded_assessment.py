"""Run an assessment worker with a hard deadline and retain completed evidence."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from assessment_report import build_report
from saved_results import posting_fingerprint
from posting_policy import POLICY_VERSION


def partial_report(job, model, progress, elapsed, status, reason):
    """A stopped workflow has no completed model verdict; report its actual limits."""
    progress.setdefault("model", model)
    progress.setdefault("policy_version", POLICY_VERSION)
    progress.setdefault("input_fingerprint", posting_fingerprint(job))
    progress.setdefault("tool_calls", [])
    progress.setdefault("content_analysis", {})
    progress.setdefault("company_website_used", job.get("company_website"))
    progress.setdefault("employer_association", {"status": "not_requested", "matches": []})
    performance = progress.setdefault("performance", {})
    performance["total_seconds"] = round(elapsed, 3)
    performance["timing_incomplete"] = True
    calls = performance.setdefault("model_calls", [])
    for step in performance.get('steps', []):
        if step.get('status') == 'running':
            step['status'] = status
            step['seconds'] = round(max(0, time.time() - step.get('started_at', time.time())), 3)
            step['timing_incomplete'] = True
    for call in calls:
        if call.get("status") == "running":
            call["status"] = status
            call["seconds"] = round(max(0, time.time() - call.get("started_at", time.time())), 3)
            call["timing_incomplete"] = True
    progress["summary_review"] = {"status": "partial_evidence_only", "reason": reason}
    message = reason + " Completed evidence is retained; the final model assessment did not finish. Unfinished checks and missing evidence do not establish fraud or legitimacy."
    report = build_report(job, {"prediction": None, "explanation": message}, progress)
    report["assessment"].pop("risk_level", None)
    report["assessment"]["prediction"] = None
    report["execution_status"] = status
    report["stop_reason"] = reason
    return report


def run_bounded_assessment(job, *, model, max_seconds=300, configuration='full_agent'):
    """Terminate only this worker on expiry, never the shared Ollama server."""
    if max_seconds <= 0:
        raise ValueError("max_seconds must be positive")
    if configuration not in ('full_agent', 'content_only'):
        raise ValueError('Choose full_agent or content_only')
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="job-assessment-") as folder:
        folder = Path(folder)
        input_file = folder / "input.json"
        output_file = folder / "output.json"
        progress_file = folder / "progress.json"
        input_file.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        command = [sys.executable, str(Path(__file__).with_name("assess_job.py")), str(input_file),
                   "--model", model, "--output", str(output_file), "--worker",
                   "--progress-file", str(progress_file)]
        command.extend(['--configuration', configuration])
        status = "failed"
        reason = "Assessment worker stopped before completion."
        try:
            # subprocess.run kills and waits for its child when this deadline expires.
            environment = os.environ.copy()
            environment["ASSESSMENT_REQUEST_TIMEOUT"] = str(max_seconds)
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=max_seconds, env=environment)
            if result.returncode == 0 and output_file.is_file():
                return json.loads(output_file.read_text(encoding="utf-8"))
            if result.stderr.strip():
                reason += " " + result.stderr.strip().splitlines()[-1][:300]
        except subprocess.TimeoutExpired:
            status = "timed_out"
            reason = f"Assessment stopped at the {max_seconds:g}-second time limit."
        except (OSError, ValueError) as error:
            reason += " " + str(error)[:300]
        progress = {}
        if progress_file.is_file():
            try:
                progress = json.loads(progress_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        progress['configuration'] = configuration
        report = partial_report(job, model, progress, time.perf_counter() - started, status, reason)
        return report
