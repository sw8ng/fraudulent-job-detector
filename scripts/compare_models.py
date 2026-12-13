"""Compare only the supplied postings and reuse matching completed assessments."""

import argparse
import json
import os
import shutil
import webbrowser
import time
import sys
from copy import deepcopy
from pathlib import Path

from ollama import Client
from bounded_assessment import run_bounded_assessment
from performance_view import write_dashboard
from saved_results import posting_fingerprint, read_report
from quality_evaluation import attach_classification
from posting_policy import POLICY_VERSION, reference_label
from model_client import provider_for_model
from benchmark_warmup import run_warmup


def preflight_claude_model(model):
    from provider_clients import AnthropicClient
    return AnthropicClient(timeout=10).preflight(model)


def preflight_openai_model(model):
    from provider_clients import OpenAIClient
    return OpenAIClient(timeout=10).preflight(model)


def preflight_models(models):
    local = [model for model in models if provider_for_model(model) == 'ollama']
    if local:
        host = os.environ.get('OLLAMA_HOST', 'http://localhost:11434')
        available = Client(host=host, timeout=10).list()
        installed = [item.model for item in available.models]
        for model in local:
            if model not in installed:
                raise ValueError('Model not installed: ' + model + '. Run ollama pull ' + model)
    for model in models:
        if provider_for_model(model) == 'anthropic':
            preflight_claude_model(model)
        elif provider_for_model(model) == 'openai':
            preflight_openai_model(model)


def evaluation_cases(inputs):
    """Read the user's files. No hidden or automatically added test postings."""
    cases = []
    sources = set()
    for path in inputs:
        source = str(path.resolve())
        if source in sources:
            raise ValueError("The same input was supplied twice: " + str(path))
        sources.add(source)
        job = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(job, dict):
            raise ValueError("Expected a posting JSON object in " + str(path))
        case = {
            "name": path.name,
            "kind": "saved_posting",
            "source": source,
            "job": job,
            "input_fingerprint": posting_fingerprint(job),
        }
        case["reference_label"] = reference_label(job, path.name)
        case['label_source'] = 'User-supplied filename prefix' if case['reference_label'] else None
        cases.append(case)
    return cases


def find_saved_run(previous, case, model, repetition, folder, configuration='full_agent'):
    """The saved input snapshot and model must match, and the report must still exist."""
    old_case = None
    for candidate in previous.get("cases", []):
        old_source = candidate.get("source")
        if old_source is None:
            continue
        if str(Path(old_source).resolve()) == case["source"] and candidate.get("job") == case["job"]:
            old_case = candidate
            break
    if old_case is not None and old_case.get("kind", "saved_posting") != case.get("kind", "saved_posting"):
        return None
    if old_case is None:
        return None

    # New rows have source paths. Older experiments used case names instead.
    for row in reversed(previous.get("runs", [])):
        if row.get("model") != model or row.get("repetition") != repetition:
            continue
        if row.get('configuration', 'full_agent') != configuration:
            continue
        if row.get("status") not in ("completed", "timed_out"):
            continue
        if row.get("source"):
            if row["source"] != case["source"]:
                continue
        else:
            if row.get("case") != old_case["name"]:
                continue
            # Old rows stored only a filename. Two identical filenames from
            # different folders cannot be safely distinguished in that format.
            same_name_count = 0
            for candidate in previous.get("cases", []):
                if candidate.get("name") == old_case["name"]:
                    same_name_count += 1
            if same_name_count > 1:
                continue
        filename = row.get("report")
        if not filename:
            continue
        report_path = (folder / filename).resolve()
        if report_path.parent != folder.resolve():
            continue
        report = read_report(report_path, model)
        if report is not None and report["investigation"].get("policy_version") != POLICY_VERSION:
            continue
        if report is None:
            continue
        if report['investigation'].get('configuration', 'full_agent') != configuration:
            continue
        fingerprint = report["investigation"].get("input_fingerprint")
        if fingerprint is not None and fingerprint != case["input_fingerprint"]:
            continue
        saved = dict(row)
        saved["source"] = case["source"]
        saved["reused"] = True
        return saved
    return None


def add_report_metrics(row, report):
    """Keep the counts explicit so it is clear what each number measures."""
    investigation = report["investigation"]
    content = investigation["content_analysis"]
    raw_observations = content.get("raw_model_output", {}).get("observations", [])
    corrected_observations = content.get("observations", [])
    row["raw_concerns"] = 0
    for observation in raw_observations:
        if observation.get("assessment") == "concern":
            row["raw_concerns"] += 1
    row["corrected_concerns"] = 0
    for observation in corrected_observations:
        if observation.get("assessment") == "concern":
            row["corrected_concerns"] += 1
    row["quote_validation_errors"] = len(content.get("errors", []))
    row["tool_requests"] = 0
    row["tool_rejections"] = 0
    row["tools"] = []
    row["tool_seconds"] = 0
    for call in investigation["tool_calls"]:
        row["tool_requests"] += 1
        row["tools"].append(call["tool"])
        row["tool_seconds"] += call.get("seconds", 0)
        if "error" in call["evidence"]:
            row["tool_rejections"] += 1
    row["risk"] = report["assessment"].get("prediction")
    row["summary_review"] = investigation["summary_review"]["status"]
    row['conclusion'] = report.get('conclusion')
    if investigation.get('evidence_reuse'):
        row['evidence_reused'] = True
        row['recorded_tool_seconds'] = row['tool_seconds']
        row['tool_seconds'] = 0


def run_case(case, model, repetition, folder, index, max_seconds=300, configuration='full_agent'):
    """Run one missing assessment. A failed run is saved as a failure, never as reusable work."""
    calls = []
    row = {
        "case": case["name"], "kind": case["kind"], "source": case["source"],
        "model": model, "repetition": repetition, "status": "failed", "reused": False,
        "raw_concerns": None, "corrected_concerns": None,
    }
    started = time.perf_counter()
    try:
        options = {} if configuration == 'full_agent' else {'configuration': configuration}
        report = run_bounded_assessment(case["job"], model=model, max_seconds=max_seconds, **options)
        # Apply evaluation labels only after inference has returned.
        expected = case.get('reference_label')
        if 'evaluation' in report:
            report['evaluation'].update(reference_label=expected, label_source=case.get('label_source'),
                correct=report['assessment'].get('prediction') == expected if expected and report['assessment'].get('prediction') else None)
        performance = report["investigation"].get("performance", {})
        calls = performance.get("model_calls", [])
        row['timing_steps'] = performance.get('steps', [])
        row['workflow_seconds'] = performance.get('total_seconds')
        # Keep old report files even when --force requests a fresh measurement.
        filename = f"report-{index:03d}.json"
        while (folder / filename).exists():
            index += 1
            filename = f"report-{index:03d}.json"
        (folder / filename).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        row["report"] = filename
        add_report_metrics(row, report)
        row["status"] = report.get("execution_status", "completed")
        if row["status"] != "completed":
            row["error"] = report.get("stop_reason", "Assessment stopped before completion")
            row["timing_incomplete"] = True
    except Exception as error:
        row["error"] = type(error).__name__ + ": " + str(error)
    row["seconds"] = round(time.perf_counter() - started, 3)
    row["model_calls"] = calls
    row["model_seconds"] = 0
    row["output_tokens"] = 0
    generation_seconds = 0
    for call in calls:
        row["model_seconds"] += call["seconds"]
        row["output_tokens"] += call.get("eval_count", 0)
        generation_seconds += call.get("eval_duration", 0) / 1e9
    row["model_seconds"] = round(row["model_seconds"], 3)
    estimates = [call.get('estimated_api_cost_usd') for call in calls]
    if estimates and all(isinstance(value, (int, float)) for value in estimates):
        row['estimated_api_cost_usd'] = round(sum(estimates), 8)
        row['pricing_note'] = calls[0].get('pricing_note')
    row['provider'] = provider_for_model(model)
    row["tokens_per_second"] = None
    if generation_seconds > 0 and not row.get("timing_incomplete"):
        row["tokens_per_second"] = round(row["output_tokens"] / generation_seconds, 2)
    return row


def save_experiment(experiment, folder):
    """Update the visible results after each case, including failures and reused reports."""
    attach_classification(experiment, folder)
    text = json.dumps(experiment, indent=2, ensure_ascii=False)
    temporary_path = folder / "comparison.json.tmp"
    temporary_path.write_text(text, encoding="utf-8")
    temporary_path.replace(folder / "comparison.json")
    write_dashboard(experiment, folder / "comparison.html")


def evaluate_saved(comparison, output):
    """Create another version of the same comparison, without model/network work."""
    comparison, output = Path(comparison), Path(output)
    if output.exists():
        raise ValueError("Choose a new output folder; existing comparisons are preserved")
    experiment = json.loads(comparison.read_text(encoding="utf-8"))
    evaluated = attach_classification(experiment, comparison.parent)
    output.mkdir(parents=True)
    for row in experiment["runs"]:
        filename = row.get("report")
        if filename and Path(filename).name == filename:
            source = comparison.parent / filename
            if source.is_file():
                shutil.copy2(source, output / filename)
    evaluated["mode"] = "saved_evaluation"
    evaluated["source_comparison"] = str(comparison.resolve())
    save_experiment(evaluated, output)
    return evaluated




def open_results(folder, no_open=False):
    """Open the finished dashboard once, including runs using saved results."""
    visual = Path(folder) / 'comparison.html'
    print('Results: ' + str(visual), flush=True)
    if not no_open and visual.is_file():
        webbrowser.open(visual.resolve().as_uri())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="+", help="Ollama tags and/or Claude/GPT API model IDs")
    parser.add_argument('--configurations', nargs='+', choices=['full_agent', 'content_only'],
                        default=['full_agent'], help='Compare tool-enabled and/or content-only assessments')
    input_options = parser.add_mutually_exclusive_group()
    input_options.add_argument("--inputs", nargs="+", type=Path, help="Assess these extracted posting JSON files")
    input_options.add_argument("--input-dir", type=Path, help="Assess every JSON file directly in this extracted-output folder")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True, help="Results folder; matching completed results are reused")
    parser.add_argument("--force", action="store_true", help="Run fresh assessments instead of reusing completed ones")
    parser.add_argument('--warmup-seconds', type=float, default=120, help='Hard warm-up deadline (default: 120 seconds)')
    parser.add_argument("--max-seconds", type=float, default=300, help="Hard limit per assessment (default: 300 seconds)")
    parser.add_argument("--max-total-seconds", type=float, default=600, help="Stop starting work after this batch budget (default: 600 seconds)")
    parser.add_argument("--evaluate-saved", type=Path, help="Evaluate a saved comparison JSON without models or tools")
    parser.add_argument('--no-open', action='store_true', help='Save results without opening a browser')
    args = parser.parse_args()
    if args.evaluate_saved:
        if args.models or args.inputs or args.input_dir or args.force or args.configurations != ['full_agent']:
            parser.error("Saved-only evaluation does not accept model-run options")
        try:
            evaluate_saved(args.evaluate_saved, args.output)
        except (OSError, ValueError, KeyError) as error:
            parser.error(str(error))
        open_results(args.output, args.no_open)
        return
    if not args.models or not (args.inputs or args.input_dir):
        parser.error("Supply --models and --inputs, --input-dir for model runs")
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if len(set(args.configurations)) != len(args.configurations):
        parser.error('Choose each configuration once')
    if args.max_seconds <= 0 or args.max_total_seconds <= 0 or args.warmup_seconds <= 0:
        parser.error("Time limits must be positive")
    batch_started = time.perf_counter()
    seen_models = []
    for model in args.models:
        if model in seen_models:
            parser.error("Choose each model once; use --repeats for repeated runs")
        seen_models.append(model)

    try:
        inputs = args.inputs
        if args.input_dir is not None:
            if not args.input_dir.is_dir():
                raise ValueError("Output folder not found: " + str(args.input_dir) + ". Run extract_job.py first.")
            inputs = []
            for path in sorted(args.input_dir.iterdir()):
                if path.is_file() and path.suffix.lower() == ".json":
                    inputs.append(path)
            if not inputs:
                raise ValueError("No extracted JSON files in " + str(args.input_dir) + ". Run extract_job.py first.")
        cases = evaluation_cases(inputs)
        previous = {}
        manifest_path = args.output / "comparison.json"
        if manifest_path.exists():
            previous = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(previous, dict):
                raise ValueError("The saved comparison must contain a JSON object")
    except (OSError, ValueError) as error:
        parser.error(str(error))

    # Make the entire plan from local files BEFORE contacting Ollama.
    plan = []
    pending_models = []
    for model in args.models:
        for repetition in range(1, args.repeats + 1):
            for case_index, case in enumerate(cases):
                configurations = list(args.configurations)
                if (case_index + repetition - 1) % 2:
                    configurations.reverse()
                for configuration in configurations:
                    saved = None
                    if not args.force:
                        saved = find_saved_run(previous, case, model, repetition, args.output, configuration)
                    plan.append({"case": case, "model": model, "repetition": repetition,
                                 "configuration": configuration, "saved": saved})
                    if saved is None and model not in pending_models:
                        pending_models.append(model)

    if pending_models:
        try:
            preflight_models(pending_models)
        except (ValueError, ImportError) as error:
            parser.error(str(error))
    else:
        print("All requested assessments are already saved. No model or verification calls are needed.", flush=True)

    args.output.mkdir(parents=True, exist_ok=True)
    should_keep_previous = bool(pending_models) or previous.get("cases") != cases
    if manifest_path.exists() and should_keep_previous:
        # Retain the preceding experiment, including the old automatic synthetic cases.
        backup_number = 1
        backup = args.output / f"previous-comparison-{backup_number:03d}.json"
        while backup.exists():
            backup_number += 1
            backup = args.output / f"previous-comparison-{backup_number:03d}.json"
        backup.write_text(manifest_path.read_text(encoding="utf-8"), encoding="utf-8")

    experiment = {
        "models": args.models, "repeats": args.repeats, "mode": "posting_assessment", "policy_version": POLICY_VERSION,
        'configurations': args.configurations,
        'configuration_order': 'Paired per case; starting configuration alternates across cases and repeats',
        "note": "Only supplied postings are included. Saved results retain their original timings; they are not fresh speed measurements. Use --force for fresh evidence, changed prompts/settings or a new timing experiment. Loading and network conditions affect live timings. No real-posting authenticity labels.",
        "cases": cases, "runs": [],
        "limits": {"assessment_seconds": args.max_seconds, "batch_seconds": args.max_total_seconds},
        'warmup_requested': True,
        'warmup_seconds': args.warmup_seconds,
        'warmups': deepcopy(previous.get('warmups', [])),
    }
    warmed_models = {}
    index = 0
    for planned_run in plan:
        index += 1
        case = planned_run["case"]
        model = planned_run["model"]
        repetition = planned_run["repetition"]
        configuration = planned_run['configuration']
        saved = planned_run["saved"]
        if saved is not None:
            print(f"Skipping {model}: {case['name']} ({repetition}) — saved result", flush=True)
            row = saved
        else:
            remaining = args.max_total_seconds - (time.perf_counter() - batch_started)
            if model not in warmed_models and remaining >= args.max_seconds + args.warmup_seconds:
                print('Warming up ' + model + ' (unscored setup)', flush=True)
                setup = run_warmup(model, args.warmup_seconds)
                experiment['warmups'].append(setup)
                warmed_models[model] = len(experiment['warmups']) - 1
                save_experiment(experiment, args.output)
                print('  Warm-up ' + setup['status'] + ' in ' + str(setup['seconds']) + 's', flush=True)
                remaining = args.max_total_seconds - (time.perf_counter() - batch_started)
            warmup_index = warmed_models.get(model)
            setup_ok = warmup_index is not None and experiment['warmups'][warmup_index]['status'] == 'completed'
            if remaining < args.max_seconds or not setup_ok:
                row = {"case": case["name"], "source": case["source"], "kind": case["kind"],
                       "model": model, "repetition": repetition, "status": "not_run", "reused": False,
                       "seconds": None, "model_seconds": None, "model_calls": [],
                       "error": "Insufficient batch time for the full assessment allowance; this case was not started"}
                if not setup_ok:
                    row['error'] = 'Required warm-up failed or insufficient batch time remains for the full assessment allowance plus warm-up'
                print(f"Not started: {model}: {case['name']} ({row['error']})", flush=True)
            else:
                print(f"Running {model} [{configuration}]: {case['name']} ({repetition})", flush=True)
                options = {} if configuration == 'full_agent' else {'configuration': configuration}
                row = run_case(case, model, repetition, args.output, index, max_seconds=args.max_seconds, **options)
                row['warmup_status'] = 'completed'
                row['warmup_index'] = warmup_index
                print(f"  {row['status']} in {row['seconds']}s", flush=True)
        row['configuration'] = configuration
        if args.configurations != ['full_agent']:
            row['comparison_group'] = model + ' | ' + configuration.replace('_', ' ').title()
        else:
            row.pop('comparison_group', None)
        experiment["runs"].append(row)
        save_experiment(experiment, args.output)
    open_results(args.output, args.no_open)


def run_cli():
    """Share the pipeline's repaired-runtime startup for direct comparisons."""
    from run_pipeline import start_demo_runtime, stop_demo_runtime
    runtime = None
    try:
        if '--help' not in sys.argv and '-h' not in sys.argv and '--evaluate-saved' not in sys.argv:
            runtime = start_demo_runtime()
        main()
    finally:
        if runtime is not None:
            stop_demo_runtime(runtime)


if __name__ == "__main__":
    run_cli()
