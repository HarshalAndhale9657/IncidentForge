"""Regression tests for remediation scoring.

Before the fix, RewardEngine._score_remediation built keys with
f"{action_type}:{service}". actions_taken holds IncidentAction.model_dump()
output, where action_type is an ActionType member, and on Python 3.11+ that
f-string gives "ActionType.RESTART_SERVICE:<service>". The key never matched
the scenario's "restart_service:<service>", so remediation always scored 0.
"""

import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from incident_forge.models import ActionType, IncidentAction  # noqa: E402
from incident_forge.server.incident_environment import IncidentEnvironment  # noqa: E402
from incident_forge.server.reward_engine import RewardEngine  # noqa: E402
from incident_forge.server.scenarios import ALL_SCENARIOS  # noqa: E402

EASY_01 = next(s for s in ALL_SCENARIOS if s.id == "easy_01")  # update_config + restart payment-service


def _play(actions):
    """Play easy_01 with a fixed seed and return (final observation, breakdown)."""
    env = IncidentEnvironment()
    with contextlib.redirect_stderr(io.StringIO()):
        env.reset(seed=7, scenario_id="easy_01")
        for a_type, svc, params in actions:
            obs = env.step(IncidentAction(action_type=a_type, target_service=svc, parameters=params))
    return obs, env.state.reward_breakdown


DIAGNOSIS = ("submit_diagnosis", "", {"diagnosis": "payment-service connection pool exhausted"})


class TestRemediationScoring(unittest.TestCase):
    def test_enum_members_from_model_dump_are_matched(self):
        actions = [
            IncidentAction(action_type="update_config", target_service="payment-service",
                           parameters={"DB_POOL_MAX_SIZE": "50"}).model_dump(),
            IncidentAction(action_type="restart_service", target_service="payment-service").model_dump(),
        ]
        self.assertIsInstance(actions[0]["action_type"], ActionType)
        self.assertEqual(RewardEngine()._score_remediation(actions, EASY_01), 1.0)

    def test_plain_string_action_types_still_work(self):
        actions = [
            {"action_type": "update_config", "target_service": "payment-service"},
            {"action_type": "restart_service", "target_service": "payment-service"},
        ]
        self.assertEqual(RewardEngine()._score_remediation(actions, EASY_01), 1.0)

    def test_partial_and_wrong_fixes(self):
        engine = RewardEngine()
        half = [IncidentAction(action_type="restart_service", target_service="payment-service").model_dump()]
        wrong = [IncidentAction(action_type="restart_service", target_service="user-service").model_dump()]
        self.assertEqual(engine._score_remediation(half, EASY_01), 0.5)
        self.assertEqual(engine._score_remediation(wrong, EASY_01), 0.0)

    def test_correct_fix_earns_remediation_term_in_a_full_episode(self):
        fixed_obs, fixed = _play([
            ("check_logs", "payment-service", {}),
            ("update_config", "payment-service", {"DB_POOL_MAX_SIZE": "50"}),
            ("restart_service", "payment-service", {}),
            DIAGNOSIS,
        ])
        unfixed_obs, unfixed = _play([
            ("check_logs", "payment-service", {}),
            DIAGNOSIS,
        ])
        self.assertTrue(fixed_obs.done)
        self.assertTrue(fixed_obs.is_resolved)
        self.assertEqual(fixed["remediation"], 0.99)    # 1.0 clamped to 0.99
        self.assertEqual(unfixed["remediation"], 0.01)  # 0.0 clamped to 0.01
        # The fixed run takes two more steps, so it loses some efficiency,
        # but it should still score at least 0.15 higher (0.20 remediation weight).
        self.assertGreaterEqual(fixed_obs.reward - unfixed_obs.reward, 0.15)


if __name__ == "__main__":
    unittest.main()
