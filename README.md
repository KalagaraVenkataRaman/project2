# Fixit Agent

**Live demo:** https://fixit-agent-production.up.railway.app

An AI agent that repairs a broken app. It plans, reads logs and recent changes, names the cause
with evidence, applies a fix, and checks that the app really works again. A human must approve
risky actions.

## Run it

You need Python 3.10 or newer. Open a terminal in this folder:

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python start.py
```

On Mac or Linux, the second line is `source .venv/bin/activate`.

Your browser opens http://127.0.0.1:8080. Click **Break the shop**, then **Repair it**.

The **Offline rules** mode uses fixed if/else rules, **not AI**. It only shows how the project works.

## Use real AI

1. Copy `env.example` to a new file named `.env`.
2. Paste your API key. The file is already set up for Google Gemini. Any other provider with an
   OpenAI-compatible API and tool calling also works.
3. Test it: `python run_agent.py --check`
4. Restart `python start.py` and choose **AI**.

## Measure it

Click **Score all failures** on the live screen. Or keep `start.py` running and, in a second terminal, activate again, then:

```
python run_agent.py --score
```

This causes all twelve failures and reports the correct causes, the results, and how many releases
were undone wrongly. The shop is tested separately, without trusting what the agent says.

| Model | Correct cause | Handled correctly | Wrong undos |
|---|---|---|---|
| (add your own result) | | | |

## The twelve failures

| Name | What happens | Correct repair |
|---|---|---|
| payment | Payment address changed | Undo release 42 |
| limit | Connection limit set to 0 | Undo release 42 |
| table | Table renamed | Undo release 42 |
| column | Column renamed | Undo release 42 |
| leak | New code never releases connections | Undo release 42 **and** restart |
| leftover | Bad code already off, connections still stuck | Restart only |
| products | Products table renamed | Undo release 42 |
| price | Price column renamed | Undo release 42 |
| tax | Tax set to text instead of a number | Undo release 42 |
| currency | Currency code not accepted | Undo release 42 |
| trigger | Database trigger blocks new orders | Undo release 42 |
| outage | The payment company is down | Change nothing, hand over to a human |

## Safety rules

The model chooses what to try. Ordinary code in `agent/core.py` enforces these rules:

- It must plan first, and give a diagnosis before changing anything.
- Evidence must appear in a real tool result. This proves the quote is real, not that the
  conclusion is right.
- Undoing a release needs human approval. No answer within 5 minutes (1 minute online)
  counts as no.
- It cannot close an incident until a check passes after its latest action.
- It stops after 20 steps.

## Put it online

Any host that runs Python and sets `PORT` works. The start command is `python start.py`.
Online, AI mode stays off until you set `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` and a
`DEMO_PASSWORD`. Visitors without the password can use the offline rules only.

## Files

| File | Job |
|---|---|
| `start.py` | Starts everything |
| `agent/core.py` | The agent loop and safety rules |
| `agent/tools.py` | What the agent can do |
| `agent/score.py` | Measures the agent |
| `agent/models.py` | Connects to the AI, plus the offline rules |
| `shop/` | The demo shop |
| `break_it.py` | Causes failures |
| `run_agent.py` | Terminal version and scoring |
| `dashboard/` | The live screen |

## Tests

```
pytest
```

## Limits

The shop, payments, restarts and failures are simulated. All visitors to an online copy share
one shop and one screen, and anyone can press Approve.
