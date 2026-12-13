# Fraudulent Job Posting Detector

CSC 699 independent study project that screens job postings as **genuine** or
**fraudulent** using an LLM reasoning agent and supporting company checks.
Text-based PDFs and saved HTML files are supported.

The workflow extracts posting details, analyzes recruitment practices and
conflicts between advertised work and compensation, gathers applicable employer evidence, and produces a source-linked
assessment. It distinguishes the posting organization from the claimed employer.
The agent can request company website discovery, domain registration and matching
vacancies on employer careers pages. The selected model can prioritize careers
links, choose targeted searches and pages based on prior results, and compare
retrieved job descriptions using validated source quotes.
Tool execution has time limits.

Qwen and Llama run locally through Ollama. Claude and GPT adapters are also
available. The comparison dashboard records predictions, tool calls, runtime,
token usage and available API cost estimates.

## AI assistance disclosure

I use AI tools to help realize my project ideas. I review AI-assisted contributions
and include only code I understand and can explain. I take full responsibility
for the code, design decisions, testing, limitations and final results.

## Setup

Start Ollama and run these commands from the project folder:

```powershell
python -m pip install -r requirements.txt
ollama pull qwen3.5:9b
```

Use `--model` or `--models` to select installed local models. API models require
the credentials described in `.env.example`.

## Prepare inputs

Open the individual job posting in your browser and expand the full description
using “Show more” if needed. Choose **Print → Save as PDF** and save it in
`data/input`. Check that the PDF includes the full job description and that its
text can be selected and copied. Scanned or image-only PDFs require OCR before use.

Saved HTML files can also be placed in `data/input`, but some job boards omit
parts of the description from saved HTML. Check the saved file before running.
For labeled evaluation, prefix genuine filenames with `L_` and fraudulent
filenames with `F_`.

## Run

Place saved postings in `data/input` and run the complete workflow:

```powershell
python scripts/run_pipeline.py --models qwen3.5:9b --max-total-seconds 6000
```

The dashboard opens when the run finishes. Matching prepared data and assessments
are reused. Add `--force` for fresh assessments or `--force-extraction` to refresh
extracted inputs. Use `--no-open` to suppress the browser.

## Six-posting demo

```powershell
python scripts/run_pipeline.py --models qwen3.5:9b --demo
```

The demo selects the first three `F_` and three `L_` sources in alphabetical order.
Results are saved under `local/evaluation/professor-demo`. Add `--force` for a live
assessment run. The selected model also performs extraction unless `--extract-model`
is supplied.

## Compare tool configurations

Run the same extracted postings with content-only and full-agent configurations:

```powershell
python scripts/compare_models.py --models qwen3.5:9b --input-dir data/output --configurations content_only full_agent --output local/evaluation/tool-comparison --max-seconds 180 --max-total-seconds 12000 --force
```

Content-only skips company discovery and verification tools. Both configurations
use the same content-analysis and final-assessment prompts and settings. The
dashboard groups their results separately and retains the detailed timing chart.

## Evaluation

The `L_` and `F_` filename prefixes supply genuine and fraudulent reference labels.
Labels and filenames stay outside model input. The CSV remains a personal reference.
The dashboard reports accuracy, precision, recall, F1 and confusion-matrix counts.
Fraudulent is the positive class. Execution failures remain in overall accuracy.

Use `--evaluate-saved` to rescore saved comparisons without
running models. Experiment notes and development results are kept in `local/`.

Run automated checks:

```powershell
python -m unittest discover -s tests
```
