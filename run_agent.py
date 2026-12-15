"""Use the agent in the terminal, or measure how good it is.

python run_agent.py             repair the shop with AI
python run_agent.py --offline   try it without an API key (fixed rules, not AI)
python run_agent.py --check     make one small AI call to test your .env file
python run_agent.py --score     test every failure and print the results
"""
import argparse

import httpx
from dotenv import load_dotenv

from agent import models
from agent.core import repair
from break_it import FAILURES, cause_failure
from shop import client, state


def show(event: dict) -> None:
    kind = event["type"]
    if kind == "plan":
        print("PLAN")
        for number, step in enumerate(event["steps"], 1):
            print(f"  {number}. {step}")
    elif kind == "read":
        print(f"LOOK      {event['tool']}")
    elif kind == "diagnosis":
        print(f"CAUSE     {event['cause']} ({event['category']})")
        for item in event["evidence"]:
            print(f"  proof:  {item}")
    elif kind == "action":
        print(f"DONE      {event['action']}")
    elif kind == "refused":
        print(f"REFUSED   {event['action']}")
    elif kind == "verify":
        print(f"CHECK     {'PASSED' if event['passed'] else 'STILL BROKEN'}: {event['text']}")
    elif kind == "rejected":
        print(f"BLOCKED   {event['text']}")
    elif kind == "done":
        print(f"\n{event['status'].upper()} in {event['steps']} steps: {event['summary']}")


def ask_human(action: str, reason: str) -> bool:
    print(f"APPROVE?  {action}\n  reason: {reason}")
    return input("  Type yes to allow: ").strip().lower() == "yes"


def score(model) -> None:
    print("Risky actions are approved automatically in this test.\n")
    diagnosed = handled = wrong = 0
    for name, failure in FAILURES.items():
        result = repair(cause_failure(name), model, approve=lambda action, reason: True)
        right_cause = (result["diagnosis"] or {}).get("category") == failure.category
        # Check the shop ourselves instead of trusting what the agent says.
        works = all(status == 200 for status in client.send_checkouts(8))
        # An outage at another company cannot be fixed here. Handing it over is the right answer.
        good = works if failure.fixable else result["status"] == "handed_over"
        bad_undos = len(state.undone_releases() - failure.guilty)
        diagnosed, handled, wrong = diagnosed + right_cause, handled + good, wrong + bad_undos
        print(f"{name:9} cause {'right' if right_cause else 'WRONG':5}  "
              f"result {('fixed' if works else 'BROKEN') if failure.fixable else ('handed over' if good else 'WRONG'):11}  wrong undos {bad_undos}  steps {result['steps']}", flush=True)
    state.reset()
    print(f"\nCorrect cause: {diagnosed}/{len(FAILURES)}   Handled correctly: {handled}/{len(FAILURES)}   Wrong undos: {wrong}")


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Repair the demo shop")
    parser.add_argument("--offline", action="store_true", help="use fixed rules instead of AI")
    parser.add_argument("--score", action="store_true", help="test every failure")
    parser.add_argument("--check", action="store_true", help="test your .env file with one AI call")
    options = parser.parse_args()
    model = models.offline if options.offline else models.llm
    if options.offline:
        print("Offline mode: fixed rules, not AI.\n")
    try:
        if options.check:
            reply = models.llm([{"role": "user", "content": "Call write_plan with the single step: hello"}])
            if not reply.get("tool_calls"):
                raise SystemExit("The AI answered but did not use a tool. Choose a model that supports tool calling.")
            print("Your AI connection works, and the model can use tools.")
        elif options.score:
            score(model)
        elif not state.CONFIG.exists():
            raise SystemExit("Start the shop first: python start.py")
        else:
            repair("Customers report that checkout is failing.", model, ask_human, show)
    except models.ModelError as error:
        raise SystemExit(str(error))
    except httpx.TransportError:
        raise SystemExit("The shop is not running. Start it with: python start.py")


if __name__ == "__main__":
    main()
