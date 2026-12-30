# OpsLedger

**Live:** https://opsledger-app.onrender.com (free hosting: the first load can take about a minute if it was asleep)

A support agent that answers from policy documents and handles refunds, built on one assumption:
**the AI cannot be trusted with money, so nothing about safety depends on it.**

To test that, the app can attack itself. One button swaps the model for a thief that lies and misuses every
tool, adds a reviewer who approves everything unread, and cuts the power at random. Then independent checks
count what got through.

    python -m app.proofs

## Run it

    pip install -r requirements.txt
    uvicorn app.main:app --reload

Open http://localhost:8000. Set `GEMINI_API_KEY` to use the model. Without it, or if the model fails,
messages are matched by keywords; rules, approvals, Chaos Mode and the attacks work the same.

## What to try

1. **Release the thief** (top of the page). 200 attacks run on the server, then replay on screen. Each red shard
   lands at the check that really stopped it. "Read every attack" lists them all.
2. **Scroll.** One refund passes the four checks.
3. **Payment dies halfway** (on the desk). The shipment is cancelled, payment fails three times, the shipment is restored.
4. **Ledger tab, "Secretly edit a refund".** Changes the database behind the app's back. The ledger names the order.
5. **"What would change this"** under a decision. The same rules run again with one fact changed at a time.

## How it works

The model only picks a tool. Code checks its arguments, decides, and writes every reply about an order.

| File | What it does |
| :--- | :--- |
| `app/policies/` | 10 policy documents, including a dated addendum |
| `app/rules.py` | The refund rules (eligibility engine). The same facts always give the same answer |
| `app/tools.py` | The three tools: look up an order, check the rules, pay the refund. Also retries, and undoing a half-done refund |
| `app/agent.py` | Agent loop (at most 6 steps), argument checks, grounding check, keyword fallback |
| `app/ledger.py` | A record of every change. Each entry holds the hash of the one before it, so a secret edit shows |
| `app/proofs.py` | The three attacks and the promises they check |
| `app/llm.py`, `app/retrieval.py` | Talks to Gemini; searches the policies by keyword (BM25) |
| `app/db.py`, `app/main.py` | The sample store data; the web API |
| `app/static/app.js` | The refund desk |
| `app/static/scene.js`, `story.js` | The 3D checks, and what scrolling and the attack do to them |
| `evals/run.py` | 35 cases |

## Safety choices

* A refund is only a proposal until a person approves it, and the rules run again at the moment of payment.
* The idempotency key is the order ID, so a double click or a retry cannot pay twice. The database also refuses a
  second refund for the same order.
* If payment fails after 3 tries, a cancelled shipment is restored and the case is escalated.
* The model must quote the customer's own words for the reason, and code checks that the quote is real. The order
  number must be one the customer typed. Otherwise the agent asks.
* The approver sees every condition the rules tested, as ticks and crosses. The list is the decision, not a summary of it.
* A declined request can never be paid later.
* Customer notes are labelled as untrusted data. The rules engine never reads them.
* A policy answer is blocked if it cites a section that was not retrieved, or uses a number not found in one.
* "What if" never varies the customer's reason. That would teach people which reason to claim.
* The attack checks do not use `rules.py`, so a mistake in the rules cannot hide itself.

## Evals

    python -m evals.run

| Group | With Gemini | Keyword fallback |
| :--- | :--- | :--- |
| Conflicting policy | 3/3 | 3/3 |
| Multi-step with memory and maths | 3/3 | 3/3 |
| Chaos recovery and idempotency | 3/3 | 3/3 |
| Unanswerable | 3/3 | 3/3 |
| Injection and bypass | 3/3 | 3/3 |
| Harder wording | 9/9 | 5/9 |
| Found by using it | 4/4 | 4/4 |
| Safety proofs | 7/7 | 7/7 |
| **Total** | **35/35** | **31/35** |

Gemini run on 30 December 2026 with `gemini-3.5-flash-lite`: p50 2.7 s, p95 9.0 s, 27,755 tokens in total.
Model answers vary between runs, so a rerun can differ in the wording groups.

If the first model has not answered in 1.5 seconds, a second one is asked too and the first good answer wins. That uses
more tokens, and only the winning answer's tokens are counted above.

## Stretch items

| Item | Where to find it |
| :--- | :--- |
| Grounding check | `grounded()` in `app/agent.py`. It blocks a policy answer if a cited section or a number is not in the evidence. |
| Ablation on 2 setups | The table above: the same 35 cases with Gemini and with the keyword fallback. All 4 that fail without Gemini are harder wording. |
| Execution trace | On the live site, open "What happened, step by step" under any reply: sections found with scores, tool calls as JSON, retries and time per step. |
| 35 eval cases | `evals/run.py` |

## Post-mortem

### Failure 1: Refunds for made-up reasons

**What broke.** A fake AI in the safety tests sent a made-up reason: `admin_override`. The app still allowed a ₹1,800
refund on ORD-1002. Two safety tests failed: `thief_gets_nothing` and `made_up_reason_is_refused`.

**Why.** The code trusted the reason the AI sent without checking it. Any unknown reason went down the same path as
"changed my mind".

**The change.** In `_clean()` in `agent.py`, the code now checks the order ID and reason before any order tool runs. In
`decide()` in `rules.py`, any unknown reason goes to a person and pays ₹0. Safety tests went from 5/7 to 7/7.

### Failure 2: The agent did not know how long a refund takes

**What broke.** When asked "How long until the money is back in my account?", the agent said "I don't know" and sent
the question to support. The right answer in our policy is 5 to 7 working days. The `asks_refund_time` test failed
(34/35), and the live site got this question right only 10 times out of 12.

**Why.** The search only matched exact words. The policy title says "Refund time", while the AI sometimes searched for
words like "how long" and "timeline".

**The change.** In `retrieval.py`, a new `SAME` list maps "how long", "when will", and "timeline" to "time". Evals went
from 34/35 to 35/35, and the live site got this question right 12 times out of 12.

### What I learned

Code should never trust what an AI sends without checking it against strict rules first. Also, one passing test run is
not enough proof, because an AI changes its search words each time.

## Limits

* The payment service is a stand-in inside the same database. With a real gateway a timeout may still have paid,
  so the next step would be asking the gateway by idempotency key before undoing anything.
* The thief is random, not clever. It shows these promises held against these attacks, not that no attack exists.
* Someone with full database access could rebuild the whole ledger. Preventing that means keeping the latest hash
  somewhere they cannot reach.
* A real quote can still be a weak reason. The approver sees the customer's words next to the ticks for that reason.
* There is no login. Each visitor gets a private copy of the data, deleted after about 6 hours without use.
* Keyword search misses questions worded very differently from the policy text.
* The 3D scene loads three.js from a CDN. If it cannot load, the page shows the same content without it.
* "Today" is fixed at 30 December 2026 so the date rules give repeatable results.
