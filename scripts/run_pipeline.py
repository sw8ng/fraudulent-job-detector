"""Optional shortcut: run the existing extraction and comparison commands in order."""

import argparse
import os
import socket
import urllib.request
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from model_client import provider_for_model


PROJECT = Path(__file__).resolve().parents[1]


def find_sources(input_dir):
    """Find the saved posting files, without touching any existing outputs."""
    if not input_dir.is_dir():
        raise ValueError("Input folder not found: " + str(input_dir))
    sources = []
    for path in sorted(input_dir.iterdir()):
        if path.is_file() and path.suffix.lower() in (".html", ".pdf"):
            sources.append(path)
    if not sources:
        raise ValueError("No HTML or PDF files found in " + str(input_dir))
    return sources


def extracted_paths(sources, output_dir):
    """Compare only outputs corresponding to the current source files, not stale JSON."""
    paths = []
    for source in sources:
        if source.suffix.lower() == ".pdf":
            name = source.name + ".json"
        else:
            name = source.stem + ".json"
        path = output_dir / name
        if not path.is_file():
            raise ValueError("Expected extracted output was not created: " + str(path))
        paths.append(path)
    return paths


def demo_sources(sources):
    """Select a fixed balanced demo by filename, without consulting predictions."""
    fake = [path for path in sources if path.name.startswith('F_')]
    legitimate = [path for path in sources if path.name.startswith('L_')]
    if len(fake) < 3 or len(legitimate) < 3:
        raise ValueError('The demo needs at least three F_ and three L_ source postings')
    return fake[:3] + legitimate[:3]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract-model", help="Extraction model; defaults to the first selected local model")
    parser.add_argument("--models", nargs="+", required=True, help="Models to compare on the same extracted outputs")
    parser.add_argument("--input-dir", type=Path, default=PROJECT / "data/input")
    parser.add_argument("--extracted-dir", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument('--demo', action='store_true', help='Run three F_ and three L_ postings and open their evaluation')
    parser.add_argument("--force", action="store_true", help="Run fresh assessments; do not re-extract saved outputs")
    parser.add_argument("--force-extraction", action="store_true", help="Also re-extract existing posting outputs")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--no-open", action="store_true", help="Save the visual without opening a browser")
    parser.add_argument("--max-seconds", type=float, default=300, help="Hard limit per assessment")
    parser.add_argument("--max-total-seconds", type=float, help="Total budget; defaults to 3600 seconds for demo, 600 otherwise")
    args = parser.parse_args()
    demo_folder = PROJECT / 'local/evaluation/professor-demo'
    args.extracted_dir = args.extracted_dir or (demo_folder / 'inputs' if args.demo else PROJECT / 'data/output')
    args.output = args.output or (demo_folder / 'comparison' if args.demo else PROJECT / 'local/evaluation/actual-postings-comparison')
    if args.max_total_seconds is None:
        args.max_total_seconds = 3600 if args.demo else 600
    if not args.extract_model:
        if provider_for_model(args.models[0]) != 'ollama':
            parser.error('Choose --extract-model with an installed local model when comparing API models')
        args.extract_model = args.models[0]
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if args.max_seconds <= 0 or args.max_total_seconds <= 0:
        parser.error("Time limits must be positive")
    started = time.perf_counter()
    seen_models = []
    for model in args.models:
        if model in seen_models:
            parser.error("Choose each comparison model once")
        seen_models.append(model)
    try:
        sources = find_sources(args.input_dir)
        if args.demo:
            sources = demo_sources(sources)
    except ValueError as error:
        parser.error(str(error))

    runtime = None
    try:
        runtime = start_demo_runtime()
        return run_stages(args, sources, started)
    except (OSError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    finally:
        if runtime is not None:
            stop_demo_runtime(runtime)


def start_demo_runtime():
    """Use the existing repaired Windows install when the normal backend is missing."""
    programs = Path.home() / 'AppData/Local/Programs'
    repaired = programs / 'Ollama-Repaired/ollama.exe'
    backend = programs / 'Ollama/lib/ollama/llama-server.exe'
    if os.name != 'nt' or os.environ.get('OLLAMA_HOST') or backend.is_file():
        return None
    portable = PROJECT / 'local/runtime/ollama/ollama.exe'
    if portable.is_file() and (portable.parent / 'lib/ollama/llama-server.exe').is_file():
        repaired = portable
    elif not repaired.is_file():
        return None
    elif not (repaired.parent / 'lib/ollama/llama-server.exe').is_file():
        raise RuntimeError('The local Ollama runner files are missing; restore the portable runtime or reinstall Ollama.')
    with socket.socket() as connection:
        connection.bind(('127.0.0.1', 0))
        port = connection.getsockname()[1]
    host = 'http://127.0.0.1:' + str(port)
    environment = os.environ.copy()
    environment['OLLAMA_HOST'] = host
    environment.setdefault('OLLAMA_MODELS', str(Path.home() / '.ollama/models'))
    server = subprocess.Popen([str(repaired), 'serve'], env=environment,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        for attempt in range(30):
            if server.poll() is not None:
                raise RuntimeError('The private demo runtime exited during startup')
            try:
                urllib.request.urlopen(host + '/api/version', timeout=1).close()
                os.environ['OLLAMA_HOST'] = host
                print('Using a private Ollama runtime for this run.', flush=True)
                return server
            except OSError:
                time.sleep(.2)
        raise RuntimeError('The private demo runtime did not start within its startup limit')
    except Exception:
        stop_demo_runtime(server)
        raise


def stop_demo_runtime(server):
    """Stop only the server owned by this demo and restore the process environment."""
    if server.poll() is None:
        subprocess.run(['taskkill', '/PID', str(server.pid), '/T', '/F'], capture_output=True, timeout=10)
    os.environ.pop('OLLAMA_HOST', None)


def run_stages(args, sources, started):
    """Run extraction, comparison and one browser launch using the selected sources."""
    extraction = [sys.executable, str(PROJECT / "scripts/extract_job.py"),
                  "--model", args.extract_model, "--output-dir", str(args.extracted_dir)]
    if args.demo:
        extraction.extend(['--inputs'] + [str(path) for path in sources])
    else:
        extraction.extend(['--input-dir', str(args.input_dir)])
    if args.force_extraction:
        extraction.append("--force")
    print("Step 1: extract missing outputs (existing outputs are kept unless --force-extraction is set).", flush=True)
    try:
        result = subprocess.run(extraction, timeout=args.max_total_seconds)
    except subprocess.TimeoutExpired:
        print("Pipeline time limit reached during extraction. Completed output files were kept.", file=sys.stderr)
        return 124
    if result.returncode != 0:
        print("Extraction failed. Comparison was not started.", file=sys.stderr)
        return result.returncode
    try:
        paths = extracted_paths(sources, args.extracted_dir)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1

    comparison = [sys.executable, str(PROJECT / "scripts/compare_models.py"), "--models"]
    comparison.extend(args.models)
    comparison.append("--inputs")
    for path in paths:
        comparison.append(str(path))
    comparison.extend(["--output", str(args.output), "--repeats", str(args.repeats)])
    comparison.append('--no-open')
    remaining = args.max_total_seconds - (time.perf_counter() - started)
    if remaining <= 0:
        print("Pipeline time limit reached. Extracted outputs were kept.", file=sys.stderr)
        return 124
    comparison.extend(["--max-seconds", str(args.max_seconds), "--max-total-seconds", str(remaining)])
    if args.force:
        comparison.append("--force")
    print("Step 2: compare the selected models using the extracted outputs.", flush=True)
    result = subprocess.run(comparison)
    if result.returncode != 0:
        print("Comparison stopped. Check the error above.", file=sys.stderr)
        return result.returncode

    visual = args.output / "comparison.html"
    print("Step 3: performance visual saved at " + str(visual), flush=True)
    if not args.no_open and visual.is_file():
        webbrowser.open(visual.resolve().as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
