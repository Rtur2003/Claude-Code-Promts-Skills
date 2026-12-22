#!/usr/bin/env python3
"""Eval runner for find-prompt routing accuracy.

Two tiers, run in order:
  1. STATIC (always runs, no API key needed): every path in the routing table exists,
     every routed file has at least one case, and every case expects a file the table
     actually routes to. Catches renamed prompts, rows nobody tests, and stale cases.
  2. LIVE (only if ANTHROPIC_API_KEY is set): sends each case's task to a real model
     with the find-prompt routing table as context and checks whether the model
     picks the expected file. This is the actual trigger-accuracy measurement;
     tier 1 alone cannot catch "routes to a file that exists but is the wrong one."

Usage: run_routing_eval.py [--live]
  --live forces the live tier even without checking for cases marked skip;
  without it, live tier still runs automatically if ANTHROPIC_API_KEY is set.
Exit code: 0 = all cases pass, 1 = failures, 2 = usage/setup error.
"""
import sys
import os
import re
import json
import argparse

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


def live_check(cases):
    """Tier 2: does a real model route each task to the expected file?"""
    try:
        import anthropic
    except ImportError:
        print("SKIP live tier: 'anthropic' package not installed (pip install anthropic)")
        return [], 0

    api_key = os.environ.get('ANTHROPIC_API_KEY')
    if not api_key:
        print("SKIP live tier: ANTHROPIC_API_KEY not set")
        return [], 0

    with open(ROUTING_TABLE_FILE, encoding='utf-8') as f:
        routing_table = f.read()

    client = anthropic.Anthropic(api_key=api_key)
    failures = []
    checked = 0

    for c in cases:
        prompt = (
            f"You are given a routing table (below) that maps tasks to prompt files. "
            f"Given the task, reply with ONLY the file path from the table that best matches — "
            f"no explanation, no other text.\n\n"
            f"ROUTING TABLE:\n{routing_table}\n\n"
            f"TASK: {c['task']}\n\n"
            f"FILE PATH:"
        )
        try:
            response = client.messages.create(
                model="claude-haiku-5-5",
                # Thinking counts toward this limit, so leave room before the answer.
                max_tokens=2000,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": prompt}],
            )
            answer = ''.join(block.text for block in response.content if block.type == 'text').strip()
        except Exception as e:
            failures.append(f"{c['id']}: API call failed: {e}")
            continue

        checked += 1
        expected = c['expected_specialist']
        if expected not in answer:
            failures.append(f"{c['id']}: task '{c['task'][:60]}...' expected '{expected}', model said '{answer[:100]}'")

    return failures, checked


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--live', action='store_true', help='Force the live tier (still needs ANTHROPIC_API_KEY)')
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
    live_failures, checked = live_check(cases)
    if checked:
        if live_failures:
            print(f"FAIL ({len(live_failures)}/{checked}):")
            for f in live_failures:
                print(f"  - {f}")
        else:
            print(f"PASS: model routed correctly on all {checked} cases")
    print()

    total_failures = len(static_failures) + len(live_failures)
    if total_failures:
        print(f"RESULT: {total_failures} failure(s)")
        return 1
    print("RESULT: all checks passed")
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
