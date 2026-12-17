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
Tool execution uses stored posting values and has time limits.
Model context omits appended PDF link lists while retaining the original saved evidence.

Qwen and Llama run locally through Ollama. Claude and GPT adapters are also
available. The comparison dashboard records predictions, tool calls, runtime,
token usage and available API cost estimates.

[Final report](<docs/wang CSC 699 Final Report.pdf>)

## AI assistance disclosure

I use AI tools to help realize my project ideas. I review AI-assisted contributions
and include only code I understand and can explain. I take full responsibility
for the code, design decisions, testing, limitations and final results.

## Setup

Start Ollama and run these commands from the project folder:

```powershell
python -m pip install -r requirements.txt
ollama pull qwen3.5:9b
ollama pull llama3.1:8b
```

Use `--model` or `--models` to select installed local models. API models require
the credentials described in `.env.example`.

## Prepare inputs

1. Search for jobs on LinkedIn, Indeed, or ZipRecruiter and select a posting
   from the search results to open its details.
2. On the posting, select **Share**, then **Copy link** to copy its direct link.
   Paste that copied link into a new browser tab and open it.
3. Expand the full job description using "Show more" if needed.
4. Choose **Print > Save as PDF** and save the file in `data/input`.
5. Open the PDF and check that the full description is included and its text can
   be selected and copied. Scanned or image-only PDFs require OCR before use.

Saved HTML files can also be placed in `data/input`, but some job boards omit
parts of the description from saved HTML. Check the saved file before running.
For labeled evaluation, prefix genuine filenames with `L_` and fraudulent
filenames with `F_`.

## Run

Save one or more postings in `data/input`, then run:

```powershell
python scripts/run_pipeline.py --models qwen3.5:9b --max-seconds 300 --max-total-seconds 30000
```

The command processes all available inputs, saves assessments, and opens the
comparison dashboard. Use any number of postings. Replace or extend `--models`
with installed Ollama tags or supported cloud model IDs. Cloud models require
API credentials and credits. Use `--extract-model qwen3.5:9b` to keep extraction
local when assessing with cloud models.

Matching extractions and assessments are reused. Add `--force` for fresh
assessments or `--force-extraction` to refresh extracted inputs. Changed source
files must be re-extracted. Use `--no-open` to suppress the browser. Increase
`--max-total-seconds` for larger batches.

To compare tools-enabled and content-only assessments using the saved extractions:

```powershell
python scripts/compare_models.py --models qwen3.5:9b --input-dir data/output --configurations full_agent content_only --output local/evaluation/comparison --max-seconds 300 --max-total-seconds 30000
```

Model selection works the same way in both commands. `content_only` disables
verification tools while retaining the shared analysis and final-assessment prompts.
Inputs and saved experiment results are not included in the repository.

## Evaluation

The `L_` and `F_` filename prefixes supply genuine and fraudulent reference labels.
Labels and filenames stay outside model input. Reference CSV files are not used by the evaluator.
The dashboard reports accuracy, precision, recall, F1 and confusion-matrix counts.
Fraudulent is the positive class. Execution failures remain in overall accuracy.

Use `--evaluate-saved` to rescore saved comparisons without
running models. Experiment notes and development results are kept in `local/`.

Run automated checks:

```powershell
python -m unittest discover -s tests
```
