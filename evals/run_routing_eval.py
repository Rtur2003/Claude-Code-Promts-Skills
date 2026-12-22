#!/usr/bin/env python3
"""Eval runner for find-prompt routing accuracy.

Two tiers, run in order:
  1. STATIC (always runs, no API key needed): every path in the routing table exists,
     every routed file has at least one case, and every case expects a file the table
     actually routes to. Catches renamed prompts, rows nobody tests, and stale cases.
  2. LIVE (with ANTHROPIC_API_KEY, or --claude): sends each case's task to a real model
     with the find-prompt routing table as context and checks whether the model
     picks the expected file. This is the actual trigger-accuracy measurement;
     tier 1 alone cannot catch "routes to a file that exists but is the wrong one."

Usage: run_routing_eval.py [--live] [--claude [COMMAND]]
  The live tier runs by itself if ANTHROPIC_API_KEY is set. --claude runs it through a signed-in
  Claude Code instead. --live makes it an error if the live tier cannot run.
Exit code: 0 = all cases pass, 1 = failures, 2 = usage/setup error.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
PROMPTS_ROOT = os.path.join(REPO_ROOT, 'prompts', 'english')
CASES_FILE = os.path.join(os.path.dirname(__file__), 'cases', 'find-prompt-routing.jsonl')
ROUTING_TABLE_FILE = os.path.join(REPO_ROOT, '.claude', 'skills', 'find-prompt', 'SKILL.md')


def load_cases():
    cases = []
    with open(CASES_FILE, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                cases.append(json.loads(line))
    return cases


def routed_files():
    with open(ROUTING_TABLE_FILE, encoding='utf-8') as f:
        rows = [line for line in f if line.startswith('|')]
    return set(re.findall(r'`((?:agents|project-types|workflows|base)/[\w-]+\.md)`', ''.join(rows)))


def static_check(cases):
    """Tier 1: do the table, the files, and the cases agree?"""
    failures = []
    routed = routed_files()
    covered = {c['expected_specialist'] for c in cases}
    for path in sorted(routed):
        if not os.path.isfile(os.path.join(PROMPTS_ROOT, path)):
            failures.append(f"routing table points at '{path}', which does not exist")
        if path not in covered:
            failures.append(f"routing table row for '{path}' has no eval case")
    for path in sorted(covered - routed):
        failures.append(f"a case expects '{path}', but no routing table row leads there")
    for c in cases:
        path = os.path.join(PROMPTS_ROOT, c['expected_specialist'])
        if not os.path.isfile(path):
            failures.append(f"{c['id']}: expected_specialist '{c['expected_specialist']}' does not exist at {path}")
    return failures


MODEL = 'claude-haiku-5-5'


def ask_api():
    """Returns a function that sends one prompt through the API, or None if that is not set up."""
    if not os.environ.get('ANTHROPIC_API_KEY'):
        print("SKIP live tier: ANTHROPIC_API_KEY not set (or pass --claude to use a signed-in Claude Code)")
        return None
    try:
        import anthropic
    except ImportError:
        print("SKIP live tier: 'anthropic' package not installed (pip install anthropic)")
        return None
    client = anthropic.Anthropic()

    def ask(prompt):
        response = client.messages.create(
            model=MODEL,
            # Thinking counts toward this limit, so leave room before the answer.
            max_tokens=2000,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": prompt}],
        )
        return ''.join(block.text for block in response.content if block.type == 'text'), 0

    return ask


def ask_claude_code(command):
    """The same through the `claude` command, on the account it is signed in to."""
    path = shutil.which(command)
    if not path:
        print(f"SKIP live tier: {command} was not found")
        return None

    def ask(prompt):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            run = subprocess.run(
                [path, '-p', '--model', MODEL, '--effort', 'low', '--system-prompt', 'You route tasks to files.', '--tools', '',
                 '--setting-sources', 'project', '--strict-mcp-config', '--no-session-persistence',
                 '--max-budget-usd', '0.05', '--output-format', 'json'],
                input=prompt, cwd=folder, capture_output=True, text=True, encoding='utf-8', timeout=180)
        result = json.loads(run.stdout)
        if result.get('is_error') or 'result' not in result:
            raise RuntimeError(str(result.get('result') or result.get('subtype'))[:200])
        return result['result'], result.get('total_cost_usd') or 0

    return ask


def live_check(cases, ask):
    """Tier 2: does a real model route each task to the expected file?"""
    with open(ROUTING_TABLE_FILE, encoding='utf-8') as f:
        routing_table = f.read()

    def check(c):
        prompt = (
            f"You are given a routing table (below) that maps tasks to prompt files. "
            f"Given the task, reply with ONLY the file path from the table that best matches — "
            f"no explanation, no other text.\n\n"
            f"ROUTING TABLE:\n{routing_table}\n\n"
            f"TASK: {c['task']}\n\n"
            f"FILE PATH:"
        )
        try:
            answer, cost = ask(prompt)
        except Exception as e:
            return f"{c['id']}: call failed: {e}", False, 0
        if c['expected_specialist'] in answer:
            return None, True, cost
        return f"{c['id']}: task '{c['task'][:60]}...' expected '{c['expected_specialist']}', model said '{answer.strip()[:100]}'", True, cost

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(check, cases))
    print(f"{sum(done for _, done, _ in rows)} answers from {MODEL}, ${sum(cost for *_, cost in rows):.2f} (list price estimate, Claude Code only)")
    return [failure for failure, *_ in rows if failure], sum(done for _, done, _ in rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--live', action='store_true', help='fail with exit 2 if the live tier cannot run')
    parser.add_argument('--claude', nargs='?', const='claude', metavar='COMMAND', help='run the live tier through Claude Code')
    args = parser.parse_args()

    if not os.path.isfile(CASES_FILE):
        print(f"error: cases file not found: {CASES_FILE}", file=sys.stderr)
        return 2

    cases = load_cases()
    print(f"Loaded {len(cases)} routing test cases")
    print()

    print("=== Tier 1: static (table, files, and cases agree) ===")
    static_failures = static_check(cases)
    if static_failures:
        print(f"FAIL ({len(static_failures)}):")
        for f in static_failures:
            print(f"  - {f}")
    else:
        print(f"PASS: every routed file exists and has a case ({len(cases)} cases)")
    print()

    print("=== Tier 2: live (task -> model picks expected file) ===")
    ask = ask_claude_code(args.claude) if args.claude else ask_api()
    live_failures, checked = live_check(cases, ask) if ask else ([], 0)
    if ask:
        if live_failures:
            print(f"FAIL ({len(live_failures)} of {len(cases)}):")
            for f in live_failures:
                print(f"  - {f}")
        else:
            print(f"PASS: model routed correctly on all {checked} cases")
    print()

    total_failures = len(static_failures) + len(live_failures)
    if total_failures:
        print(f"RESULT: {total_failures} failure(s)")
        return 1
    if not checked and (args.live or args.claude):
        print("RESULT: the live tier did not run", file=sys.stderr)
        return 2
    print("RESULT: all checks passed" if checked else "RESULT: static checks passed; the live tier did not run")
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
