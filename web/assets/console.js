"use strict";

const byId = id => document.getElementById(id);
const turns = [];
let sessionId = null;
let busy = false;
let retry = null;
const narrowLayout = window.matchMedia("(max-width: 760px)");
const regionNames = {BR:"全国", SP:"圣保罗州", RJ:"里约热内卢州", MG:"米纳斯吉拉斯州"};

function element(tag, cls, value) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (value !== undefined) node.textContent = value;
  return node;
}
function regionName(code) {
  return regionNames[code] ? regionNames[code] + "（" + code + "）" : code;
}
function periodName(state) {
  if (!state || !state.start_date || !state.end_date_exclusive) return "";
  const start = new Date(state.start_date + "T00:00:00Z");
  const stop = new Date(state.end_date_exclusive + "T00:00:00Z");
  const months = (stop.getUTCFullYear() - start.getUTCFullYear()) * 12 + stop.getUTCMonth() - start.getUTCMonth();
  const year = start.getUTCFullYear() + " 年";
  if (months === 3) return year + "第" + "一二三四"[Math.floor(start.getUTCMonth() / 3)] + "季度";
  if (months === 6) return year + (start.getUTCMonth() === 0 ? "上半年" : "下半年");
  return state.start_date + " 至 " + state.end_date_exclusive + "（不含）";
}
function numberText(value) {
  const [whole, fraction] = String(value).split(".");
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (fraction !== undefined ? "." + fraction : "");
}
function signed(value) {
  return (Number(value) > 0 ? "+" : "") + numberText(value);
}
function displayConditions(turn) {
  const chatting = turn?.result.action === "chat";
  if (chatting) {
    const number = turn.number;
    turn = turns.findLast(item => item.number < number && item.result.action !== "chat");
  }
  const hidePanel = chatting && !turn;
  byId("query-view").classList.toggle("without-conditions", hidePanel);
  byId("context").hidden = hidePanel;
  byId("filter-toggle").hidden = hidePanel;
  byId("conditions-title").textContent = turn
    ? (chatting ? "上次查询 · 第 " : "第 ") + turn.number + " 轮查询条件" : "本轮口径";
  byId("conditions-empty").hidden = Boolean(turn);
  if (!turn) {
    byId("conditions").replaceChildren();
    return;
  }
  const state = turn.result.state;
  const fields = [
    ["客户州", (state.regions || []).map(regionName).join("、")],
    ["统计期间", periodName(state)]
  ];
  if (state.comparison) fields.push(["对比期", periodName(state.comparison) || "待确定本期后计算"]);
  if (turn.payment_scope) fields.push(["支付口径", turn.payment_scope]);
  byId("conditions").replaceChildren(...fields.map(([key, value]) => {
    const row = element("div");
    row.append(element("dt", "", key), element("dd", value ? "" : "unset", value || "未指定"));
    return row;
  }));
}
function addMetric(grid, label, value, cls = "", unavailable = false) {
  const row = element("div", "metric " + cls);
  row.append(element("dt", "", label), element("dd", unavailable ? "unavailable" : "", value));
  grid.append(row);
}
const recordFields = {
  paid_orders:["有支付记录的订单"," 笔"], total_paid_brl:["实付总额",""], avg_paid_per_order_brl:["每单平均实付",""],
  delivered_orders:["已送达订单"," 笔"], buyers:["买家"," 人"], repeat_buyers:["复购买家"," 人"], repurchase_pct:["期间复购率","%"]
};
function comparisonGroup(state, region, amounts, maximum) {
  const group = element("section", "result-group comparison");
  if (state.regions.length > 1) group.append(element("h3", "region-title", regionName(region)));
  const change = Number(amounts.change_brl);
  const changeLine = element("div", "comparison-change");
  if (amounts.change_pct === null) {
    changeLine.append(element("strong", "change-unavailable", "上期为零，环比无法计算"));
  } else {
    const direction = change > 0 ? "上升" : change < 0 ? "下降" : "持平";
    changeLine.append(element("span", "trend-label", "环比" + direction),
                      element("strong", change < 0 ? "change-value down" : "change-value", signed(amounts.change_pct) + "%"));
  }
  const difference = element("span", "difference", "差额 ");
  difference.append(element("b", "", signed(amounts.change_brl) + " BRL"));
  changeLine.append(difference);
  const bars = element("dl", "comparison-bars");
  for (const [name, period, value] of [["本期", state, amounts.current_paid_brl],
                                       ["上期", state.comparison, amounts.previous_paid_brl]]) {
    const row = element("div", "bar-row");
    const label = element("dt", "", name + " ");
    label.append(element("span", "", periodName(period)));
    const track = element("span", "bar-track");
    track.setAttribute("aria-hidden", "true");
    const fill = element("span", "bar-fill");
    fill.style.width = (maximum > 0 ? Number(value) / maximum * 100 : 0) + "%";
    track.append(fill);
    const amount = element("dd", "bar-amount", numberText(value));
    amount.append(track);
    row.append(label, amount);
    bars.append(row);
  }
  group.append(element("p", "currency-note", "金额单位 BRL"), changeLine, bars);
  return group;
}
function resultGroup(turn, region, record) {
  const group = element("section", "result-group");
  const state = turn.result.state;
  const payments = state.intent === "payments";
  if (state.regions.length > 1) group.append(element("h3", "region-title", regionName(region)));
  const grid = element("dl", payments ? "metric-grid" : "metric-grid repurchase");
  const primary = payments ? "total_paid_brl" : "repurchase_pct";
  for (const key of [primary, ...Object.keys(record).filter(k => k !== primary)]) {
    const value = record[key];
    const [label, unit] = recordFields[key];
    const amountLabel = payments && ["total_paid_brl", "avg_paid_per_order_brl"].includes(key) ? label + "（BRL）" : label;
    addMetric(grid, amountLabel, value === null ? "无合格订单" : numberText(value) + unit,
              key === primary ? "highlight" : "", value === null);
  }
  group.append(grid);
  return group;
}
function evidence(turn) {
  const details = element("details", "evidence");
  const n = turn.queries.length;
  details.append(element("summary", "", "查看计算依据 · " + n + " 次 SQL 查询"));
  if (n === 0) {
    details.append(element("p", "", "本轮数据库调用为 0 次。"));
    return details;
  }
  const comparison = turn.result.state.comparison;
  appendQueries(details, turn.queries, comparison ? turn.result.state.start_date : null);
  return details;
}
function appendQueries(container, queries, currentStart) {
  const statements = new Set(queries.map(q => q.sql));
  for (const sql of statements) {
    for (const call of queries.filter(item => item.sql === sql)) {
      const p = call.params;
      const which = currentStart ? (p.start_date === currentStart ? "本期" : "上期") : "查询期间";
      const params = element("div", "params");
      for (const [key, value] of Object.entries(p)) params.append(element("code", "", key + "=" + value));
      container.append(element("h4", "", which + "参数 · " + regionName(p.region)), params);
    }
    container.append(element("h4", "", "参数化 SQL"), element("pre", "sql", sql.trim()));
  }
}
const analysisTools = {
  query_payment_qoq: "支付总额季度环比",
  breakdown_payment_change: "拆解两季实付变化",
  query_monthly_trend: "月度趋势",
  query_repurchase: "期间复购"
};
const analysisFields = {
  group_key:"分组", month:"月份", current_paid_brl:"本期实付 (BRL)", previous_paid_brl:"上期实付 (BRL)",
  change_brl:"差额 (BRL)", change_pct:"环比", total_paid_brl:"实付 (BRL)",
  delivered_orders:"已送达订单", buyers:"买家", repeat_buyers:"复购买家", repurchase_pct:"复购率"
};
const analysisColumns = {
  query_payment_qoq: ["current_paid_brl", "previous_paid_brl", "change_brl", "change_pct"],
  breakdown_payment_change: ["group_key", "current_paid_brl", "previous_paid_brl", "change_brl"],
  query_repurchase: ["delivered_orders", "buyers", "repeat_buyers", "repurchase_pct"]
};
const analysisPayments = {
  all:"全部支付方式", credit_card:"信用卡", debit_card:"借记卡", voucher:"代金券",
  boleto:"银行缴款单", not_defined:"未定义支付方式", UNKNOWN:"未记录"
};
function changeDirection(change) {
  return Number(change) > 0 ? "上升" : Number(change) < 0 ? "下降" : "持平";
}
function analysisGroupName(step, value) {
  return step.params.dimension === "state" && value !== "UNKNOWN"
    ? regionName(value) : (analysisPayments[value] || value);
}
function analysisPaymentScope(params) {
  const method = analysisPayments[params.payment_type];
  if (!method) return "";
  const scopes = {
    method_amount: "只计入" + method + "支付记录",
    order_total: "用过" + method + "的订单按整单实付",
    other_methods: "排除" + method + "支付记录",
    without_method_orders: "排除用过" + method + "的整笔订单"
  };
  return scopes[params.amount_scope] || method;
}
function analysisOutcome(step) {
  const first = step.rows[0];
  const region = regionNames[step.params.region] || step.params.region;
  const method = analysisPayments[step.params.payment_type] || "";
  if (!first) return "这段期间没有符合条件的数据。";
  if (step.tool === "query_payment_qoq") {
    const scope = region + (method === "全部支付方式" ? "" : method) + "实付";
    const qualifier = method && ![undefined, "all", "method_amount"].includes(step.params.amount_scope)
      ? region + "实付（" + analysisPaymentScope(step.params) + "）" : scope;
    if (first.change_pct === null) {
      return qualifier + "为 " + numberText(first.current_paid_brl) + " BRL。上期为零，无法计算环比。";
    }
    return qualifier + "环比 " + signed(first.change_pct) + "%。";
  }
  if (step.tool === "breakdown_payment_change") {
    const change = Number(first.change_brl);
    const type = step.params.dimension === "state" ? "各州" : "各支付方式";
    if (change === 0) {
      const last = Number(step.rows.at(-1).change_brl);
      return type + (last === 0 ? "实付均持平。" : last > 0 ? "的实付金额均未减少。" : "的实付金额均未增加。");
    }
    const direction = change > 0 ? "增加" : "减少";
    const extreme = step.rows.reduce((best, row) =>
      (Number(row.change_brl) - Number(best.change_brl)) * Math.sign(change) > 0 ? row : best);
    return analysisGroupName(step, extreme.group_key) + "实付" + direction + "最多，" +
      direction + " " + numberText(extreme.change_brl.replace(/^-/, "")) + " BRL。";
  }
  if (step.tool === "query_repurchase") {
    return first.repurchase_pct === null ? region + "在这段期间没有符合条件的买家。" :
      region + "期间复购率为 " + numberText(first.repurchase_pct) + "%。";
  }
  const amount = step.params.metric !== "orders";
  const key = amount ? "total_paid_brl" : "delivered_orders";
  const peak = step.rows.reduce((best, row) => Number(row[key]) > Number(best[key]) ? row : best);
  const label = amount ? "月度实付" : "月度已送达订单数";
  if (step.rows.every(row => Number(row[key]) === 0)) return region + "各月的" + label + "均为 0。";
  return region + label + "最高值出现在 " + peak.month + "，为 " + numberText(peak[key]) +
    (amount ? " BRL。" : " 笔。");
}
function analysisStep(step, outcome, queries) {
  const section = element("section", "analysis-step");
  const {region, start_date, end_date, previous_start_date} = step.params;
  const title = analysisTools[step.tool] + " · " + regionName(region);
  section.append(element("h3", "", title));
  if (step.branch_change_brl !== undefined) {
    section.append(element("p", "analysis-trigger", "首步实付" + changeDirection(step.branch_change_brl) + "后追加查询"));
  }
  section.append(element("p", "analysis-finding", outcome));
  const dates = (previous_start_date || start_date) + " 至 " + end_date + "（不含）";
  section.append(element("p", "answer-scope", [dates, analysisPaymentScope(step.params)].filter(Boolean).join(" · ")));
  const details = element("details", "evidence analysis-step-details");
  const summary = queries.length ? "查看结果、参数和 SQL · " + queries.length + " 次查询" : "查看完整结果";
  details.append(element("summary", "", summary));
  if (step.rows.length) {
    const fields = analysisColumns[step.tool] ||
      ["month", step.params.metric === "orders" ? "delivered_orders" : "total_paid_brl"];
    const table = element("table", "analysis-table");
    table.setAttribute("aria-label", title);
    const head = table.createTHead().insertRow();
    for (const key of fields) head.append(element("th", "", analysisFields[key]));
    const body = table.createTBody();
    for (const row of step.rows) {
      const tr = body.insertRow();
      for (const key of fields) {
        const value = row[key];
        let label = value === null ? (key === "change_pct" ? "上期为零" : "—") : numberText(value);
        if (key === "group_key") label = analysisGroupName(step, value);
        if (key === "month") label = value;
        if (key.endsWith("_pct") && value !== null) label += "%";
        tr.append(element("td", "", label));
      }
    }
    const scroll = element("div", "analysis-scroll");
    scroll.append(table);
    details.append(scroll);
  }
  if (queries.length) {
    appendQueries(details, queries, step.tool === "query_payment_qoq" ? start_date : null);
  }
  if (step.rows.length || queries.length) section.append(details);
  return section;
}
function appendAnalysis(card, turn) {
  const steps = turn.result.tool_steps;
  const outcomes = steps.map(analysisOutcome);
  if (outcomes.length) card.append(element("p", "analysis-conclusion", outcomes.slice(0, 2).join(" ")));
  if (turn.result.message) card.append(element("p", "analysis-note", turn.result.message));

  const details = element("details", "evidence analysis-process");
  details.append(element("summary", "", "查看分析过程 · " + steps.length + " 次工具调用"));
  const list = element("ol", "analysis-steps");
  // Older saved turns contain only the ordered SQL trace. Each existing tool has a fixed query count.
  const counts = steps.map(step => step.sql_count ?? (step.tool === "query_payment_qoq" ? 2 : 1));
  const traceMatches = counts.reduce((total, count) => total + count, 0) === turn.queries.length;
  let cursor = 0;
  for (const [index, step] of steps.entries()) {
    const next = cursor + counts[index];
    const queries = traceMatches ? turn.queries.slice(cursor, next) : [];
    const item = element("li", "");
    item.append(analysisStep(step, outcomes[index], queries));
    list.append(item);
    cursor = next;
  }
  details.append(list);
  if (!traceMatches) details.append(evidence(turn));
  card.append(details);
}
function questionButton(text) {
  const button = element("button", "chip", text);
  button.type = "button";
  button.addEventListener("click", () => sendQuestion(text));
  return button;
}
function answerTitle(result) {
  if (result.action === "chat") return "Olist 助手";
  if (result.action === "analysis") return "经营分析";
  if (result.action === "clarify") return "需要补充条件";
  if (result.action !== "query") return "数据说明";

  const {regions, intent, payment_type, amount_scope} = result.state;
  const region = regions.length === 1 ? (regionNames[regions[0]] || regions[0]) : "";
  if (intent !== "payments") return region + "期间复购率";
  const method = amount_scope === "method_amount" ? analysisPayments[payment_type] || "" : "";
  return region + method + (result.comparison_records ? "实付环比" : "实付总额");
}
function makeTurn(turn, latest) {
  const result = turn.result;
  const article = element("article", "turn");
  article.id = "turn-" + turn.number;
  article.tabIndex = -1;
  article.dataset.requestId = turn.request_id;
  article.setAttribute("aria-label", "第 " + turn.number + " 轮");
  const card = element("div", "answer-card");
  card.append(element("p", "request", "第 " + turn.number + " 轮 · " + turn.question),
              element("h2", "answer-heading", answerTitle(result)));
  if (result.action === "query") {
    const comparisons = result.comparison_records;
    const scope = comparisons ? [] : [periodName(result.state)];
    if (turn.payment_scope) scope.push(turn.payment_scope);
    if (scope.length) card.append(element("p", "answer-scope", scope.join(" · ")));
    if (comparisons) {
      const maximum = Math.max(0, ...Object.values(comparisons).flatMap(pair =>
        [Number(pair.current_paid_brl), Number(pair.previous_paid_brl)]));
      for (const region of result.state.regions) {
        card.append(comparisonGroup(result.state, region, comparisons[region], maximum));
      }
    } else {
      for (const region of result.state.regions) card.append(resultGroup(turn, region, result.records[region]));
    }
  } else if (result.action === "analysis") {
    appendAnalysis(card, turn);
  } else {
    card.append(element("p", "answer-message", result.message));
    if (latest && turn.choices.length) {
      const choices = element("div", "choices");
      for (const choice of turn.choices) choices.append(questionButton(choice));
      card.append(choices);
    }
  }
  if (result.action !== "analysis" && result.action !== "chat") card.append(evidence(turn));
  article.append(card);
  return article;
}
function updateHistory() {
  const history = byId("history");
  history.replaceChildren();
  if (!turns.length) history.append(element("p", "history-empty", "查询后，可以在这里回看每一轮的结果。"));
  for (const turn of turns) {
    const button = element("button", "history-item");
    button.type = "button";
    button.title = turn.question;
    button.dataset.turn = String(turn.number);
    button.setAttribute("aria-controls", "turn-" + turn.number);
    button.append(element("small", "", "第 " + turn.number + " 轮"), element("span", "", turn.question));
    button.addEventListener("click", () => {
      showPage("query");
      selectTurn(turn, true);
    });
    history.append(button);
  }
}
function selectTurn(turn, jump = false) {
  const latest = turns.at(-1);
  const reviewing = Boolean(turn && turn !== latest);
  const article = turn ? byId("turn-" + turn.number) : null;
  for (const button of byId("history").querySelectorAll(".history-item")) {
    const selected = turn && button.dataset.turn === String(turn.number);
    button.classList.toggle("active", selected);
    if (selected) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
  }
  byId("transcript").querySelector(".reviewed")?.classList.remove("reviewed");
  if (reviewing) article.classList.add("reviewed");
  displayConditions(turn);
  byId("review-notice").hidden = !reviewing;
  const currentQuery = turns.findLast(item => item.result.action !== "chat");
  const reviewContext = currentQuery ? "，追问将沿用第 " + currentQuery.number + " 轮条件" : "";
  byId("review-message").textContent = reviewing
    ? "正在回看第 " + turn.number + " 轮" + reviewContext + "。" : "";
  const followups = byId("followups");
  if (followups) followups.hidden = reviewing;
  if (jump && article) {
    article.focus({preventScroll:true});
    article.scrollIntoView({block:"start"});
  }
}
function updateFollowups(turn) {
  byId("followups")?.remove();
  if (!turn) return;
  const chatting = turn.result.action === "chat";
  const queryTurn = chatting ? turns.findLast(item => item.result.action !== "chat") : turn;
  if (!queryTurn) return;
  const state = queryTurn.result.state;
  const q = [];
  if (queryTurn.result.action === "query" && state.intent === "payments") {
    if (!state.comparison && periodName(state).endsWith("季度")) q.push("和上个季度比呢？");
    if (state.payment_type === "credit_card") q.push("换成借记卡呢？");
    if (state.payment_type !== "credit_card") q.push("只看信用卡。");
    if (state.comparison) q.push("只看本期。");
  } else if (chatting && queryTurn.result.action === "clarify") {
    q.push(...queryTurn.choices);
  }
  if (!q.length) return;
  const area = element("div", "followups");
  area.id = "followups";
  area.setAttribute("aria-label", "可继续追问");
  area.append(element("span", "", "继续查"));
  (queryTurn.result.action === "query" ? q.slice(0,2) : q).forEach(s => area.append(questionButton(s)));
  const card = byId("turn-" + turn.number).querySelector(".answer-card");
  if (chatting) card.append(area);
  else card.querySelector(".evidence").before(area);
}
function refreshControls() {
  const sendingAllowed = Boolean(sessionId) && !busy;
  byId("send").disabled = !sendingAllowed || !byId("question").value.trim();
  byId("new-chat").disabled = busy;
  byId("question").readOnly = busy;
  document.querySelectorAll(".example,.chip").forEach(b => { b.disabled = !sendingAllowed; });
  const conn = byId("connection");
  conn.classList.toggle("ready", Boolean(sessionId));
  conn.textContent = sessionId ? "本地会话 · " + turns.length + " 轮问答" : (busy ? "正在建立本地会话…" : "尚未建立会话");
}
function setLanding(visible) {
  const slot = byId(visible ? "home-composer" : "conversation-dock");
  const composer = byId("composer-area");
  const input = byId("question");
  const restoreFocus = composer.parentElement !== slot && document.activeElement === input;
  if (composer.parentElement !== slot) slot.append(composer);
  const examples = byId("example-queries");
  const examplesSlot = byId(visible ? "home-examples" : "conversation-dock");
  if (examples.parentElement !== examplesSlot) {
    examplesSlot.append(examples);
    examples.open = visible;
  }
  byId("welcome").hidden = !visible;
  byId("app").classList.toggle("landing", visible);
  input.placeholder = visible ? "例如，圣保罗州第二季度的信用卡实付是多少？" : "继续聊天，或输入查询";
  if (restoreFocus) input.focus({preventScroll:true});
}
function renderSession() {
  const latest = turns.at(-1);
  setLanding(!latest);
  const transcript = byId("transcript");
  const count = transcript.childElementCount;
  if (count && transcript.lastElementChild.dataset.requestId !== turns[count - 1]?.request_id) {
    transcript.replaceChildren();
  }
  if (transcript.childElementCount < turns.length) {
    transcript.lastElementChild?.querySelector(".choices")?.remove();
    for (const turn of turns.slice(transcript.childElementCount)) transcript.append(makeTurn(turn, turn === latest));
  }
  updateHistory();
  updateFollowups(latest);
  selectTurn(latest);
}
function feedback(text = "") {
  byId("feedback").textContent = text;
  byId("feedback").hidden = !text;
}
async function api(path, options = {}) {
  const response = await fetch(path, {cache:"no-store", ...options});
  const body = await response.json();
  if (!response.ok) {
    const error = new Error(typeof body.detail === "string" ? body.detail : "请求未完成，请检查输入后重试。");
    error.status = response.status;
    throw error;
  }
  return body;
}
function rememberSession() {
  window.history.replaceState({...window.history.state, olistChat:{sessionId, pending:retry}}, "");
}
async function startSession(restore = false) {
  if (busy) return;
  busy = true;
  feedback();
  refreshControls();
  try {
    const saved = restore ? window.history.state?.olistChat : null;
    let session;
    if (saved?.sessionId) {
      try {
        session = await api("/api/sessions/" + encodeURIComponent(saved.sessionId));
      } catch (error) {
        if (error.status !== 404) throw error;
      }
    }
    if (!session) session = await api("/api/sessions", {method:"POST"});
    sessionId = session.session_id;
    turns.splice(0, turns.length, ...session.turns);
    const pending = saved?.pending;
    const unfinished = pending && !turns.some(turn => turn.request_id === pending.request_id);
    retry = unfinished && saved.sessionId === sessionId && pending.expected_turns === turns.length ? pending : null;
    byId("question").value = unfinished ? pending.question : "";
    rememberSession();
    renderSession();
    if (turns.length) byId("turn-" + turns.at(-1).number).scrollIntoView({block:"start"});
    else byId("chat-scroll").scrollTop = 0;
    if (!restore) {
      showPage("query");
      byId("question").focus({preventScroll:true});
    }
  } catch (error) {
    if (!restore) showPage("query");
    feedback(restore ? "无法连接本地服务，服务恢复后可刷新重试。" : "无法建立新会话，请稍后重试。");
  } finally {
    busy = false;
    refreshControls();
  }
}
async function sendQuestion(input) {
  const text = input.trim();
  if (!text || !sessionId || busy) return;
  const payload = retry?.question === text ? retry :
    {question:text, request_id:crypto.randomUUID(), expected_turns:turns.length};
  retry = payload;
  rememberSession();
  busy = true;
  feedback();
  const moveFocus = document.activeElement?.matches(".example,.chip,#send");
  byId("question").value = "";
  setLanding(false);
  if (moveFocus) byId("question").focus({preventScroll:true});
  selectTurn(turns.at(-1));
  byId("pending-question").textContent = text;
  byId("pending").hidden = false;
  refreshControls();
  byId("pending").scrollIntoView({block:"end"});
  try {
    const turn = await api("/api/sessions/" + sessionId + "/messages", {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)
    });
    if (!turns.some(item => item.request_id === turn.request_id)) turns.push(turn);
    retry = null;
    rememberSession();
    byId("pending").hidden = true;
    renderSession();
    byId("turn-" + turn.number).scrollIntoView({block:"start"});
  } catch (error) {
    byId("pending").hidden = true;
    if (error.status === 404) sessionId = null;
    if (error.status === 409) {
      retry = null;
      try {
        const snapshot = await api("/api/sessions/" + sessionId);
        turns.splice(0,turns.length,...snapshot.turns);
      } catch { /* Keep the local history until the service responds again. */ }
    }
    rememberSession();
    renderSession();
    byId("question").value = text;
    feedback(error.status ? error.message : "无法连接本地服务。问题已保留，可以再次发送。");
  } finally {
    busy = false;
    refreshControls();
  }
}
function closeConditions(restoreFocus = true) {
  const wasOpen = !byId("scrim").hidden;
  if (!wasOpen) return;
  const panel = byId("context");
  panel.classList.remove("open");
  panel.removeAttribute("role");
  panel.removeAttribute("aria-modal");
  byId("scrim").hidden = true;
  byId("filter-toggle").setAttribute("aria-expanded", "false");
  for (const node of document.querySelectorAll(".topbar,.chat-pane,#conversation-dock")) node.inert = false;
  if (restoreFocus) byId("filter-toggle").focus();
}
function openConditions() {
  const panel = byId("context");
  panel.classList.add("open");
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-modal", "true");
  byId("filter-toggle").setAttribute("aria-expanded", "true");
  byId("scrim").hidden = false;
  for (const node of document.querySelectorAll(".topbar,.chat-pane,#conversation-dock")) node.inert = true;
  byId("close-conditions").focus();
}
function showPage(page) {
  const app = byId("app");
  if (app.dataset.page === page) return;
  closeConditions(false);
  app.dataset.page = page;
  for (const name of ["query", "dataset", "history"]) {
    byId(name + "-view").hidden = name !== page;
    const button = byId(name + "-page");
    if (name === page) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  if (page === "query") {
    const selected = byId("history").querySelector("[aria-current]");
    byId("turn-" + selected?.dataset.turn)?.scrollIntoView({block:"start"});
  }
}
document.querySelectorAll("button[data-page]").forEach(button => button.addEventListener("click", () => {
  showPage(button.dataset.page);
  if (button.closest(".secondary-view")) byId(button.dataset.page + "-page").focus();
}));
byId("filter-toggle").addEventListener("click", openConditions);
byId("close-conditions").addEventListener("click", () => closeConditions());
byId("scrim").addEventListener("click", () => closeConditions());
document.addEventListener("keydown", event => {
  if (byId("scrim").hidden) return;
  if (event.key === "Escape") closeConditions();
  if (event.key === "Tab") event.preventDefault();
});
narrowLayout.addEventListener("change", () => closeConditions());
byId("new-chat").addEventListener("click", () => startSession());
byId("return-latest").addEventListener("click", () => selectTurn(turns.at(-1), true));
byId("transcript").addEventListener("click", event => {
  const summary = event.target.closest("summary");
  if (summary) selectTurn(turns.find(turn => turn.request_id === summary.closest(".turn").dataset.requestId));
});
document.querySelectorAll(".example").forEach(button => button.addEventListener("click", () => sendQuestion(button.dataset.question)));
byId("composer").addEventListener("submit", event => {event.preventDefault();sendQuestion(byId("question").value);});
byId("question").addEventListener("input",refreshControls);
byId("question").addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    sendQuestion(byId("question").value);
  }
});
renderSession();
startSession(true);
