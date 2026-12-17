"""Write a portable HTML comparison with no server or external chart libraries."""

import json
import base64
from pathlib import Path


def embedded_font(filename):
    """Keep the font inside the HTML so the visual also works offline."""
    font_path = Path(__file__).resolve().parent / "assets" / "ibm-plex-mono" / filename
    return base64.b64encode(font_path.read_bytes()).decode("ascii")


def timing_parts(run, tool_calls, company_search=False, *, steps=None, workflow_seconds=None):
    """Order measured calls by selection round; keep unrecorded time explicit."""
    labels = {
        "content_analysis": "Content Analysis",
        "company_selection": "Company Candidate Selection",
        "careers_link_selection": "Careers Link Selection",
        "careers_job_comparison": "Careers Job Comparison",
        "careers_investigation_planning": "Employer Investigation Planning",
        "company_search": "Company Website Search",
        "find_company_website": "Company Website Discovery",
        "company_search_estimated": "Company Website Discovery (Estimated)",
        "worker_overhead": "Worker / Report Overhead",
        "tool_selection": "Tool Selection",
        "final_assessment": "Final Assessment",
        "summary_correction": "Summary Correction",
        "inspect_application_url": "URL Inspection",
        "check_employer_association": "Employer Association",
        "collect_application_page": "Application-Page Collection",
        "get_company_domain_info": "Company Domain Investigation",
    }
    parts = []
    counts = {}
    calls = []
    used_tools = set()
    selection_round = 0
    model_calls = run.get('model_calls', [])
    search_added = False
    for call_index, call in enumerate(model_calls):
        stage = call.get("stage", "model")
        calls.append((stage, call.get("seconds", 0), "Model"))
        if stage == 'content_analysis' and not search_added:
            search_steps = [step for step in steps or [] if step.get('stage') == 'company_search']
            for step in search_steps:
                calls.append(('company_search', step.get('seconds', 0), 'Search'))
                search_added = True
            if not search_added and company_search and call_index + 1 < len(model_calls):
                following = model_calls[call_index + 1]
                if isinstance(call.get('started_at'), (int, float)) and isinstance(following.get('started_at'), (int, float)):
                    # Old reports timed model calls, not the search between them.
                    # This interval also includes parsing/preparation: never label it exact search time.
                    gap = following['started_at'] - call['started_at'] - call.get('seconds', 0)
                    if gap > 0:
                        calls.append(('company_search_estimated', gap, 'Estimated'))
                        search_added = True
        if stage != "tool_selection":
            continue
        selection_round += 1
        requested = [request["name"] for request in call.get("raw_tool_calls", [])]
        for index, tool in enumerate(tool_calls):
            if index in used_tools:
                continue
            if tool.get("round") is not None:
                belongs_here = tool["round"] == selection_round
            else:
                # Older reports have no round number; match recorded requests.
                belongs_here = tool.get("tool") in requested
                if belongs_here:
                    requested.remove(tool["tool"])
            if belongs_here:
                calls.append((tool.get("tool", "tool"), tool.get("seconds", 0), "Tool"))
                used_tools.add(index)
    for index, tool in enumerate(tool_calls):
        if index not in used_tools:
            calls.append((tool.get("tool", "tool"), tool.get("seconds", 0), "Tool (order unrecorded)"))
    if isinstance(workflow_seconds, (int, float)) and 0 <= workflow_seconds <= (run.get('seconds') or 0):
        overhead = (run.get('seconds') or 0) - workflow_seconds
        if overhead > 0:
            calls.append(('worker_overhead', overhead, 'Overhead'))
    remaining = max(0, run.get("seconds") or 0)
    for name, seconds, kind in calls:
        counts[name] = counts.get(name, 0) + 1
        label = labels.get(name, name.replace("_", " ").title())
        if kind == "Model":
            label += " " + str(counts[name])
        label = kind + ": " + label
        measured = min(max(0, seconds or 0), remaining)
        remaining = max(0, remaining - measured)
        parts.append({"name": name, "label": label, "seconds": measured})
    if remaining > 0:
        label = "Unattributed Time"
        if company_search and not search_added:
            label += " (Includes Company Search)"
        parts.append({"name": "unmeasured", "label": label, "seconds": remaining})
    return parts


def write_dashboard(experiment, path):
    # Enrich the display from saved reports without changing the experiment JSON.
    saved_runs = experiment.get("runs", [])
    experiment = dict(experiment)
    binary_mode = str(experiment.get('policy_version', '')).startswith('content-binary-')
    case_jobs = {case.get('source'): case.get('job', {}) for case in experiment.get('cases', [])}
    experiment["runs"] = []
    for original in saved_runs:
        run = dict(original)
        investigation = {}
        filename = run.get("report")
        if filename and Path(filename).name == filename:
            try:
                report = json.loads((path.parent / filename).read_text(encoding="utf-8"))
                investigation = report.get("investigation", {})
                run['investigation_actions'] = (investigation.get('employer_association') or {}).get('investigation_actions', [])
                run['conclusion'] = report.get('conclusion')
                if binary_mode:
                    run['classification_reason'] = report.get('assessment', {}).get('summary')
            except (OSError, ValueError):
                pass
        calls = investigation.get("tool_calls", run.get("tool_calls", []))
        if binary_mode:
            run['job_title'] = case_jobs.get(run.get('source'), {}).get('job_title')
        if investigation.get('evidence_reuse'):
            calls = []
            run['evidence_reused'] = True
        performance = investigation.get('performance', {})
        workflow_seconds = performance.get('total_seconds') if not performance.get('timing_incomplete') else None
        run["timing_parts"] = timing_parts(run, calls,
            investigation.get("company_lookup") is not None and not investigation.get('evidence_reuse'),
            steps=performance.get('steps', run.get('timing_steps', [])), workflow_seconds=workflow_seconds)
        experiment["runs"].append(run)
    data = json.dumps(experiment, ensure_ascii=True).replace("<", "\\u003c")
    template = r'''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Model Performance Comparison</title>
<style>
@font-face{font-family:'IBM Plex Mono';src:url(data:font/woff2;base64,__FONT_REGULAR__) format('woff2');font-weight:400;font-style:normal;font-display:swap}
@font-face{font-family:'IBM Plex Mono';src:url(data:font/woff2;base64,__FONT_BOLD__) format('woff2');font-weight:600 700;font-style:normal;font-display:swap}
html{background:#050505;color-scheme:dark}
body{font:14px 'IBM Plex Mono',monospace;background:#050505;color:#f5f5f5;margin:0;padding:32px;max-width:1450px;margin:auto}
h1{margin-bottom:8px}p{max-width:1000px;line-height:1.5}label{display:inline-block;margin:14px 22px 14px 0}
select{font:inherit;color:#fff;background:#161616;padding:8px;border:1px solid #444;border-radius:6px;max-width:100%}section{background:#111;border:1px solid #2a2a2a;padding:22px;margin:20px 0;border-radius:12px;overflow:auto}
.bar-row{margin:15px 0}.bar-label{font-size:14px;margin-bottom:5px}.bar{display:flex;height:23px;min-width:2px;border-radius:4px;overflow:hidden}
.legend{display:flex;flex-wrap:wrap;gap:12px 22px;margin-bottom:24px;font-size:12px}.legend span{display:inline-flex;align-items:center}.legend b{display:inline-block;width:12px;height:12px;margin-right:7px;flex-shrink:0}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:11px 9px;border-bottom:1px solid #333;vertical-align:top}th{white-space:nowrap;font-weight:600}
pre{font:12px 'IBM Plex Mono',monospace;white-space:pre-wrap;overflow-wrap:anywhere;background:#080808;border:1px solid #333;padding:12px}.failed{color:#ff8b95;font-weight:600}a{color:#8fc6ff}summary{cursor:pointer}select:focus-visible,summary:focus-visible,a:focus-visible{outline:2px solid #8fc6ff;outline-offset:3px}
.status-completed{color:#7ee2a8}.status-failed{color:#ff8b95}.status-timed-out{color:#f1b65b}.status-not-run{color:#aaa}.status-completed,.status-failed,.status-timed-out,.status-not-run{display:inline-block;padding:3px 7px;border:1px solid currentColor;border-radius:4px;margin-bottom:6px}.risk{display:block}.risk-low{color:#8fc6ff}.risk-medium{color:#f1b65b}.risk-high{color:#ff8b95}.risk-unknown{color:#c9b8ff}
.expanded-cell{padding:18px 0}.expanded-panel{padding:18px;border:1px solid #333;border-left:3px solid #62a8ff;background:#0a0a0a}.expanded-panel h3{font-size:14px;margin:0 0 14px;overflow-wrap:anywhere}.expanded-content{margin-bottom:0}.expanded-content.two-columns{column-count:2;column-gap:30px;column-rule:1px solid #333}tr[hidden]{display:none}
@media(max-width:1000px){.expanded-content.two-columns{column-count:1}}
</style>
<h1>Model Performance Comparison</h1>
<label>Model <select id="model"><option value="">All models</option></select></label>
<label id="configuration-filter" hidden>Configuration <select id="configuration"><option value="">All configurations</option></select></label>
<label>Case <select id="case"><option value="">All cases</option></select></label>
<p id="overview"></p>
<section id="warmup-section" hidden><h2>Benchmark Warm-up</h2><table><thead><tr><th>Model</th><th>Status</th><th>Total Setup Seconds</th><th>Recorded Model Loading</th><th>Input Tokens</th><th>Output Tokens</th><th>Estimated Setup Cost (USD)</th></tr></thead><tbody id="warmups"></tbody></table></section>
<section><h2>Efficiency Summary</h2><table><thead><tr><th>Model</th><th>Completed / Attempted</th><th>Mean Completed Runtime</th><th>Recorded Input Tokens</th><th>Recorded Output Tokens</th><th>Estimated API Cost (USD)</th></tr></thead><tbody id="efficiency"></tbody></table></section>
<section id="classification-section" hidden><h2>Classification Quality</h2><table><thead><tr><th>Model</th><th>Scored / Planned</th><th>Precision</th><th>Recall</th><th>F1</th><th>Accuracy</th><th>TP</th><th>FP</th><th>TN</th><th>FN</th></tr></thead><tbody id="classification"></tbody></table></section>
<section><h2>__TIMING_TITLE__</h2><div id="timing-legend" class="legend"></div><div id="bars"></div></section>
<section><h2>__RESULT_TITLE__</h2><table><thead><tr>__RESULT_HEADERS__</tr></thead><tbody id="results"></tbody></table></section>
<script id="data" type="application/json">__DATA__</script>
<script>
// This page only displays saved JSON. Filters never call a model.
const experiment = JSON.parse(document.getElementById('data').textContent);
const runs = experiment.runs;
const binaryMode = __BINARY_MODE__;

function addElement(tag, text, parent) {
    const item = document.createElement(tag);
    if (text !== undefined) {
        item.textContent = text;
    }
    if (parent) {
        parent.appendChild(item);
    }
    return item;
}

function fillFilter(elementId, field) {
    const select = document.getElementById(elementId);
    const seen = new Set();
    for (const run of runs) {
        const value = run[field];
        if (value === undefined || value === null) continue;
        if (!seen.has(value)) {
            const text = field === 'configuration' ? (value === 'content_only' ? 'Content Only' : 'Full Agent') : value;
            const option = addElement('option', text, select);
            option.value = value;
            seen.add(value);
        }
    }
    select.addEventListener('change', render);
}

function displayValue(value) {
    if (value === undefined || value === null) {
        return 'N/A';
    }
    return String(value);
}

const colors = {
        find_company_website: '#49c5d6', company_search: '#49c5d6', company_search_estimated: '#49c5d6', worker_overhead: '#b6a294',
        content_analysis: '#62a8ff', company_selection: '#49c5d6',
        careers_investigation_planning: '#f4cf6c', careers_link_selection: '#d4a0ff', careers_job_comparison: '#eab676',
        tool_selection: '#ab96ff', final_assessment: '#7ee2a8',
        summary_correction: '#ef91cb', inspect_application_url: '#f1b65b',
        check_employer_association: '#ff885e', collect_application_page: '#e5df70',
        get_company_domain_info: '#54d2a3',
        unmeasured: '#888888'
};

function drawLegend(selected) {
    const legend = document.getElementById('timing-legend');
    legend.replaceChildren();
    const seen = new Set();
    for (const run of selected) {
        for (const part of run.timing_parts || []) {
            if (seen.has(part.name)) continue;
            seen.add(part.name);
            const item = addElement('span', undefined, legend);
            const swatch = addElement('b', undefined, item);
            swatch.style.background = colors[part.name] || '#d5a5e8';
            // Repeated calls share one legend entry; the tooltip retains the call number.
            item.appendChild(document.createTextNode(part.label.replace(/ \d+$/, '').replace(/ \(Includes Company Search\)$/, '')));
        }
    }
}

function drawTiming(run, maximum, container) {
    const row = addElement('div', undefined, container);
    row.className = 'bar-row';
    let label = (run.comparison_group || run.model) + ' | ' + run.case + ' | ' + run.seconds + 's | ' + run.status;
    if (run.reused) {
        label += ' (saved measurement)';
    }
    const heading = addElement('div', label, row);
    heading.className = 'bar-label';
    if (run.status === 'failed') {
        heading.classList.add('failed');
    }
    const bar = addElement('div', undefined, row);
    bar.className = 'bar';
    bar.style.width = (100 * run.seconds / maximum) + '%';
    for (const part of run.timing_parts || []) {
        const color = colors[part.name] || '#d5a5e8';
        const text = part.label + ': ' + part.seconds.toFixed(2) + 's';
        const segment = addElement('span', undefined, bar);
        segment.style.background = color;
        segment.style.width = (run.seconds > 0 ? 100 * part.seconds / run.seconds : 0) + '%';
        segment.title = text;
    }
}

function addResultRow(run, table) {
    const row = addElement('tr', undefined, table);
    row.className = 'result-row';
    let status = run.status;
    if (run.reused) {
        status += ' (saved result)';
    }
    let tools = 'None';
    if (run.tools && run.tools.length > 0) {
        tools = run.tools.join(', ');
    }
    let rejections = 0;
    if (run.tool_rejections !== undefined) {
        rejections = run.tool_rejections;
    }
    const repeat = experiment.repeats > 1 ? ' (repeat ' + run.repetition + ')' : '';
    const nameCell = addElement('td', (run.comparison_group || run.model) + ' | ' + run.case + repeat, row);
    if (binaryMode && run.job_title) addElement('div', run.job_title, nameCell);
    const statusCell = addElement('td', undefined, row);
    const statusLabel = addElement('span', status, statusCell);
    if (run.status === 'completed') {
        statusLabel.className = 'status-completed';
    } else if (run.status === 'failed') {
        statusLabel.className = 'status-failed';
    } else if (run.status === 'timed_out') {
        statusLabel.className = 'status-timed-out';
    } else if (run.status === 'not_run') {
        statusLabel.className = 'status-not-run';
    }
    const predictionCell = binaryMode ? addElement('td', undefined, row) : statusCell;
    const riskLabel = addElement('span', displayValue(binaryMode ? run.classification?.prediction : run.risk), predictionCell);
    if (binaryMode) {
        addElement('td', displayValue(run.classification?.expected), row);
        const correct = run.classification?.correct;
        const match = addElement('td', correct === true ? 'Correct' : correct === false ? 'Incorrect' : 'Not scored', row);
        if (correct === false) match.className = 'failed';
    }
    if (!binaryMode && run.conclusion) {
        addElement('div', 'Posting: ' + run.conclusion.posting_match.status.replaceAll('_', ' '), statusCell);
        addElement('div', 'Availability: ' + run.conclusion.availability.status.replaceAll('_', ' '), statusCell);
    }
    if (run.evidence_reused) addElement('div', 'Saved evidence; final generation only', statusCell);
    riskLabel.className = 'risk';
    if (run.risk === 'genuine' || run.risk === 'low') {
        riskLabel.classList.add('risk-low');
    } else if (run.risk === 'medium') {
        riskLabel.classList.add('risk-medium');
    } else if (run.risk === 'fraudulent' || run.risk === 'high') {
        riskLabel.classList.add('risk-high');
    } else {
        riskLabel.classList.add('risk-unknown');
    }
    const values = [
        run.seconds === null ? 'Not run' : run.seconds,
        displayValue(run.tokens_per_second)
    ];
    values.push(tools + ' / ' + rejections);
    for (const value of values) {
        addElement('td', String(value), row);
    }
    const cell = addElement('td', undefined, row);
    const details = addElement('details', undefined, cell);
    addElement('summary', 'Inspect', details);
    // Put the content in its own full-width row, not inside the narrow button cell.
    const expandedRow = addElement('tr', undefined, table);
    expandedRow.className = 'expanded-row';
    expandedRow.hidden = true;
    expandedRow.id = 'assessment-details-' + table.children.length;
    details.setAttribute('aria-controls', expandedRow.id);
    const expandedCell = addElement('td', undefined, expandedRow);
    expandedCell.colSpan = binaryMode ? 9 : 6;
    expandedCell.className = 'expanded-cell';
    const panel = addElement('div', undefined, expandedCell);
    panel.className = 'expanded-panel';
    addElement('h3', (run.comparison_group || run.model) + ' | ' + run.case, panel);
    if (binaryMode && run.classification_reason) addElement('p', run.classification_reason, panel);
    if (run.investigation_actions && run.investigation_actions.length) {
        const actionsPanel = addElement('details', undefined, panel);
        addElement('summary', 'Employer Investigation Actions', actionsPanel);
        const actionsList = addElement('ol', undefined, actionsPanel);
        for (const action of run.investigation_actions) {
            const name = action.action.charAt(0).toUpperCase() + action.action.slice(1);
            let text = name + (action.selection ? ' (' + action.selection + ')' : '');
            const target = action.query || action.url || action.reason;
            if (target) text += ': ' + target;
            if (action.results_returned !== undefined) text += ' — ' + action.results_returned + ' results';
            else if (action.status) text += ' — ' + action.status;
            addElement('li', text, actionsList);
        }
    }
    if (run.report) {
        const link = addElement('a', 'Full saved assessment', panel);
        link.href = run.report;
    }
    const recordedDetails = {
        error: run.error,
        reused: run.reused,
        summary_review: run.summary_review,
        conclusion: run.conclusion,
        model_calls: run.model_calls,
        timing_parts: run.timing_parts,
        classification: run.classification,
        warmup_status: run.warmup_status || 'Not recorded (historical run)',
        warmup_index: run.warmup_index,
    };
    const text = JSON.stringify(recordedDetails, null, 2);
    let technicalPanel = panel;
    if (binaryMode) {
        technicalPanel = addElement('details', undefined, panel);
        addElement('summary', 'Execution Details', technicalPanel);
    }
    const content = addElement('pre', text, technicalPanel);
    content.className = 'expanded-content';
    if (text.length > 1800) {
        content.classList.add('two-columns');
    }
    details.addEventListener('toggle', function () {
        expandedRow.hidden = !details.open;
    });
}

function fraction(numerator, denominator) {
    if (!denominator) return 'N/A';
    return (100 * numerator / denominator).toFixed(1) + '% (' + numerator + '/' + denominator + ')';
}

function drawSummaries(selected) {
    const setupTable = document.getElementById('warmups');
    setupTable.replaceChildren();
    const selectedModels = new Set(selected.map(run => run.model));
    const setups = (experiment.warmups || []).filter(setup => selectedModels.has(setup.model));
    document.getElementById('warmup-section').hidden = setups.length === 0;
    for (const model of new Set(setups.map(setup => setup.model))) {
        const modelSetups = setups.filter(setup => setup.model === model);
        const calls = modelSetups.flatMap(setup => setup.model_calls || []);
        const completed = modelSetups.filter(setup => setup.status === 'completed').length;
        const status = completed + '/' + modelSetups.length + ' completed';
        const seconds = modelSetups.every(setup => Number.isFinite(setup.seconds)) ?
            modelSetups.reduce((sum, setup) => sum + setup.seconds, 0).toFixed(3) : 'N/A';
        function setupSum(field, divisor = 1) {
            return calls.length && calls.every(call => Number.isFinite(call[field])) ?
                calls.reduce((sum, call) => sum + call[field], 0) / divisor : 'N/A';
        }
        const row = addElement('tr', undefined, setupTable);
        for (const value of [model, status, seconds, setupSum('load_duration', 1e9),
            setupSum('prompt_eval_count'), setupSum('eval_count'), setupSum('estimated_api_cost_usd')]) {
            addElement('td', String(value), row);
        }
    }
    const efficiency = document.getElementById('efficiency');
    efficiency.replaceChildren();
    const classificationTable = document.getElementById('classification');
    classificationTable.replaceChildren();
    document.getElementById('classification-section').hidden = !selected.some(run => run.classification);
    const models = [...new Set(selected.map(run => run.comparison_group || run.model))];
    for (const model of models) {
        const rows = selected.filter(run => (run.comparison_group || run.model) === model);
        const attempted = rows.filter(run => run.status !== 'not_run');
        const completed = rows.filter(run => run.status === 'completed');
        const durations = completed.filter(run => typeof run.seconds === 'number');
        const mean = durations.length ? (durations.reduce((sum, run) => sum + run.seconds, 0) / durations.length).toFixed(2) + 's' : 'N/A';
        const calls = attempted.flatMap(run => run.model_calls || []);
        const allTokens = attempted.length && attempted.every(run => run.model_calls && run.model_calls.length) &&
            calls.every(call => call.status === 'completed' && Number.isFinite(call.prompt_eval_count) && Number.isFinite(call.eval_count));
        const input = allTokens ? calls.reduce((sum, call) => sum + call.prompt_eval_count, 0) : 'N/A';
        const output = allTokens ? calls.reduce((sum, call) => sum + call.eval_count, 0) : 'N/A';
        const efficiencyRow = addElement('tr', undefined, efficiency);
        const localOnly = rows.every(run => run.provider === 'ollama' || (typeof run.model === 'string' && run.model.includes(':')));
        const estimatedCost = attempted.length && attempted.every(run => Number.isFinite(run.estimated_api_cost_usd)) ?
            attempted.reduce((sum, run) => sum + run.estimated_api_cost_usd, 0).toFixed(4) : (localOnly ? '— (local)' : 'Unavailable');
        for (const value of [model, fraction(completed.length, attempted.length), mean, input, output, estimatedCost]) addElement('td', String(value), efficiencyRow);
        const classified = rows.filter(run => run.classification && run.classification.expected);
        if (classified.length) {
            let tp = 0, fp = 0, tn = 0, fn = 0;
            for (const run of classified) {
                const c = run.classification;
                if (!c.prediction) continue;
                if (c.prediction === 'fraudulent') { if (c.expected === 'fraudulent') tp++; else fp++; }
                else { if (c.expected === 'fraudulent') fn++; else tn++; }
            }
            const n = tp + fp + tn + fn;
            const classificationRow = addElement('tr', undefined, classificationTable);
            for (const value of [model, n + '/' + classified.length, fraction(tp, tp + fp), fraction(tp, tp + fn),
                fraction(2 * tp, 2 * tp + fp + fn), fraction(tp + tn, classified.length), tp, fp, tn, fn]) {
                addElement('td', String(value), classificationRow);
            }
        }

    }
}

function render() {
    const chosenModel = document.getElementById('model').value;
    const chosenConfiguration = document.getElementById('configuration').value;
    const chosenCase = document.getElementById('case').value;
    const selected = [];
    let completed = 0;
    let failed = 0;
    let reused = 0;
    let timedOut = 0;
    let notRun = 0;
    let maximum = 1;
    for (const run of runs) {
        if (chosenModel && run.model !== chosenModel) {
            continue;
        }
        if (chosenConfiguration && (run.configuration || 'full_agent') !== chosenConfiguration) {
            continue;
        }
        if (chosenCase && run.case !== chosenCase) {
            continue;
        }
        selected.push(run);
        maximum = Math.max(maximum, run.seconds);
        if (run.status === 'completed') {
            completed += 1;
        }
        if (run.status === 'failed') {
            failed += 1;
        }
        if (run.reused) {
            reused += 1;
        }
        if (run.status === 'timed_out') timedOut += 1;
        if (run.status === 'not_run') notRun += 1;
    }
    const modeLabel = experiment.mode === 'saved_evidence_reassessment' ? 'Saved Evidence: Final Generation Only | ' :
        (experiment.mode === 'saved_evaluation' ? 'Saved Assessment Evaluation | ' : '');
    document.getElementById('overview').textContent = modeLabel + selected.length + ' results | ' +
        completed + ' completed | ' + failed + ' failed | ' + reused + ' reused' +
        (timedOut ? ' | ' + timedOut + ' timed out' : '') + (notRun ? ' | ' + notRun + ' not started' : '');
    drawSummaries(selected);
    drawLegend(selected);
    const bars = document.getElementById('bars');
    const table = document.getElementById('results');
    bars.replaceChildren();
    table.replaceChildren();
    for (const run of selected) {
        if (typeof run.seconds === 'number') drawTiming(run, maximum, bars);
        addResultRow(run, table);
    }
}

fillFilter('model', 'model');
fillFilter('configuration', 'configuration');
document.getElementById('configuration-filter').hidden = !runs.some(run => run.configuration === 'content_only');
fillFilter('case', 'case');
render();
</script></html>'''
    headers = ['Model / Posting', 'Status', 'Prediction', 'Expected Label', 'Match', 'Runtime (s)', 'Tokens/s', 'Tools / rejections', 'Details'] if binary_mode else [
        'Model / case', 'Status / risk', 'Total seconds', 'Tokens/s', 'Tools / rejections', 'Details']
    template = template.replace('__BINARY_MODE__', 'true' if binary_mode else 'false')
    template = template.replace('__RESULT_HEADERS__', ''.join('<th>' + header + '</th>' for header in headers))
    template = template.replace('__RESULT_TITLE__', 'Classification Results' if binary_mode else 'Assessment Results')
    template = template.replace('__TIMING_TITLE__', 'Time per Posting' if binary_mode else 'Time per Run: Individual Calls')
    template = template.replace("__FONT_REGULAR__", embedded_font("IBMPlexMono-Regular.woff2"))
    template = template.replace("__FONT_BOLD__", embedded_font("IBMPlexMono-SemiBold.woff2"))
    path.write_text(template.replace("__DATA__", data), encoding="utf-8")
