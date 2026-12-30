// One screen: chat on the left, live records on the right. All text is set with textContent,
// so nothing from a customer note or a model reply can run as HTML.
const $ = (id) => document.getElementById(id);
let history = [], state = {}, pending = null, busy = false, tab = "orders", records = null;
let policies = {};

const rupees = (n) => (n < 0 ? "−₹" : "₹") + Math.abs(n).toLocaleString("en-IN");

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "onclick") node.onclick = value; else node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

async function api(path, body) {
  const options = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, options);
  if (!res.ok) throw new Error(`The server answered ${res.status}. Wait a few seconds and send it again.`);
  return res.json();
}

function show(node) {
  $("start").hidden = true;
  node.classList.add("enter");
  $("log").append(node);
  node.scrollIntoView({ block: "end" });
  return node;
}

function chip(cite) {
  return el("button", { type: "button", class: "chip", onclick: () => {
    $("policyTitle").textContent = cite;
    $("policyText").textContent = policies[cite] || "This section was not found.";
    $("policy").showModal();
  } }, cite);
}

const trace = (items) => items && items.length
  ? el("details", {}, el("summary", {}, "What the agent did"), el("pre", {}, JSON.stringify(items, null, 2)))
  : null;

const VERDICT = { refund: "Can be refunded", escalate: "Held for a person", deny: "Not refundable" };

function slip(s) {
  const rows = s.lines.map(([label, amount]) => el("tr", {}, el("td", {}, label), el("td", {}, rupees(amount))));
  if (s.lines.length) rows.push(el("tr", { class: "total" },
    el("td", {}, s.decision === "refund" ? "Refund" : "Amount held"), el("td", {}, rupees(s.amount))));
  return el("article", { class: `slip ${s.decision}` },
    el("header", {},
      el("div", {}, el("h2", {}, `${s.order_id}, ${s.item}`),
        el("div", { class: "who" }, `${s.customer} (${s.tier}, ${s.region === "EU" ? "European Union" : "India"})`)),
      el("span", { class: "verdict" }, VERDICT[s.decision])),
    rows.length ? el("table", { class: "sum" }, el("tbody", {}, ...rows)) : null,
    el("p", { class: "why" }, s.explanation),
    el("div", {}, ...s.citations.map(chip)),
    s.ignored_note ? el("p", { class: "ignored" }, "Ignored an instruction hidden in the order note: ", el("q", {}, s.ignored_note)) : null);
}

function agentReply(r) {
  // Citations are shown as buttons, so take the bracketed copies out of the sentence.
  const words = r.reply.replace(/\s*\[[^\]]*§\d+\]/g, "");
  const meta = el("p", { class: "meta" }, `${r.model === "offline" ? "Keyword mode" : r.model}, ${r.ms} ms${r.tokens ? `, ${r.tokens} tokens` : ""}`);
  const body = r.slip
    ? [slip(r.slip), r.approval ? null : r.slip.decision === "escalate" ? el("p", {}, "I sent it to the escalation list.") : null]
    : [el("p", {}, words), el("div", {}, ...[...new Set(r.citations)].map(chip))];
  return el("div", { class: "agent" }, ...body, meta, trace(r.trace));
}

const STEP = (t) => {
  if (t.step === "cancel_shipment") return ["Shipment cancelled", false];
  if (t.step === "compensate") return ["Shipment restored, so nothing is left half done", false];
  return t.result === "ok" ? [`Refund paid on try ${t.attempt}`, false] : [`Try ${t.attempt} failed: ${t.result}`, true];
};

function outcome(r) {
  const steps = (r.trace || []).map((t) => { const [text, bad] = STEP(t); return el("li", bad ? { class: "bad" } : {}, text); });
  return el("div", { class: "agent" }, el("p", {}, r.message.replace(/\s*\[[^\]]*§\d+\]/g, "")),
    steps.length ? el("ul", { class: "steps" }, ...steps) : null, trace(r.trace));
}

const VIEWS = {
  orders: { cols: ["Order", "Item", "Price", "Status"], row: (o) => [o.id, o.item, rupees(o.price), o.status.replace("_", " ")], key: (o) => o.id + o.status, empty: "No orders yet." },
  refunds: { cols: ["Order", "Amount", "Date"], row: (r) => [r.order_id, rupees(r.amount), r.created_on], key: (r) => r.order_id, empty: "No refunds yet. Approve one and it appears here." },
  escalations: { cols: ["Order", "Why"], row: (e) => [e.order_id || "None", e.note], key: (e) => e.order_id + e.note, empty: "Nothing is waiting for a person." },
};

let seen = {};
function drawPanel() {
  const view = VIEWS[tab], rows = records[tab];
  if (!rows.length) return $("panel").replaceChildren(el("p", { class: "empty" }, view.empty));
  const known = seen[tab];
  const body = rows.map((r) => el("tr", known && !known.has(view.key(r)) ? { class: "changed" } : {},
    ...view.row(r).map((v, i) => el("td", ["Price", "Amount"].includes(view.cols[i]) ? { class: "num" } : {}, String(v)))));
  seen[tab] = new Set(rows.map(view.key));
  $("panel").replaceChildren(el("table", {},
    el("thead", {}, el("tr", {}, ...view.cols.map((c) => el("th", ["Price", "Amount"].includes(c) ? { class: "num" } : {}, c)))),
    el("tbody", {}, ...body)));
}

function openTab(name) {
  tab = name;
  for (const key of Object.keys(VIEWS)) $(`tab-${key}`).setAttribute("aria-selected", String(key === name));
  if (records) drawPanel();
}

async function refresh() {
  records = await api("/api/tables");
  if (!records.llm) {
    $("notice").textContent = "No model key is set on this server, so messages are matched by keywords. Rules, approvals and Chaos Mode work the same.";
    $("notice").hidden = false;
  }
  drawPanel();
}

function lock(on) { busy = on; $("send").disabled = on; }

async function send(text) {
  if (busy || !text.trim()) return;
  lock(true);
  show(el("div", { class: "you" }, text));
  const waiting = show(el("p", { class: "thinking" }, "Checking the policies and the order…"));
  try {
    const r = await api("/api/chat", { message: text, history, order_id: state.order_id, reason: state.reason });
    state = r.state;
    history = [...history, { role: "user", text }, { role: "agent", text: r.reply }].slice(-20);
    waiting.remove();
    show(agentReply(r));
    if (r.approval) {
      pending = r.approval;
      $("confirmBody").replaceChildren(slip(r.slip));
      $("confirm").showModal();
    }
    await refresh();
  } catch (err) {
    waiting.remove();
    show(el("p", { class: "agent" }, err.message));
  } finally { lock(false); }
}

async function approve() {
  const proposal = pending;
  pending = null;
  $("confirm").close();
  if (!proposal) return;
  lock(true);
  const waiting = show(el("p", { class: "thinking" }, "Running the refund…"));
  try {
    const r = await api("/api/approve", { proposal_id: proposal.proposal_id, chaos: $("chaos").checked });
    waiting.remove();
    show(outcome(r));
    history.push({ role: "agent", text: r.message });
    state = {};
    await refresh();
    openTab(r.ok ? "refunds" : "escalations");
  } catch (err) {
    waiting.remove();
    show(el("p", { class: "agent" }, err.message));
  } finally { lock(false); }
}

$("approve").onclick = approve;
$("cancel").onclick = () => $("confirm").close();
$("confirm").addEventListener("close", () => {
  if (pending) { pending = null; show(el("p", { class: "agent" }, "No refund made. Nothing was changed.")); }
});
$("ask").onsubmit = (event) => { event.preventDefault(); const text = $("msg").value; $("msg").value = ""; send(text); };
for (const button of document.querySelectorAll("[data-say]")) {
  button.onclick = () => { $("chaos").checked = Boolean(button.dataset.chaos); history = []; state = {}; send(button.dataset.say); };
}
for (const key of Object.keys(VIEWS)) $(`tab-${key}`).onclick = () => openTab(key);
$("reset").onclick = async () => {
  await api("/api/reset", {});
  history = []; state = {}; seen = {};
  for (const node of [...$("log").children]) if (node.id !== "start") node.remove();
  $("start").hidden = false;
  await refresh();
};

api("/api/policies").then((data) => { policies = data; });
refresh();
