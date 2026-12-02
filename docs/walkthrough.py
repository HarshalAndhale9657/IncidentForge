"""Print one complete IncidentForge episode with real environment output.

A fixed, hand-written action sequence (not an LLM) plays the
"Connection Pool Exhaustion" scenario (easy_01) with seed 7.
Used to produce docs/walkthrough.md.

Usage (from the repository root):
    python docs/walkthrough.py
"""

from __future__ import annotations

import contextlib
import io
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from incident_forge.models import IncidentAction  # noqa: E402
from incident_forge.server.incident_environment import IncidentEnvironment  # noqa: E402

PLAN = [
    ("check_logs", "payment-service", {}),
    ("check_metrics", "payment-service", {}),
    ("check_config", "payment-service", {}),
    ("check_metrics", "order-service", {}),
    ("update_config", "payment-service", {"DB_POOL_MAX_SIZE": "50"}),
    ("restart_service", "payment-service", {}),
    ("check_metrics", "payment-service", {}),
    ("submit_diagnosis", "", {"diagnosis": (
        "payment-service database connection pool exhausted: DB_POOL_MAX_SIZE=10 "
        "is too small for the request load, so requests time out and order-service "
        "sees cascading timeouts."
    )}),
]


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    env = IncidentEnvironment()
    with contextlib.redirect_stderr(io.StringIO()):
        obs = env.reset(seed=7, scenario_id="easy_01")
    print("RESET")
    print(f"  alert_summary:     {obs.alert_summary}")
    print(f"  affected_services: {obs.affected_services}")
    print(f"  severity:          {obs.severity}")
    for i, (a_type, svc, params) in enumerate(PLAN, 1):
        action = IncidentAction(action_type=a_type, target_service=svc, parameters=params)
        with contextlib.redirect_stderr(io.StringIO()):
            obs = env.step(action)
        print(f"\nSTEP {i}: {a_type}({svc}{', ' + str(params) if params and a_type != 'submit_diagnosis' else ''})")
        for line in obs.result.splitlines():
            print(f"  | {line}")
        print(f"  reward={obs.reward}  done={obs.done}  is_resolved={obs.is_resolved}  "
              f"severity={obs.severity}  affected={obs.affected_services}")
        if obs.done:
            break
    print("\nREWARD BREAKDOWN:", env.state.reward_breakdown)


if __name__ == "__main__":
    main()
