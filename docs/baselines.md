# Baselines

No agent has been trained on IncidentForge yet. This page has two kinds of numbers, and neither comes from training:

1. **Scripted reference policies.** You can reproduce these from this repository without an API key. They check whether the reward tells bad, partial and ideal behaviour apart.
2. **One zero-shot LLM run** that the team reported during the hackathon. It has no committed log.

## Scripted reference policies

```bash
python docs/reference_policies.py                         # as the code behaves today
python docs/reference_policies.py --with-remediation-fix  # with the known bug patched in-process
```

Each policy plays all 15 scenarios once, with `reset(seed=0, scenario_id=...)`. That gives 5 episodes per tier, and the output is deterministic. Measured on Python 3.12 with openenv-core 0.2.3.

| Policy | What it does | Easy | Medium | Hard | All | Avg steps | Resolved |
|---|---|---|---|---|---|---|---|
| `submit_immediately` | Submits a vague diagnosis on step 1 | 0.26 | 0.26 | 0.25 | 0.26 | 1.0 | 0/15 |
| `random` | Picks a random action and service each step | 0.28 | 0.26 | 0.34 | 0.29 | 12.0 | 3/15 |
| `investigate_only` | Reads logs and metrics of every alerting service, never fixes anything, names the first alerting service as the cause | 0.52 | 0.52 | 0.50 | 0.52 | 5.3 | 0/15 |
| `oracle` | Reads the hidden ground truth, applies the listed fixes and submits the true root cause. This is an upper reference, not a fair agent. | 0.73 | 0.71 | 0.74 | 0.72 | 4.7 | 15/15 |

Mean per-dimension scores (investigation / diagnosis / remediation / efficiency / safety):

| Policy | Breakdown |
|---|---|
| `submit_immediately` | 0.01 / 0.02 / 0.01 / 0.99 / 0.99 |
| `random` | 0.64 / 0.02 / 0.01 / 0.63 / 0.29 |
| `investigate_only` | 0.99 / 0.06 / 0.01 / 0.98 / 0.99 |
| `oracle` | 0.99 / 0.75 / 0.01 / 0.99 / 0.99 |

With `--with-remediation-fix`, only two rows change. `oracle` rises to **0.93 / 0.91 / 0.94 (0.92 overall)**, with remediation at 0.99. `random` rises to 0.30 / 0.32 / 0.40 (0.34 overall). The other two policies never fix anything, so their scores stay the same.

What the numbers show:

- **The reward has a floor of about 0.25.** An agent that does nothing still gets full efficiency (0.15) and full safety (0.10).
- **Investigation alone is worth about 0.5.** Reading the right services is enough to reach `investigate_only`'s 0.52.
- **Remediation cannot raise the score today.** Even the oracle stays at 0.72. See the known issue below.

## Zero-shot LLM: gpt-4o-mini (reported, unverified)

| Model | Easy | Medium | Hard | Steps (E / M / H) | Source |
|---|---|---|---|---|---|
| `gpt-4o-mini`, zero-shot via `inference.py` | 0.53 | 0.55 | 0.56 | 19 / 17 / 10 | README table added in commit `eadcd94` (2026-04-08) |

Read these numbers with care:

- **Tiny sample.** It was one episode per tier, with fixed seeds 42, 137 and 256. Those seeds give variants of Connection Pool Exhaustion, Cascading Timeout Chain and Slow Memory Leak.
- **No log.** The raw `inference.py` output was never committed.
- **Old reward code.** The reward and simulator code changed after this run (`60e76a3`, `5312d31`, `e47fe66`, `c8223c1`), so the numbers don't match the current code.
- **Wrong reading of the result.** The old README concluded that the model "fails at remediation". That conclusion doesn't hold. The scores are about what `investigate_only` gets, and the remediation term could not be earned at all (see below).

To get a real LLM baseline, run `inference.py` for several seeds per tier and commit the logs. Do this after fixing the two issues below.

## Known issue: remediation is never scored

`RewardEngine._score_remediation` ([`reward_engine.py:129`](../incident_forge/server/reward_engine.py)) builds keys with an f-string:

```python
taken.add(f"{atype}:{target}")
```

`atype` is the `ActionType` enum member that `action.model_dump()` stores ([`incident_environment.py:120`](../incident_forge/server/incident_environment.py)). From Python 3.11 on, an f-string on a `(str, Enum)` member gives `ActionType.RESTART_SERVICE`, not `restart_service`. So the key never matches the scenario's `restart_service:payment-service`. The remediation term is always 0, which shows as 0.01 after clamping. That caps a perfect episode at 0.80 instead of 0.99.

How this was confirmed:

- **Local, Python 3.12.** See the walkthrough, and the `oracle` row above.
- **Live Hugging Face Space, Python 3.11 Docker image.** A scripted `easy_04` episode got 0.77: check the logs of both affected services, restart `auth-service`, submit the exact root cause. With remediation counted, that episode would score 0.97.

Per-step rewards are not affected, because they use `action.action_type.value`. A one-line fix is to use `getattr(atype, "value", atype)`, or to store `action.model_dump(mode="json")`. It was not applied in this documentation pass.

## Known issue: the LLM prompt lists the wrong diagnostic commands

The system prompt in `inference.py` and the field description in `models.py` advertise eight `run_diagnostic` commands. Five of them don't exist in the simulator: `traceroute`, `ping`, `mem_check`, `net_stat` and `cpu_profile`. The commands the simulator implements are `health_check`, `connection_test`, `dns_lookup`, `disk_check`, `memory_dump`, `replication_status` and `clock_check` ([`infrastructure_sim.py:295`](../incident_forge/server/infrastructure_sim.py)). The prompt never mentions the checks that reveal clock skew, replication lag and heap leaks, so an LLM driven by `inference.py` is unlikely to find them.
