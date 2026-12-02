# Baselines

No agent has been trained on IncidentForge yet. All numbers on this page come from **scripted reference policies**. They check whether the reward tells bad, partial and ideal behaviour apart. You can reproduce them from this repository without an API key.

There is no LLM baseline for the current code yet. The section at the end explains why the hackathon-era `gpt-4o-mini` numbers were dropped.

## Scripted reference policies

```bash
python docs/reference_policies.py > docs/reference_policies.log
```

Each policy plays all 15 scenarios once, with `reset(seed=0, scenario_id=...)`. That gives 5 episodes per tier, and the output is deterministic. The committed output is [`reference_policies.log`](reference_policies.log), measured on Python 3.12.0 with openenv-core 0.2.3.

| Policy | What it does | Easy | Medium | Hard | All | Avg steps | Resolved |
|---|---|---|---|---|---|---|---|
| `submit_immediately` | Submits a vague diagnosis on step 1 | 0.26 | 0.26 | 0.25 | 0.26 | 1.0 | 0/15 |
| `random` | Picks a random action and service each step | 0.30 | 0.32 | 0.40 | 0.34 | 12.0 | 3/15 |
| `investigate_only` | Reads logs and metrics of every alerting service, never fixes anything, names the first alerting service as the cause | 0.52 | 0.52 | 0.50 | 0.52 | 5.3 | 0/15 |
| `oracle` | Reads the hidden ground truth, applies the listed fixes and submits the true root cause. This is an upper reference, not a fair agent. | 0.93 | 0.91 | 0.94 | 0.92 | 4.7 | 15/15 |

Mean per-dimension scores (investigation / diagnosis / remediation / efficiency / safety):

| Policy | Breakdown |
|---|---|
| `submit_immediately` | 0.01 / 0.02 / 0.01 / 0.99 / 0.99 |
| `random` | 0.64 / 0.02 / 0.24 / 0.63 / 0.29 |
| `investigate_only` | 0.99 / 0.06 / 0.01 / 0.98 / 0.99 |
| `oracle` | 0.99 / 0.75 / 0.99 / 0.99 / 0.99 |

What the numbers show:

- **There is a floor of about 0.25.** An agent that does nothing still gets full efficiency (0.15) and full safety (0.10).
- **Investigation alone reaches about 0.5.** Reading the right services gets `investigate_only` to 0.52, even though it never fixes anything.
- **Fixing the incident adds about 0.2, and diagnosis wording sets the rest.** The oracle applies every expected fix and submits the ground-truth text, yet only averages 0.75 on diagnosis. Diagnosis is graded on keyword overlap and string similarity, so it is lexical rather than semantic.

## History: the remediation bug (fixed in `0aefd9e`)

Until commit `0aefd9e`, `RewardEngine._score_remediation` built its keys as `f"{atype}:{target}"`, where `atype` is the `ActionType` enum stored by `action.model_dump()`. From Python 3.11 on, that f-string gives `ActionType.RESTART_SERVICE:svc`, which never matched the scenario's `restart_service:svc`. The 0.20 remediation term was always 0, and a perfect episode was capped at 0.80.

The bug showed up in three places:

- **Locally on Python 3.12.** The reference table above, run before the fix:

  | Policy | Before fix (E / M / H) | After fix (E / M / H) |
  |---|---|---|
  | `submit_immediately` | 0.26 / 0.26 / 0.25 | 0.26 / 0.26 / 0.25 |
  | `random` | 0.28 / 0.26 / 0.34 | 0.30 / 0.32 / 0.40 |
  | `investigate_only` | 0.52 / 0.52 / 0.50 | 0.52 / 0.52 / 0.50 |
  | `oracle` | 0.73 / 0.71 / 0.74 | 0.93 / 0.91 / 0.94 |

- **On the live Hugging Face Space (Python 3.11).** A scripted `easy_04` episode scored 0.77 instead of 0.97. The Space still runs the hackathon commit `c8223c1`, so it will keep this bug until it is redeployed.
- **In the walkthrough.** The score was 0.67 before the fix and is 0.87 now.

The fix now uses `getattr(atype, "value", atype)`. [`tests/test_reward_engine.py`](../tests/test_reward_engine.py) covers it: three of its four tests fail on the old code.

## Dropped: `gpt-4o-mini` zero-shot numbers

The hackathon README reported `gpt-4o-mini` scores of 0.53 / 0.55 / 0.56 (easy / medium / hard), from commit `eadcd94` on 2026-04-08. They are no longer shown as a baseline, for four reasons:

- **Old reward code.** They were measured with the remediation bug above, so fixing an incident could not earn anything. Later reward and simulator changes (`60e76a3`, `5312d31`, `e47fe66`, `c8223c1`) changed scoring further.
- **Wrong diagnostic commands in the prompt.** The `inference.py` prompt at the time listed five commands the simulator does not implement and omitted four it does. That was fixed in `f837f81`.
- **Tiny sample.** It was one episode per tier, and no log was committed.
- **No signal beyond investigation.** The scores sit where the scripted `investigate_only` policy does (0.52). The old conclusion that the model "fails at remediation" was mostly the bug.

To produce a real LLM baseline, run `python inference.py` with several seeds per tier against the fixed code and commit the `[START]` / `[STEP]` / `[END]` output.
