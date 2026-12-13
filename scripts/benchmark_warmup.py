"""A bounded, unscored model call before a comparison's measured cases."""

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from model_client import MeasuredClient, create_model_client, ASSESSMENT_CONTEXT


def warmup_call(model, output, timeout):
    """Use a fixed prompt, never a test posting, label or expected answer."""
    client = MeasuredClient(create_model_client(model, timeout=timeout))
    client.stage = 'benchmark_warmup'

    def checkpoint():
        temporary = output.with_suffix('.tmp')
        temporary.write_text(json.dumps({'model_calls': client.calls}), encoding='utf-8')
        temporary.replace(output)

    client.on_progress = checkpoint
    client.chat(model=model, think=False,
        options={'temperature': 0, 'num_ctx': ASSESSMENT_CONTEXT, 'num_predict': 256},
        messages=[{'role': 'user', 'content': 'This is an unscored benchmark warm-up. Reply only with Ready.'}])


def run_warmup(model, max_seconds=120):
    """Retain setup usage separately and terminate this worker on expiry."""
    if max_seconds <= 0:
        raise ValueError('Warm-up time limit must be positive')
    started = time.perf_counter()
    record = {'model': model, 'status': 'failed', 'model_calls': [],
              'max_seconds': max_seconds,
              'scope': 'Unscored setup; excluded from per-case timings and quality scores'}
    with tempfile.TemporaryDirectory(prefix='model-warmup-') as temporary:
        output = Path(temporary) / 'warmup.json'
        command = [sys.executable, str(Path(__file__).resolve()), '--model', model,
                   '--output', str(output), '--max-seconds', str(max_seconds)]
        try:
            result = subprocess.run(command, capture_output=True, text=True,
                                    encoding='utf-8', timeout=max_seconds)
            record['status'] = 'completed' if result.returncode == 0 else 'failed'
            if result.returncode:
                record['error'] = 'Warm-up failed; measured cases for this model were not started'
        except subprocess.TimeoutExpired:
            record['status'] = 'timed_out'
            record['error'] = 'Warm-up reached its time limit; measured cases for this model were not started'
        except OSError as error:
            record['error'] = type(error).__name__ + ': warm-up worker could not start'
        if output.is_file():
            record['model_calls'] = json.loads(output.read_text(encoding='utf-8'))['model_calls']
    record['seconds'] = round(time.perf_counter() - started, 3)
    for call in record['model_calls']:
        if call.get('status') == 'running':
            call['status'] = record['status']
            call['timing_incomplete'] = True
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--max-seconds', type=float, default=120)
    args = parser.parse_args()
    warmup_call(args.model, args.output, args.max_seconds)
