# OpsLedger

A multi-turn support agent that answers from policy documents, proposes refunds, and never refunds the same
order twice.

Work in progress.

## Design choices

* The model picks which tool to call. Dates, account tiers and refund maths run in backend code.
* Nothing that changes data runs without a person approving it.
* One idempotency key per order, so a retry or a double click cannot pay twice.
* Customer notes are untrusted data and never change policy.
* If the documents do not answer a question, the agent says so and escalates.

## Stack

Python, FastAPI, SQLite, Gemini, and plain HTML, CSS and JavaScript.
