"""Scripted reference policies for IncidentForge.

These are NOT trained agents and NOT LLMs. They are fixed, hand-written
policies used to check that the reward separates bad, partial and ideal
behaviour. Runs the environment in-process: no server, no API key.

Usage (from the repository root):
    python docs/reference_policies.py
    python docs/reference_policies.py --with-remediation-fix

Every policy plays all 15 scenarios with fixed seeds, so the output is
reproducible. Results are recorded in docs/baselines.md.

--with-remediation-fix patches RewardEngine._score_remediation in this
process only (the repository code is not changed) to show what scores
would be once the enum-formatting bug described in docs/baselines.md
is fixed.
"""

from __future__ import annotations

import contextlib
import io
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from incident_forge.models import ActionType, IncidentAction  # noqa: E402
from incident_forge.server.incident_environment import IncidentEnvironment  # noqa: E402
from incident_forge.server.scenarios import ALL_SCENARIOS  # noqa: E402

SERVICES = [
    "api-gateway", "auth-service", "user-service", "order-service",
    "payment-service", "inventory-service", "notification-service",
]
VAGUE = "The system is broken, something crashed."


def act(action_type: str, service: str = "", **params) -> IncidentAction:
    return IncidentAction(action_type=action_type, target_service=service, parameters=params)


def submit_immediately(env, obs, rng):
    """Submit a vague diagnosis on step 1. Measures the reward floor."""
    yield act("submit_diagnosis", diagnosis=VAGUE)


def random_policy(env, obs, rng):
    """Uniformly random action type and service; random diagnosis text."""
    types = [t.value for t in ActionType]
    while True:
        t = rng.choice(types)
        if t == "submit_diagnosis":
            yield act(t, diagnosis=VAGUE)
            return
        yield act(t, rng.choice(SERVICES))


def investigate_only(env, obs, rng):
    """Read logs and metrics of every alerting service, never remediate,
    then name the first alerting service in a generic diagnosis."""
    affected = list(obs.affected_services)
    for svc in affected:
        yield act("check_logs", svc)
        yield act("check_metrics", svc)
    yield act("submit_diagnosis", diagnosis=f"Errors originate in {affected[0]}.")


def oracle(env, obs, rng):
    """Upper reference. Reads hidden ground truth from the environment:
    investigates the causal chain, applies the scenario's listed
    remediations, then submits the ground-truth root cause."""
    sc = env._current_scenario
    for svc in sc.affected_services:
        yield act("check_logs", svc)
    for item in sc.correct_remediation:
        a_type, svc = item.split(":", 1)
        if a_type == "update_config":
            yield act(a_type, svc, FIX_APPLIED="true")
        elif a_type == "scale_service":
            yield act(a_type, svc, replicas=6)
        else:
            yield act(a_type, svc)
    yield act("submit_diagnosis", diagnosis=sc.root_cause[:300])


POLICIES = {
    "submit_immediately": submit_immediately,
    "random": random_policy,
    "investigate_only": investigate_only,
    "oracle": oracle,
}


def run_episode(policy, scenario_id: str, seed: int):
    env = IncidentEnvironment()
    rng = random.Random(seed)
    with contextlib.redirect_stderr(io.StringIO()):  # silence [ENV_*] logs
        obs = env.reset(seed=seed, scenario_id=scenario_id)
        for action in policy(env, obs, rng):
            obs = env.step(action)
            if obs.done:
                break
    return obs.reward, env.state.step_count, obs.is_resolved, env.state.reward_breakdown


def patch_remediation_scoring() -> None:
    """Score remediation on enum values ("restart_service"), not on
    f"{ActionType.RESTART_SERVICE}", which Python 3.11+ formats as
    "ActionType.RESTART_SERVICE". In-process only."""
    from incident_forge.server.reward_engine import RewardEngine

    original = RewardEngine._score_remediation

    def fixed(self, actions_taken, scenario):
        normalised = [
            {**a, "action_type": getattr(a.get("action_type"), "value", a.get("action_type"))}
            for a in actions_taken
        ]
        return original(self, normalised, scenario)

    RewardEngine._score_remediation = fixed


def main() -> None:
    if "--with-remediation-fix" in sys.argv:
        patch_remediation_scoring()
        print("(remediation scoring patched in-process)")
    seed = 0
    by_diff = {"easy": [], "medium": [], "hard": []}
    for s in ALL_SCENARIOS:
        by_diff[s.difficulty].append(s.id)

    dims = ["investigation", "diagnosis", "remediation", "efficiency", "safety"]
    print(f"{'policy':<20}{'easy':>7}{'medium':>8}{'hard':>7}{'all':>7}"
          f"{'steps':>7}{'resolved':>10}   mean breakdown ({'/'.join(d[:4] for d in dims)})")
    for name, policy in POLICIES.items():
        per_diff, all_r, steps, resolved = {}, [], [], 0
        br = {d: [] for d in dims}
        for diff, ids in by_diff.items():
            rs = []
            for sid in ids:
                r, n, ok, b = run_episode(policy, sid, seed)
                rs.append(r)
                steps.append(n)
                resolved += int(ok)
                for d in dims:
                    br[d].append(b.get(d, 0.0))
            per_diff[diff] = statistics.mean(rs)
            all_r += rs
        bstr = " / ".join(f"{statistics.mean(br[d]):.2f}" for d in dims)
        print(f"{name:<20}{per_diff['easy']:>7.2f}{per_diff['medium']:>8.2f}"
              f"{per_diff['hard']:>7.2f}{statistics.mean(all_r):>7.2f}"
              f"{statistics.mean(steps):>7.1f}{resolved:>7}/15   {bstr}")


if __name__ == "__main__":
    main()
