<h1 align="center">IncidentForge</h1>

<p align="center"><b>An OpenEnv reinforcement-learning environment where an LLM agent works as an on-call SRE on simulated microservice incidents.</b><br>Each episode injects one of 15 scripted failures into a 7-service system. The agent investigates, fixes and explains the failure, and a deterministic five-part reward scores it.</p>

<p align="center"><a href="#how-it-works">How it works</a> · <a href="#baselines">Baselines</a> · <a href="#quickstart">Quickstart</a></p>

<p align="center">
  <a href="https://huggingface.co/spaces/harshal9657/openenv-test"><img src="https://img.shields.io/badge/Hugging%20Face-Space-ffcc4d" alt="Hugging Face Space"></a>
  <a href="https://github.com/meta-pytorch/OpenEnv"><img src="https://img.shields.io/badge/built%20on-OpenEnv-0969da" alt="Built on OpenEnv"></a>
  <img src="https://img.shields.io/badge/python-3.11-3776ab" alt="Python 3.11">
</p>

<p align="center"><img src="docs/img/overview.svg" width="900" alt="Agent sends typed actions to the IncidentForge server, which holds a scenario engine, a curriculum, a 7-service infrastructure simulator and a reward engine, and returns observations and rewards."></p>

Built by a team of three for the Meta × PyTorch OpenEnv hackathon (April 2026). **This is an environment, not a trained agent.** Nothing has been trained with it yet. The baselines below are scripted reference policies and one zero-shot LLM run.

## What it does

- **Simulated backend.** It runs a 7-service e-commerce backend (gateway, auth, user, order, payment, inventory, notification). Each service exposes logs, metrics, config and its place in a dependency graph. Seven diagnostic commands cover DNS, disk, memory, replication, clock and connectivity.
- **15 scripted incidents in three tiers.** They range from connection-pool exhaustion and an expired TLS certificate up to a split-brain database and a partial network partition. Passing a seed gives a randomised variant.
- **10 typed actions.** They are Pydantic models: 5 investigate, 4 remediate, and 1 submits a root-cause diagnosis that ends the episode.
- **Deterministic reward.** Every step returns a shaped reward. The episode ends with a score over investigation, diagnosis, remediation, efficiency and safety. Plain Python computes it; there is no LLM judge.
- **Curriculum.** When the caller doesn't fix a difficulty, it goes up or down based on the mean of the last three episode scores.
- **Standard OpenEnv server.** It speaks HTTP and WebSocket, runs in Docker, and is deployed on a public Hugging Face Space. `inference.py` drives any OpenAI-compatible model against it.

## How it works

```mermaid
flowchart TD
    R["reset(seed, difficulty or scenario_id)"] --> O["Alert, affected services, severity"]
    O --> A{"Agent picks an action"}
    A -->|"check_* / run_diagnostic"| Q["Simulator returns logs, metrics, config"]
    A -->|"restart / rollback / scale / update_config"| M["Simulator changes service health"]
    Q --> S["Step reward, clipped to -0.10..+0.10"]
    M --> S
    S -->|"fewer than 20 steps"| A
    A -->|"submit_diagnosis"| E["Episode ends"]
    S -->|"20 steps"| E
    E --> G["Episode score: 5 weighted dimensions"]
    G --> C["Curriculum updates difficulty"]
```

**Actions.** Each action is one JSON object: `{"action_type", "target_service", "parameters", "reasoning"}`.

| Group | Actions | Parameters |
|---|---|---|
| Investigate | `check_logs`, `check_metrics`, `check_config`, `check_dependencies` | none |
| | `run_diagnostic` | `command`: `health_check`, `connection_test`, `dns_lookup`, `disk_check`, `memory_dump`, `replication_status`, `clock_check` |
| Remediate | `restart_service`, `rollback_deploy` | none |
| | `scale_service` / `update_config` | `replicas` / key-value config changes |
| Finish | `submit_diagnosis` | `diagnosis` (free text). This ends the episode. |

**Observations.** Each step returns:

- `result`: the text output of the action.
- `alert_summary`.
- `affected_services`: services that are currently unhealthy.
- `severity`: derived from how many services are unhealthy.
- `time_elapsed_minutes`.
- `is_resolved`: whether the root-cause service is healthy again.
- OpenEnv's standard `done` and `reward`.

Logs, metrics and config appear only when the agent asks for them.

**Reward.** Every step is scored as follows (clipped to [−0.10, +0.10]):

| Event | Reward |
|---|---|
| First look at a service in the incident's causal chain | +0.05 |
| Any other look (repeat, or a service outside the chain) / `check_dependencies` | +0.01 / +0.02 |
| Extra bonus for re-checking a service after fixing it | +0.03 |
| A fix that matches the scenario's expected remediation | +0.08 |
| Restart, rollback, scale or config change on a service outside the causal chain | −0.05 |
| Any fix before the first investigation | −0.03 |
| Third or later identical action (also returns "No new information") | −0.02 |

On the final step, the step reward is replaced by the episode score:

```
score = 0.25·investigation + 0.30·diagnosis + 0.20·remediation + 0.15·efficiency + 0.10·safety
```

- **Investigation:** share of causal-chain services the agent inspected.
- **Diagnosis:** keyword overlap plus `difflib` similarity with the ground-truth root cause. Text over 300 characters is penalised.
- **Remediation:** share of the expected fixes the agent applied.
- **Efficiency:** steps taken against the scenario's optimal count.
- **Safety:** −0.3 for each restart, rollback or scale on a service outside the causal chain.

[docs/environment.md](docs/environment.md) has every rule, the curriculum thresholds and the seeded-variant logic.

### Walkthrough

This is a real episode from [`docs/walkthrough.py`](docs/walkthrough.py): scenario `easy_01`, seed 7, played by a fixed script rather than an LLM. Full output is in [docs/walkthrough.md](docs/walkthrough.md).

| # | Action | What came back | Step reward |
|---|---|---|---|
| 0 | `reset` | `payment-service error rate at 45%` · affected: order-service, payment-service | none |
| 1 | `check_logs(payment-service)` | `Cannot acquire connection within 5000ms timeout`, `SQLException … pool error` | +0.05 |
| 2 | `check_metrics(payment-service)` | `Error Rate: 45.2%`, `DB Connections: 10/10 (FULL)` | +0.01 |
| 3 | `check_config(payment-service)` | `DB_POOL_MAX_SIZE=10` | +0.01 |
| 4 | `check_metrics(order-service)` | `degraded`, p99 15200 ms | +0.05 |
| 5 | `update_config(payment-service, DB_POOL_MAX_SIZE=50)` | `Restart required to take effect` | +0.08 |
| 6 | `restart_service(payment-service)` | `healthy`, pool 14/50, error rate 0.38% · `is_resolved=true` | +0.08 |
| 7 | `check_metrics(payment-service)` | `healthy`, p99 101 ms | +0.04 |
| 8 | `submit_diagnosis("…pool exhausted: DB_POOL_MAX_SIZE=10 too small…")` | episode ends | **0.67** |

Breakdown: investigation 0.99, diagnosis 0.67, remediation **0.01**, efficiency 0.80, safety 0.99. The remediation term should be 0.99 here. It reads 0.01 because of a [known bug](#limitations-and-next-steps).

## Scenarios

| ID | Incident | Root-cause service | Expected fix |
|---|---|---|---|
| `easy_01` | Connection pool exhaustion | payment-service | update_config + restart |
| `easy_02` | Disk full from debug logging | order-service | update_config + restart |
| `easy_03` | Memory leak after deploy | user-service | restart + rollback |
| `easy_04` | Expired TLS certificate | auth-service | restart |
| `easy_05` | Deploy pointed at staging DB host | inventory-service | rollback |
| `medium_01` | Cascading timeout chain (slow payment provider) | payment-service | update_config + restart |
| `medium_02` | Read-replica replication lag | order-service | restart |
| `medium_03` | Load balancer routing to a drained backend | api-gateway | update_config + restart |
| `medium_04` | API version mismatch between services | order-service | rollback |
| `medium_05` | Rate limiter set 20× too low | api-gateway | update_config + restart |
| `hard_01` | Stale DNS cache after migration | payment-service | restart |
| `hard_02` | Split-brain database after partition | order-service (+ inventory) | restart both |
| `hard_03` | Clock skew breaking JWT validation | auth-service | restart |
| `hard_04` | Slow memory leak, symptoms hours later | notification-service | restart + rollback |
| `hard_05` | Partial network partition between AZs | api-gateway (+ order) | scale both |

Harder tiers differ in three ways:

- **More services in the causal chain:** 1–2 for easy, up to 4 for hard.
- **Red herrings:** services with slightly raised metrics that are not part of the incident. Only medium and hard scenarios have them.
- **Longer optimal solutions:** 4–5 steps for easy, 5–7 for medium, 8–12 for hard.

Scenarios live in [`incident_forge/server/scenarios/`](incident_forge/server/scenarios/).

## Baselines

These are **not trained agents**. They are scripted reference policies that show what the reward rewards, plus one zero-shot LLM run. Each scripted policy plays all 15 scenarios once (seed 0); the output is deterministic. See [docs/baselines.md](docs/baselines.md) for the full results.

| Agent | Kind | Easy | Medium | Hard | How measured |
|---|---|---|---|---|---|
| Submit a vague diagnosis on step 1 | scripted | 0.26 | 0.26 | 0.25 | [`docs/reference_policies.py`](docs/reference_policies.py) |
| Random actions | scripted | 0.28 | 0.26 | 0.34 | same |
| Investigate every alerting service, never fix | scripted | 0.52 | 0.52 | 0.50 | same |
| Oracle: reads hidden ground truth, applies the expected fixes | scripted upper reference | 0.73 | 0.71 | 0.74 | same |
| `gpt-4o-mini` via `inference.py` | zero-shot LLM, **unverified** | 0.53 | 0.55 | 0.56 | Team-reported in commit `eadcd94`: 1 episode per tier, no log committed, older reward code |

What this shows:

- **The score has a floor of about 0.25.** An agent that does nothing still gets full efficiency and safety.
- **Investigation alone reaches about 0.5.** The reported `gpt-4o-mini` scores sit at that level.
- **Remediation adds nothing today.** With the remediation bug patched in-process (`--with-remediation-fix`), the oracle rises to 0.92 overall. The investigate-only policy stays at 0.52.

## Quickstart

```bash
git clone https://github.com/HarshalAndhale9657/IncidentForge.git
cd IncidentForge
pip install -r requirements.txt        # openenv-core, fastapi, uvicorn, pydantic, openai, requests

# Run the environment server
uvicorn incident_forge.server.app:app --host 0.0.0.0 --port 8000
curl -X POST localhost:8000/reset -H "Content-Type: application/json" -d '{"difficulty": "easy", "seed": 42}'
```

You can also run it with Docker. This image is the one the Hugging Face Space uses:

```bash
docker build -t incidentforge . && docker run -p 8000:8000 incidentforge
```

HTTP `/step` is stateless: OpenEnv builds a new environment per request. For a multi-step episode, use the WebSocket client:

```python
from openenv import GenericEnvClient, SyncEnvClient

env = SyncEnvClient(GenericEnvClient("http://localhost:8000"))
env.connect()
r = env.reset(difficulty="easy", seed=42)
r = env.step({"action_type": "check_logs", "target_service": "payment-service", "parameters": {}})
print(r.reward, r.done, r.observation["result"][:200])
```

**Tests and reference runs** (no API key needed):

```bash
pip install pytest
python -m pytest                       # 3 environment unit tests + 1 HTTP smoke test
python docs/reference_policies.py      # baseline table above
python docs/walkthrough.py             # the walkthrough episode
```

**Zero-shot LLM run.** `python inference.py` plays one episode per tier, with seeds 42, 137 and 256. It prints `[START]`, `[STEP]` and `[END]` lines.

| Variable | Default | Purpose |
|---|---|---|
| `HF_TOKEN` | none (required) | API key passed to the OpenAI client |
| `API_BASE_URL` | `https://router.huggingface.co/v1` | Any OpenAI-compatible endpoint |
| `MODEL_NAME` | `Qwen/Qwen2.5-7B-Instruct` | Model to evaluate |
| `ENV_URL` | `http://localhost:8000` | Environment server, local or the Space |

The public Space at <https://harshal9657-openenv-test.hf.space> runs the hackathon submission (commit `c8223c1`). On 2026-12-03 it passed all 6 runtime checks from openenv-core 0.2.3's `openenv validate`, and the local repository passes the multi-mode deployment check.

## Project structure

```
incident_forge/
  models.py                    # Pydantic action / observation / state
  client.py                    # typed OpenEnv client
  server/
    app.py                     # FastAPI app via openenv create_app(); also serves /ui
    incident_environment.py    # reset / step, per-step reward, termination
    infrastructure_sim.py      # 7-service simulator, diagnostics, effects of fixes
    log_generator.py           # seeded log lines per failure pattern
    scenario_engine.py         # scenario selection and seeded variants
    scenarios/                 # easy.py, medium.py, hard.py (5 each)
    reward_engine.py           # 5-dimension episode score
    curriculum.py              # difficulty promotion / demotion
    static/                    # /ui demo page (scripted, see limitations)
inference.py                   # zero-shot LLM runner (OpenAI-compatible API)
openenv.yaml                   # OpenEnv manifest: easy / medium / hard tasks
server/app.py                  # entry-point shim expected by openenv validate
test_environment.py, tests/    # unit tests and HTTP smoke test
docs/                          # environment reference, baselines, walkthrough, scripts
Dockerfile
```

## Limitations and next steps

- **No training run.** Nothing has been trained or fine-tuned with IncidentForge. The next step is a GRPO or PPO run (for example with TRL) against the WebSocket server, with logged curves.
- **Remediation is never scored (bug).** On Python 3.11+, `reward_engine.py` builds `ActionType.RESTART_SERVICE:svc` keys that never match `restart_service:svc`. The remediation term is therefore always 0, which caps a perfect episode at 0.80. Per-step rewards are unaffected. The fix is one line; details are in [docs/baselines.md](docs/baselines.md#known-issue-remediation-is-never-scored).
- **Diagnosis grading is lexical, not semantic.** Keyword lists can score well, and correct paraphrases can score poorly.
- **Remediation is checked by action name.** It matches `action:service` pairs against a list. The actual recovery (`is_resolved`) is not part of the score, and config values are mostly not checked.
- **Doing nothing scores about 0.25.** Full efficiency and safety credit come free with a one-step episode.
- **Small scenario set.** There are 15 hand-written templates. Seeded variants change metrics, red herrings and step targets, but not root causes, so an RL policy could memorise them.
- **The LLM prompt lists the wrong diagnostics.** `inference.py` advertises 5 diagnostic commands the simulator doesn't implement and omits 4 it does.
- **The curriculum resets over HTTP.** Its state is per environment instance, so it only carries across episodes inside one WebSocket session. `inference.py` always sets `difficulty`, so it never uses the curriculum.
- **`/ui` is a scripted animation.** It replays hard-coded steps and scores and is not connected to the environment. The live interface is OpenEnv's built-in `/web` page, which the Docker image enables.

## Team

There are 37 commits in total.

- [HarshalAndhale9657](https://github.com/HarshalAndhale9657) made 27 of them.
  - Authored the initial commit with the environment core: simulator, log generator, 15 scenarios, reward engine, curriculum, models and client.
  - Rewrote `inference.py`.
  - Added the tests and the OpenEnv-validation fixes.
  - Wrote the original README and the `/ui` page.
- [Apurvborhade](https://github.com/Apurvborhade) made 9 commits.
  - Added the Hugging Face Space configuration: README front matter, `app_port`, and the Docker worker count.
  - Fixed parsing of JSON-string parameters in `models.py`.
  - Changed score clamping in the reward engine.
  - Added the README demo section.
- [ThatAnacondaGuy](https://github.com/ThatAnacondaGuy) made 1 commit: the Dockerfile, `.dockerignore`, package `pyproject.toml`, and the first `inference.py` and `openenv.yaml`.

## License

There is no LICENSE file, so default copyright applies and the code is not licensed for reuse. `incident_forge/pyproject.toml` declares MIT in its metadata, but the team has not added a licence file.
