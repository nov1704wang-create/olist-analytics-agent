"""Run the payment conversation or the independent repurchase question in Ollama."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import time
from urllib.request import Request, urlopen

from payment_plan import PLAN_INSTRUCTION, PLAN_SCHEMA, compile_reply

ROOT = Path(__file__).resolve().parents[1]
OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 768}


def api(host, route, body=None, timeout=300):
    data = json.dumps(body).encode() if body is not None else None
    request = Request(host + route, data, {"Content-Type": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def extract_query(reply):
    blocks = re.findall(r"```(?:sql|postgresql|postgres)?[ \t]*\r?\n(.*?)```", reply, re.I | re.S)
    if len(blocks) == 1:
        return blocks[0].strip()
    if not blocks and "```" not in reply and re.match(r"^\s*(?:SELECT|WITH)\b", reply, re.I):
        return reply.strip()
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="http://127.0.0.1:11435")
    parser.add_argument("--model", default="qwen2.5-coder:3b")
    parser.add_argument("--variant", choices=("baseline", "schema-grain", "metric-plan"), default="baseline")
    cases = parser.add_mutually_exclusive_group()
    cases.add_argument("--with-time-check", action="store_true", help="Also ask Q06 as another follow-up to Q04.")
    cases.add_argument("--repurchase", action="store_true", help="Run the standalone repurchase question Q01.")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.repurchase and args.variant == "metric-plan":
        parser.error("The metric plan implements payment metrics only.")
    host = args.host.rstrip("/")
    models = api(host, "/api/tags")["models"]
    model = next((m for m in models if m["name"] == args.model), None)
    if model is None:
        parser.error(f"Model {args.model} is not installed on {host}")
    started = datetime.now().astimezone()
    folder = args.out or ROOT / "experiments" / started.strftime("nl2sql-%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=False)

    questions = json.loads((ROOT / "eval/questions.json").read_text(encoding="utf-8"))
    context = (ROOT / "eval/context.md").read_text(encoding="utf-8").strip()
    system = context + "\n\n对于可计算的问题，请按提问的指标顺序返回各列，将单条查询放在一个 SQL 代码块中。"
    if args.variant == "schema-grain":
        system += "\n\n" + (ROOT / "eval/sql_review.md").read_text(encoding="utf-8").strip()
    if args.variant == "metric-plan":
        system = PLAN_INSTRUCTION + "\n\n" + context[context.index("## 可用表与字段"):]
    if args.repurchase:
        system += "\n每个地区返回一行，首列用 BR 表示全巴西、SP 表示圣保罗州，其余各列按问题中的指标顺序返回。"
    histories = {}
    run = {
        "started_at": started.isoformat(), "model": args.model, "digest": model["digest"],
        "ollama_version": api(host, "/api/version")["version"], "variant": args.variant, "options": OPTIONS,
        "system": system, "turns": [],
    }
    if args.variant == "metric-plan":
        run["response_format"] = PLAN_SCHEMA
    case_ids = ("Q04", "Q05", "Q06") if args.with_time_check else ("Q04", "Q05")
    if args.repurchase:
        case_ids = ("Q01",)
    for case_id in case_ids:
        question = questions[case_id]["question"]
        previous = questions[case_id].get("previous")
        messages = histories[previous].copy() if previous else [{"role": "system", "content": system}]
        messages.append({"role": "user", "content": question})
        start = time.perf_counter()
        body = {
            "model": args.model, "messages": messages, "stream": False, "options": OPTIONS,
        }
        if args.variant == "metric-plan":
            body["format"] = PLAN_SCHEMA
        result = api(host, "/api/chat", body)
        elapsed = time.perf_counter() - start
        reply = result["message"]["content"]
        messages.append({"role": "assistant", "content": reply})
        histories[case_id] = messages
        run["turns"].append({
            "id": case_id, "previous": previous, "question": question, "reply": reply, "elapsed_seconds": round(elapsed, 3),
            "stats": {key: result.get(key) for key in (
                "created_at", "done_reason", "prompt_eval_count", "eval_count",
                "load_duration", "prompt_eval_duration", "eval_duration", "total_duration",
            )},
        })
        tmp = folder / "conversation.json.tmp"
        tmp.write_text(json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(folder / "conversation.json")
        if args.variant == "metric-plan":
            try:
                query, _ = compile_reply(reply)
            except ValueError:
                query = None
        else:
            query = extract_query(reply)
        if query:
            (folder / f"{case_id}.sql").write_text(query + "\n", encoding="utf-8")
        print(f"{case_id}: {elapsed:.2f}s, {result.get('eval_count')} output tokens", flush=True)
    print(folder.resolve())


if __name__ == "__main__":
    main()
