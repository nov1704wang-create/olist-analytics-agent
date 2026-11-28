"""Run Olist queries through the project's read-only PostgreSQL role."""

import csv
import io
from pathlib import Path
import re
import subprocess
import time


ROOT = Path(__file__).resolve().parents[1]
PAYMENT_TEMPLATE = "sql/benchmark/order_payments.sql"
METHOD_TEMPLATE = "sql/benchmark/payments_by_method.sql"
REPURCHASE_TEMPLATE = "sql/benchmark/period_repurchase.sql"


def query_rows(query, params, query_trace, query_runner):
    observed = query_runner(query, params)
    if query_trace is not None:
        query_trace.append({"sql": query, "params": dict(params)})
    if "error" in observed:
        raise RuntimeError(observed["error"])
    return [dict(zip(observed["columns"], (value or None for value in row))) for row in observed["rows"]]


def run_query(query, params=None, expected_rows=1):
    cmd = [
        "docker", "compose", "exec", "-T", "db", "psql", "-X", "-q", "--csv",
        "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose", "-U", "olist_eval_reader", "-d", "olist",
    ]
    script = None
    if params is None:
        # Send the checked model SQL as a server command. Fetch one extra row to detect oversized results.
        cmd.extend(["-c", "BEGIN READ ONLY", "-c", "DECLARE nl2sql_answer NO SCROLL CURSOR FOR\n" + query,
                    "-c", f"FETCH FORWARD {expected_rows + 1} FROM nl2sql_answer", "-c", "ROLLBACK"])
    else:
        # Only project SQL templates use psql's input interpreter and its quoted :'name' variables.
        for name, value in params.items():
            cmd.extend(["-v", f"{name}={value}"])
        script = "BEGIN READ ONLY;\n" + query + "\nROLLBACK;\n"
    start = time.perf_counter()
    proc = subprocess.run(cmd, cwd=ROOT, input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
    elapsed = round(time.perf_counter() - start, 3)
    if proc.returncode:
        state = re.search(r"ERROR:\s+([A-Z0-9]{5}):", proc.stderr)
        if not state:
            raise RuntimeError(proc.stderr.strip())
        return {"status": "database_error", "sqlstate": state[1], "error": proc.stderr.strip(), "replay_seconds": elapsed}
    rows = list(csv.reader(io.StringIO(proc.stdout)))
    return {"columns": rows[0], "rows": rows[1:], "replay_seconds": elapsed}
