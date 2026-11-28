"""Time the same payment follow-ups over HTTP and check each SQL parameter and amount."""

import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter
from urllib.request import Request, urlopen


def post(url, body):
    req = Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=330) as response:
        return json.load(response)


def measure(url, repeats):
    reference = json.loads((Path(__file__).resolve().parents[1] /
                            "experiments/10-web-assistant/frontend-browser-live.json").read_text(encoding="utf-8"))["turns"]
    rows = []
    for _ in range(repeats):
        session = post(url + "/api/sessions", {})
        endpoint = url + "/api/sessions/" + session["session_id"] + "/messages"
        for index, key in enumerate(("A1", "A2", "A3")):
            case = reference[key]
            start = perf_counter()
            turn = post(endpoint, {"question": case["question"], "expected_turns": index})
            elapsed = round((perf_counter() - start) * 1000, 1)
            result = turn["result"]
            assert result["records"] == case["records"] and result.get("comparison_records") == case["comparison"]
            assert [q["params"] for q in turn["queries"]] == [q["params"] for q in case["queries"]]
            rows.append({"case": key, "elapsed_ms": elapsed, "model_ms": result["model_time_ms"],
                         "model_calls": result.get("model_calls", 1), "sql_calls": len(turn["queries"]),
                         "query_ms": result.get("query_time_ms")})
    return {"samples": rows, "median_ms": {key: median(r["elapsed_ms"] for r in rows if r["case"] == key)
                                           for key in ("A1", "A2", "A3")}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    data = measure(args.url.rstrip("/"), args.repeats)
    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        with args.save.open("x", encoding="utf-8") as out:
            json.dump(data, out, indent=2)
    print(data["median_ms"])
