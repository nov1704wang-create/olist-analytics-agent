"""Show a practice question or verify the trusted reference SQL against Olist v2."""

import argparse
import csv
import io
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "eval"


def question_text(questions, case_id):
    case = questions[case_id]
    if "previous" in case:
        previous = questions[case["previous"]]["question"]
        return f"上一问\n{previous}\n\n本轮追问\n{case['question']}"
    return case["question"]


def reference_rows(reference):
    cmd = [
        "docker", "compose", "exec", "-T", "-e", "PGOPTIONS=-c default_transaction_read_only=on",
        "db", "psql", "-X", "--csv", "-v", "ON_ERROR_STOP=1", "-U", "olist_admin", "-d", "olist",
    ]
    for name, value in reference.get("params", {}).items():
        cmd.extend(["-v", f"{name}={value}"])
    cmd.extend(["-f", f"/sql/{reference['sql']}"])
    output = subprocess.check_output(cmd, cwd=ROOT, text=True, encoding="utf-8")
    return list(csv.reader(io.StringIO(output)))


def main():
    questions = json.loads((EVAL / "questions.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--prompt", choices=questions, help="Print the question and schema for a model.")
    modes.add_argument("--case", choices=questions, help="Check and display the reference for one case.")
    args = parser.parse_args()
    if args.prompt:
        print((EVAL / "context.md").read_text(encoding="utf-8").rstrip())
        print("\n" + question_text(questions, args.prompt))
        return 0

    references = json.loads((EVAL / "reference.json").read_text(encoding="utf-8"))
    if questions.keys() != references.keys():
        parser.error("The question IDs and reference IDs differ.")
    case_ids = [args.case] if args.case else questions
    for case_id in case_ids:
        reference = references[case_id]
        if args.case:
            print(question_text(questions, case_id))
        if "action" in reference:
            print(f"{case_id}  {reference['action']}　{reference['criterion']}")
            continue
        rows = reference_rows(reference)
        if rows != reference["expected_csv"]:
            print(f"{case_id}  参考结果有差异", file=sys.stderr)
            print(f"预期 {reference['expected_csv']}\n实际 {rows}", file=sys.stderr)
            return 1
        print(f"{case_id}  参考 SQL 核对通过")
        if args.case:
            for row in rows:
                print(" | ".join(row))
    return 0


if __name__ == "__main__":
    sys.exit(main())
