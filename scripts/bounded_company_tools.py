"""Run a supporting company check with a hard deadline, without retries."""
import argparse
import json
import subprocess
import sys
from pathlib import Path


def run_company_tool(name, arguments, max_seconds=45):
    command = [sys.executable, str(Path(__file__).resolve()), name, json.dumps(arguments)]
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                encoding='utf-8', timeout=max_seconds)
        if result.returncode != 0:
            return {'status': 'unavailable', 'error': 'Company check worker failed'}
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        return {'status': 'unavailable', 'error': 'Company check deadline reached',
                'max_seconds': max_seconds}
    except (OSError, ValueError):
        return {'status': 'unavailable', 'error': 'Company check returned no usable result'}


def check_employer_association(**arguments):
    return run_company_tool('check_employer_association', arguments,
                            max_seconds=120 if arguments.get('model') else 45)


def get_domain_info(domain):
    return run_company_tool('get_company_domain_info', {'domain': domain})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name', choices=['check_employer_association', 'get_company_domain_info'])
    parser.add_argument('arguments')
    args = parser.parse_args()
    arguments = json.loads(args.arguments)
    if args.name == 'check_employer_association':
        from check_employer_association import check_employer_association as check
    else:
        from get_domain_info import get_domain_info as check
    print(json.dumps(check(**arguments), ensure_ascii=False))
