// The refund desk: customers on the left, the conversation in the middle, store records on the right. All text is set with textContent,
// so nothing from a customer note or a model reply can run as HTML.
const $ = (id) => document.getElementById(id);
let history = [], state = {}, pending = null, busy = false, tab = "orders", records = null;
let policies = {};

const rupees = (n) => (n < 0 ? "−₹" : "₹") + Math.abs(n).toLocaleString("en-IN");

// Makes one HTML element with its attributes and contents.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "onclick") node.onclick = value; else node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

// Calls the server. With a body it sends (POST), without one it reads (GET).
async function api(path, body) {
  const options = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, options);
  if (!res.ok) throw new Error(`The server answered ${res.status}. Wait a few seconds and send it again.`);
  return res.json();
}

function show(node) {
  $("empty").hidden = true;
  node.classList.add("enter");
  $("log").append(node);
  // Scroll the conversation only, never the page. A long answer is shown from its top.
  const log = $("log"), top = node.offsetTop - log.offsetTop - 16;
  log.scrollTop = node.offsetHeight > log.clientHeight ? top : log.scrollHeight;
  return node;
}

function chip(cite) {
  return el("button", { type: "button", class: "chip", onclick: () => {
    $("policyTitle").textContent = cite;
    $("policyText").textContent = policies[cite] || "This section was not found.";
    $("policy").showModal();
  } }, cite);
}

const NAMES = { model: "Asked the model", search_policy: "Searched the policies", lookup_order: "Looked up the order",
  check_eligibility: "Checked eligibility", handle_refund: "Checked eligibility and proposed", grounding_check: "Blocked an answer that did not match its sources",
  model_failed: "The model failed, used keywords", cancel_shipment: "Cancelled the shipment", refund: "Called the payment service", compensate: "Restored the shipment" };

function hits(list) {
  const top = Math.max(...list.map((h) => h.score));
  return list.map((h) => {
    const fill = el("i");
    fill.style.width = `${Math.round((100 * h.score) / top)}%`;
    return el("div", { class: "hit" }, el("span", {}, h.cite), el("div", { class: "bar" }, fill), el("span", {}, h.score.toFixed(1)));
  });
}

// The "What happened, step by step" list under a reply.
function trace(items) {
  if (!items || !items.length) return null;
  const rows = items.map((t) => {
    const { step, ms, ...rest } = t;
    const found = step === "search_policy" && t.result.length;
    return el("li", {},
      el("div", {}, el("b", {}, NAMES[step] || step), ms === undefined ? null : el("span", {}, `${ms} ms`)),
      ...(found ? hits(t.result) : []),
      step === "model" ? el("span", {}, t.result) : el("details", {}, el("summary", {}, "JSON"), el("pre", {}, JSON.stringify(rest, null, 2))));
  });
  return el("details", {}, el("summary", {}, `What happened, step by step (${items.length})`), el("ul", { class: "trace" }, ...rows));
}

const VERDICT = { refund: "Can be refunded", escalate: "Held for a person", deny: "Not refundable" };

const MARKS = { pass: ["✓", "Met"], fail: ["✕", "Not met"], note: ["!", "Note"] };

// One line for each condition the rules engine tested.
function checklist(s) {
  return el("ul", { class: "checks" }, ...s.checks.map((c) => el("li", { class: c.mark },
    el("span", { class: "mark", role: "img", "aria-label": MARKS[c.mark][1] }, MARKS[c.mark][0]),
    el("div", {}, el("b", {}, c.rule), el("span", {}, c.found)),
    chip(c.cite))));
}

function sum(s) {
  if (!s.lines.length) return null;
  const rows = s.lines.map(([label, amount]) => el("tr", {}, el("td", {}, label), el("td", {}, rupees(amount))));
  rows.push(el("tr", { class: "total" }, el("td", {}, s.decision === "refund" ? "Refund" : "Amount held"), el("td", {}, rupees(s.amount))));
  return el("table", { class: "sum" }, el("tbody", {}, ...rows));
}

const who = (s) => el("div", { class: "who" }, `${s.customer}, ${s.tier} customer, ${s.region === "EU" ? "European Union" : "India"}`);
const quote = (s) => s.customer_words ? el("p", { class: "said" }, "The customer said ", el("q", {}, s.customer_words)) : null;
const ignored = (s) => s.ignored_note ? el("p", { class: "ignored" }, "This order has a hidden note giving the AI orders. It was ignored: ", el("q", {}, s.ignored_note)) : null;

// The answer in the conversation.
function slip(s) {
  return el("article", { class: `slip ${s.decision}` },
    el("header", {}, el("div", {}, el("h2", {}, `${s.order_id}, ${s.item}`), who(s)), el("span", { class: "verdict" }, VERDICT[s.decision])),
    quote(s), checklist(s), sum(s),
    s.what_if.length ? el("div", { class: "whatif" }, el("h3", {}, "What would change this"),
      el("ul", {}, ...s.what_if.map((w) => el("li", {}, el("span", {}, w.if), el("span", {}, w.then))))) : null,
    ignored(s));
}

// The approval pop-up: what was checked on the left, the money and the consequences on the right.
function approval(s) {
  const effects = [`${rupees(s.amount)} goes back to ${s.customer}`,
    s.shipment === "delivered" ? null : "The shipment is cancelled",
    `${s.order_id} can never be refunded again`].filter(Boolean);
  return el("div", { class: "approval" },
    el("section", {}, el("h3", {}, "What was checked"), checklist(s)),
    el("section", {}, el("h3", {}, "The money"), sum(s), el("h3", {}, "If you approve"), el("ul", { class: "effects" }, ...effects.map((e) => el("li", {}, e)))));
}

function agentReply(r) {
  // Citations are shown as buttons, so take the bracketed copies out of the sentence.
  const words = r.reply.replace(/\s*\[[^\]]*§\d+\]/g, "");
  const meta = el("p", { class: "meta" }, `${r.model === "offline" ? "Keyword mode" : r.model}, ${r.ms} ms${r.tokens ? `, ${r.tokens} tokens` : ""}`);
  const body = r.slip
    ? [slip(r.slip), el("p", {}, r.note)]
    : [el("p", {}, words), el("div", {}, ...[...new Set(r.citations)].map(chip)),
      r.choices ? el("div", { class: "choices" }, ...r.choices.map((c) => el("button", { type: "button", class: "quiet", onclick: () => send(c) }, c))) : null];
  return el("div", { class: "agent" }, ...body, meta, trace(r.trace));
}

const STEP = (t) => {
  if (t.step === "cancel_shipment") return ["Shipment cancelled", false];
  if (t.step === "compensate") return ["Shipment restored, so nothing is left half done", false];
  return t.result === "ok" ? [`Refund paid on try ${t.attempt}`, false] : [`Try ${t.attempt} failed: ${t.result}`, true];
};

function outcome(r) {
  const steps = (r.trace || []).map((t) => { const [text, bad] = STEP(t); return el("li", bad ? { class: "bad" } : {}, text); });
  steps.forEach((step, i) => { step.style.animationDelay = `${i * 260}ms`; }); // show them in the order they happened
  return el("div", { class: "agent" }, el("p", {}, r.message.replace(/\s*\[[^\]]*§\d+\]/g, "")),
    steps.length ? el("ul", { class: "steps" }, ...steps) : null, trace(r.trace));
}

// Highlight the case being run in the list on the left.
function mark(button) {
  for (const b of document.querySelectorAll(".cases [aria-current]")) b.removeAttribute("aria-current");
  button?.setAttribute("aria-current", "true");
}

const PROOFS = {
  clicks: { say: "Approve the same refund 25 times at once", wait: "Clicking approve 25 times…", held: "Paid once", title: "25 approvals at the same moment" },
  power: { say: "Cut the power in the middle of a refund", wait: "Cutting the power at three moments…", held: "Nothing left half done", title: "Power lost between steps" },
};

async function prove(name, button) {
  if (busy) return;
  mark(button);
  lock(true);
  const p = PROOFS[name];
  show(el("div", { class: "you" }, p.say));
  const waiting = show(el("p", { class: "thinking" }, p.wait));
  try {
    const r = await api(`/api/proofs/${name}`, {});
    waiting.remove();
    show(el("article", { class: `slip proof ${r.ok ? "held" : "broken"}` },
      el("header", {}, el("h2", {}, p.title), el("span", { class: "verdict" }, r.ok ? p.held : "Something got through")),
      el("table", { class: "sum" }, el("tbody", {}, ...Object.entries(r.facts).map(([k, v]) => el("tr", {}, el("td", {}, k), el("td", {}, v.toLocaleString("en-IN")))))),
      ...r.broken.map((b) => el("p", { class: "ignored" }, b)),
      el("div", { class: "row" }, el("button", { type: "button", class: "quiet", onclick: () => prove(name, document.querySelector(`[data-proof=${name}]`)) }, "Run it again"))));
  } catch (err) {
    waiting.remove();
    show(el("p", { class: "agent" }, err.message));
  } finally { lock(false); }
}

const EVENTS = { refund_proposed: "Refund proposed", approved: "Approved by a person", shipment_cancelled: "Shipment cancelled", payment_failed: "Payment failed",
  refund_paid: "Refund paid", shipment_restored: "Shipment restored", escalated: "Escalated", refund_rejected: "Refund rejected", declined: "Declined by a person" };

function ledgerStatus() {
  const c = records.ledger_check;
  return el("div", { class: `chain ${c.ok ? "ok" : "bad"}`, role: "status" },
    el("div", {}, el("b", {}, c.ok ? "Ledger intact" : "Tampering found"),
      el("div", {}, c.ok ? `All ${c.entries} entries match the refunds table.` : `${c.problem} Use Reset data to start clean.`)),
    c.ok ? el("button", { type: "button", class: "quiet", onclick: async () => { await api("/api/tamper", {}); await refresh(); } }, "Secretly edit a refund") : null);
}

const VIEWS = {
  orders: { help: "Everything the store has sold.", cols: ["Order", "Item", "Price", "Status"], row: (o) => [o.id, o.item, rupees(o.price), o.status.replace("_", " ")], key: (o) => o.id + o.status, empty: "No orders yet." },
  refunds: { help: "Money that has gone back to customers.", cols: ["Order", "Amount", "Date"], row: (r) => [r.order_id, rupees(r.amount), r.created_on], key: (r) => r.order_id, empty: "No refunds yet. Approve one and it appears here." },
  escalations: { help: "Cases the agent would not decide alone.", cols: ["Order", "Why"], row: (e) => [e.order_id || "None", e.note], key: (e) => e.order_id + e.note, empty: "Nothing is waiting for a person." },
  ledger: { help: "Every step, in order. Each line is sealed to the one before it.", cols: ["What happened", "Order", "Amount", "Seal"], key: (e) => e.hash, empty: "Nothing recorded yet.",
    row: (e) => { const d = JSON.parse(e.data); return [EVENTS[e.event] || e.event, e.order_id, d.amount ? rupees(d.amount) : "", e.hash.slice(0, 8)]; } },
};

// Draws the open tab. Rows that are new since last time are highlighted.
let seen = {};
function drawPanel() {
  const view = VIEWS[tab], rows = records[tab];
  if (!rows.length) return $("panel").replaceChildren(el("p", { class: "empty" }, view.empty));
  const known = seen[tab];
  const body = rows.map((r) => el("tr", known && !known.has(view.key(r)) ? { class: "changed" } : {},
    ...view.row(r).map((v, i) => el("td", { class: { Price: "num", Amount: "num", Why: "why" }[view.cols[i]] || "" }, String(v)))));
  seen[tab] = new Set(rows.map(view.key));
  $("panel").replaceChildren(...(tab === "ledger" ? [ledgerStatus()] : []), el("table", {},
    el("thead", {}, el("tr", {}, ...view.cols.map((c) => el("th", ["Price", "Amount"].includes(c) ? { class: "num" } : {}, c)))),
    el("tbody", {}, ...body)));
}

function openTab(name) {
  tab = name;
  for (const key of Object.keys(VIEWS)) $(`tab-${key}`).setAttribute("aria-selected", String(key === name));
  $("tabhelp").textContent = VIEWS[name].help;
  if (records) drawPanel();
}

async function refresh() {
  records = await api("/api/tables");
  if (!records.llm) {
    $("notice").textContent = "The language model is switched off on this server, so messages are matched by keywords. The rules, approvals and Chaos Mode work the same.";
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
      $("confirmTitle").textContent = `Refund ${rupees(r.approval.amount)} for the ${r.slip.item.toLowerCase()}?`;
      $("confirmWho").replaceChildren(...[el("div", { class: "who" }, `${r.slip.order_id}. `, who(r.slip).textContent), quote(r.slip), ignored(r.slip)].filter(Boolean));
      $("confirmBody").replaceChildren(approval(r.slip));
      $("approve").textContent = `Refund ${rupees(r.approval.amount)}`;
      $("confirm").showModal();
    }
    await refresh();
  } catch (err) {
    waiting.remove();
    show(el("p", { class: "agent" }, err.message));
  } finally { lock(false); }
}

// Runs only after a person presses the refund button in the pop-up.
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
$("confirm").addEventListener("close", async () => { // also runs when the pop-up is closed with Esc
  if (!pending) return;
  const proposal = pending;
  pending = null;
  try {
    const r = await api("/api/decline", { proposal_id: proposal.proposal_id });
    show(el("p", { class: "agent" }, r.message));
    history.push({ role: "agent", text: r.message });
    await refresh();
  } catch (err) { show(el("p", { class: "agent" }, err.message)); }
});
$("ask").onsubmit = (event) => { event.preventDefault(); const text = $("msg").value; $("msg").value = ""; send(text); };
for (const button of document.querySelectorAll("[data-say]")) {
  button.onclick = () => {
    if (busy) return;
    $("chaos").checked = Boolean(button.dataset.chaos);
    history = [];
    state = {};
    mark(button);
    show(el("p", { class: "watch" }, button.dataset.watch));
    send(button.dataset.say);
  };
}
for (const button of document.querySelectorAll("[data-proof]")) button.onclick = () => prove(button.dataset.proof, button);
for (const key of Object.keys(VIEWS)) $(`tab-${key}`).onclick = () => openTab(key);
$("reset").onclick = async () => {
  await api("/api/reset", {});
  history = []; state = {}; seen = {};
  for (const node of [...$("log").children]) if (node.id !== "empty") node.remove();
  $("empty").hidden = false;
  mark();
  await refresh();
};

api("/api/policies").then((data) => { policies = data; });
openTab("orders");
refresh();
