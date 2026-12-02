"""The diagnostic commands advertised to agents must exist in the simulator."""

import os
import re
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from incident_forge.models import IncidentAction  # noqa: E402
from incident_forge.server.infrastructure_sim import InfrastructureSimulator  # noqa: E402

SIMULATOR_COMMANDS = {
    "health_check", "connection_test", "dns_lookup", "disk_check",
    "memory_dump", "replication_status", "clock_check",
}


def _model_commands():
    desc = IncidentAction.model_fields["parameters"].description
    return set(re.search(r"'command': '([^']+)'", desc).group(1).split("|"))


def _inference_prompt_commands():
    with open(os.path.join(ROOT, "inference.py"), encoding="utf-8") as f:
        line = next(l for l in f if l.startswith("- run_diagnostic:"))
    # Quoted words, skipping optional parameter names such as (optional "target").
    return set(re.findall(r'(?<!optional )"([a-z_]+)"', line.split("Valid commands:", 1)[1]))


class TestDiagnosticCommands(unittest.TestCase):
    def test_every_simulator_command_runs(self):
        sim = InfrastructureSimulator(seed=0)
        for cmd in SIMULATOR_COMMANDS:
            out = sim.run_diagnostic("payment-service", {"command": cmd})
            self.assertNotIn("Unknown diagnostic command", out, cmd)

    def test_model_description_matches_simulator(self):
        self.assertEqual(_model_commands(), SIMULATOR_COMMANDS)

    def test_inference_prompt_matches_simulator(self):
        self.assertEqual(_inference_prompt_commands(), SIMULATOR_COMMANDS)


if __name__ == "__main__":
    unittest.main()
