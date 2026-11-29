"""Serve the local Olist assistant and its interactive FastAPI documentation."""

import argparse
from contextlib import asynccontextmanager, contextmanager
import json
import os
import subprocess
import time
from typing import Annotated, Any
from urllib.error import URLError
from urllib.request import urlopen
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi_offline import FastAPIOffline
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
import uvicorn
from psycopg import Error as DatabaseError
from psycopg.errors import QueryCanceled
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout

from ask import CHAT_HISTORY_LIMIT, HOST, MODEL, answer, model_environment
from olist_db import ROOT
from payment_scope import METHODS, exclusion_choices, scope_label
from web_db import open_database
from web_security import SlidingWindowLimiter, valid_basic_auth, validate_access_password


WEB = ROOT / "web"


@asynccontextmanager
async def lifespan(application):
    mode = os.environ.get("WEB_ENV", "development")
    application.state.access_password = os.environ.get("WEB_ACCESS_PASSWORD", "")
    validate_access_password(mode, application.state.access_password)
    production = mode.lower() == "production"
    rate_limit = int(os.environ.get("WEB_MESSAGE_RATE_LIMIT", "20" if production else "0"))
    if rate_limit < 0:
        raise RuntimeError("WEB_MESSAGE_RATE_LIMIT must be zero or greater.")
    application.state.message_limiter = (
        SlidingWindowLimiter(rate_limit, int(os.environ.get("WEB_MESSAGE_RATE_WINDOW_SECONDS", "60")))
        if rate_limit else None
    )
    with open_database() as database:
        application.state.database = database
        yield


app = FastAPIOffline(title="Olist 运营问数", version="1.1", redoc_url=None, lifespan=lifespan,
                     description="先创建会话，再将中文问题发送到同一个会话。每次回答包含实际执行的 SQL 和绑定参数。")
app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")


@app.middleware("http")
async def protect_demo(request, call_next):
    if (os.environ.get("WEB_ENV", "development").lower() == "production"
            and request.url.path != "/healthz" and request.url.scheme != "https"):
        return JSONResponse(status_code=400, content={"detail": "演示服务仅接受 HTTPS 请求。"})
    if request.url.path != "/healthz" and app.state.access_password:
        if not valid_basic_auth(request.headers.get("authorization"), app.state.access_password):
            return JSONResponse(
                status_code=401,
                content={"detail": "请使用演示账号登录。"},
                headers={"WWW-Authenticate": 'Basic realm="Olist portfolio demo", charset="UTF-8"'},
            )
    protected_write = request.method == "POST" and (
        request.url.path == "/api/sessions" or request.url.path.endswith("/messages"))
    if protected_write and app.state.message_limiter is not None:
        client = request.client.host if request.client else "unknown"
        if not app.state.message_limiter.allow(client):
            return JSONResponse(status_code=429, content={"detail": "提问次数较多，请稍后重试。"})
    return await call_next(request)


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    request_id: UUID = Field(default_factory=uuid4, description="重试同一问题时沿用此 ID")
    expected_turns: int | None = Field(default=None, ge=0, description="客户端已经收到的轮数")


class ExecutedQuery(BaseModel):
    sql: str
    params: dict[str, str]


class Turn(BaseModel):
    number: int
    request_id: UUID
    question: str
    result: dict[str, Any]
    queries: list[ExecutedQuery]
    payment_scope: str | None
    choices: list[str]


class SessionInfo(BaseModel):
    session_id: UUID
    turns: list[Turn]


@app.exception_handler(DatabaseError)
async def database_unavailable(request, error):
    if isinstance(error, (QueryCanceled, PoolTimeout)):
        return JSONResponse(status_code=504, content={"detail": "等待数据库超时，可以重试本轮问题。"})
    return JSONResponse(status_code=503, content={"detail": "暂时无法访问 PostgreSQL，请稍后重试。"})


@contextmanager
def session_transaction(session_id):
    with app.state.database.sessions.connection() as conn:
        # Updating this row serializes requests for this conversation across processes.
        count = conn.execute("UPDATE olist_chat.sessions SET touched_at = clock_timestamp() WHERE id = %s",
                             (session_id,)).rowcount
        if not count:
            raise HTTPException(404, "该会话已结束，请新建对话。")
        yield conn


@app.post("/api/sessions", response_model=SessionInfo, status_code=201, summary="创建独立会话")
def new_session():
    session_id = uuid4()
    with app.state.database.sessions.connection() as conn:
        conn.execute("DELETE FROM olist_chat.sessions WHERE id IN "
                     "(SELECT id FROM olist_chat.sessions WHERE touched_at < now() - interval '8 hours' "
                     "FOR UPDATE SKIP LOCKED)")
        conn.execute("INSERT INTO olist_chat.sessions (id) VALUES (%s)", (session_id,))
    return SessionInfo(session_id=session_id, turns=[])


@app.get("/api/sessions/{session_id}", response_model=SessionInfo, summary="读取本会话的问答记录")
def get_session(session_id: UUID):
    with session_transaction(session_id) as conn:
        rows = conn.execute("SELECT payload FROM olist_chat.turns WHERE session_id = %s ORDER BY number",
                            (session_id,)).fetchall()
    return SessionInfo(session_id=session_id, turns=[row[0] for row in rows])


def payment_options(result):
    state = result["state"]
    if result["action"] == "chat" or state.get("intent") != "payments":
        return None, []
    scope = state.get("amount_scope")
    if scope == "pending_exclusion":
        return "待选择排除口径", exclusion_choices(state["payment_type"])
    if scope == "pending":
        name = METHODS[state["payment_type"]][0]
        return "待选择金额口径", [f"只算{name}付的那部分", f"用过{name}的订单按整单实付"]
    if scope == "choose_method":
        return "待选择支付方式", [label for label, _ in METHODS.values()] + ["恢复全部"]
    return scope_label(state), []


@app.post("/api/sessions/{session_id}/messages", response_model=Turn, summary="提问或追问")
def post_message(session_id: UUID, message: Question):
    with session_transaction(session_id) as conn:
        saved = conn.execute("SELECT payload FROM olist_chat.turns WHERE session_id = %s AND request_id = %s",
                             (session_id, message.request_id)).fetchone()
        if saved:
            if saved[0]["question"] != message.question:
                raise HTTPException(409, "该请求编号已经用于另一个问题。")
            return Turn.model_validate(saved[0])
        latest = conn.execute("SELECT number, payload->'result'->'state', payload->'result'->>'action' "
                              "FROM olist_chat.turns "
                              "WHERE session_id = %s ORDER BY number DESC LIMIT 1", (session_id,)).fetchone()
        count, previous, latest_action = latest or (0, {}, None)
        if message.expected_turns is not None and message.expected_turns != count:
            raise HTTPException(409, "会话已有新的回答，请同步记录后再提问。")
        queries = []
        chat_history = []
        if latest_action == "chat":
            recent_chat = conn.execute(
                "SELECT payload->>'question', payload->'result'->>'message', payload->'result'->>'action' "
                "FROM olist_chat.turns WHERE session_id = %s ORDER BY number DESC LIMIT %s",
                (session_id, CHAT_HISTORY_LIMIT),
            ).fetchall()
            for prompt, reply, action in recent_chat:
                if action != "chat":
                    break
                chat_history.append((prompt, reply))
            chat_history.reverse()
        try:
            result = answer(message.question, previous, query_trace=queries, query_runner=app.state.database.query,
                            chat_history=chat_history)
        except (TimeoutError, subprocess.TimeoutExpired) as exc:
            raise HTTPException(504, "本地模型或数据库响应超时，可以重试本轮问题。") from exc
        except URLError as exc:
            raise HTTPException(503, "暂时无法连接本地 Ollama，请检查模型服务后重试。") from exc
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(503, "本轮未完成，请检查本地模型和 PostgreSQL 后重试。") from exc
        label, choices = payment_options(result)
        turn = Turn(number=count + 1, request_id=message.request_id, question=message.question,
                    result=result, queries=queries, payment_scope=label, choices=choices)
        conn.execute("INSERT INTO olist_chat.turns (session_id, number, request_id, payload) VALUES (%s,%s,%s,%s)",
                     (session_id, turn.number, turn.request_id, Jsonb(turn.model_dump(mode="json"))))
        return turn


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/healthz", include_in_schema=False)
def health():
    return {"status": "ok"}


def installed_models():
    try:
        with urlopen(HOST + "/api/tags", timeout=2) as response:
            return {m["name"] for m in json.load(response)["models"]}
    except (URLError, TimeoutError):
        return None


@contextmanager
def local_model():
    process = None
    try:
        models = installed_models()
        if models is None:
            process = subprocess.Popen(["ollama", "serve"], cwd=ROOT, env=model_environment(),
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(60):
                time.sleep(0.25)
                models = installed_models()
                if models is not None or process.poll() is not None:
                    break
        if models is None:
            raise RuntimeError("请检查 Ollama 是否已安装，以及本地 11435 端口是否可用。")
        if MODEL not in models:
            raise RuntimeError(f"项目模型目录尚未准备好 {MODEL}，请查看 README 中的本地模型说明。")
        yield
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")))
    args = parser.parse_args()
    if os.environ.get("WEB_ENV", "development").lower() == "production":
        uvicorn.run(app, host=os.environ.get("WEB_HOST", "0.0.0.0"), port=args.port,
                    proxy_headers=True, forwarded_allow_ips=os.environ.get("WEB_TRUSTED_PROXIES", "127.0.0.1"),
                    log_level="info")
    else:
        subprocess.run(["docker", "compose", "up", "-d", "--wait", "db"], cwd=ROOT, check=True)
        with local_model():
            uvicorn.run(app, host=os.environ.get("WEB_HOST", "127.0.0.1"), port=args.port, log_level="info")
