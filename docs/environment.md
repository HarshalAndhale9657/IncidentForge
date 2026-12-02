# Environment reference

This page describes how the code in `incident_forge/` behaves. Each section names the file it describes.

## Episode lifecycle (`server/incident_environment.py`)

1. **`reset(seed=None, episode_id=None, difficulty=..., scenario_id=...)`**
   - If you pass `scenario_id`, that exact scenario is loaded.
   - If you pass `seed` without a `scenario_id`, a seeded variant of a random template at `difficulty` is generated.
   - Otherwise a random scenario is drawn at `difficulty`. When `difficulty` is not given, the curriculum chooses it.
   - A fresh simulator is created, the incident is injected, and the alert is returned. `max_steps` is 20.
2. **`step(action)`** runs one action in this order:
   - Increments the step count and records the action.
   - Computes the per-step reward.
   - Routes the action to the simulator.
   - Sets `is_resolved` once the scenario's root-cause service is `healthy`.
3. **The episode ends** when a non-empty diagnosis is submitted or the step count reaches 20. On that step, the per-step reward is replaced by the 5-dimension episode score. The curriculum then records the score.

Transport matters for multi-step episodes:

- **HTTP:** OpenEnv's `/reset` and `/step` build a new environment for every request. A multi-step episode over HTTP therefore loses its state.
- **WebSocket or in-process:** use the WebSocket endpoint `/ws`, as `inference.py` does via `openenv.GenericEnvClient`, or create `IncidentEnvironment` directly.

## Actions (`models.py`)

```json
{"action_type": "update_config", "target_service": "payment-service",
 "parameters": {"DB_POOL_MAX_SIZE": "50"}, "reasoning": "optional, not scored"}
```

`parameters` may also be sent as a JSON string. A validator parses it.

| Action | Parameters | Effect in the simulator |
|---|---|---|
| `check_logs` | none | 15 log lines: healthy lines mixed with lines for the service's failure pattern, or 12 healthy lines |
| `check_metrics` | none | Health, CPU, memory, disk, p50/p99 latency, error rate, request rate, replicas, uptime, DB pool |
| `check_config` | none | The service's environment variables (`DB_HOST`, `DB_POOL_MAX_SIZE`, upstream URLs, …) |
| `check_dependencies` | none | Upstream and downstream services with their current health |
| `run_diagnostic` | `command` (+ `target` / `domain`) | `health_check` (default), `connection_test`, `dns_lookup`, `disk_check`, `memory_dump`, `replication_status`, `clock_check` |
| `restart_service` | none | Heals the service if a restart fixes its failure pattern (see below) |
| `scale_service` | `replicas` (default: current + 1) | Scaling up heals a network partition |
| `rollback_deploy` | none | Heals a bad deploy (API version mismatch, wrong environment variable) |
| `update_config` | key/value pairs | Writes the config and marks it "updated" so the next restart can heal config-type faults |
| `submit_diagnosis` | `diagnosis` (string) | Records the diagnosis and ends the episode. An empty string returns an error and the episode continues. |

From the third identical `action_type:target_service` pair onward, the action is not executed. It returns `No new information…`.

## Observations (`models.py`)

| Field | Meaning |
|---|---|
| `result` | Text output of the action |
| `alert_summary` | Scenario alert on reset. After that, the alert lines generated when the incident was injected. These lines don't change after fixes. |
| `affected_services` | Services whose health is currently not `healthy`. Recomputed every step. |
| `severity` | From the number of unhealthy services: 0 → low, 1 → medium, 2–3 → high, 4+ → critical |
| `time_elapsed_minutes` | 3 × step count |
| `is_resolved` | The root-cause service has become healthy at some point during the episode |
| `done`, `reward` | Standard OpenEnv fields |

Logs, metrics, config and diagnostics are only returned when the agent asks for them. `affected_services` does show which services are unhealthy from the first observation. Red-herring services get slightly raised metrics but stay `healthy`, so they never appear in that list.

## Per-step reward (`incident_environment.py`, `_compute_step_reward`)

In this table, "causal chain" means the scenario's ground-truth `affected_services`.

| Condition | Reward |
|---|---|
| Investigation (`check_logs` / `check_metrics` / `check_config` / `run_diagnostic`) of a causal-chain service not yet investigated | +0.05 |
| Any other investigation | +0.01 |
| `check_dependencies` | +0.02 |
| Investigating a service that was remediated earlier in the episode | +0.03 |
| Remediation whose `action:service` is in the scenario's `correct_remediation` | +0.08 |
| Remediation of a service outside the causal chain (and not in the fix list) | −0.05 |
| Any remediation before the first investigation | −0.03 |
| Third or later identical action on the same service | −0.02 |

The sum is clipped to [−0.10, +0.10].

## Episode score (`server/reward_engine.py`)

```
score = 0.25·investigation + 0.30·diagnosis + 0.20·remediation + 0.15·efficiency + 0.10·safety
```

The score is clamped to [0.01, 0.99] and rounded to 2 decimals. The per-dimension breakdown is clamped the same way.

| Dimension | Definition |
|---|---|
| Investigation | Fraction of causal-chain services the agent inspected with logs, metrics, config or a diagnostic. `check_dependencies` doesn't count. |
| Diagnosis | 0.6 × fraction of root-cause keywords present, plus 0.3 × `difflib` similarity to the ground-truth text, plus 0.05 per contributing factor mentioned (max 0.10). Minus a length penalty of 0.5 × (len − 300) / 300 for text over 300 characters. Clipped to [0, 1]. 0 if nothing was submitted. |
| Remediation | Fraction of the scenario's `correct_remediation` pairs the agent performed. Before commit `0aefd9e` this was always 0 on Python 3.11+ (see [baselines.md](baselines.md#history-the-remediation-bug-fixed-in-0aefd9e)). |
| Efficiency | 1 if steps ≤ the scenario's optimal step count. Otherwise 1 − (steps − optimal) / (20 − optimal). |
| Safety | 1 − 0.3 × (number of restart / rollback / scale actions on services outside the causal chain), floored at 0. |

All of this is plain Python with no randomness and no LLM judge. The same trajectory always gets the same score.

## Curriculum (`server/curriculum.py`)

- **Levels:** `easy`, `medium` and `hard`. After each episode, the score is appended to a history.
- **Level up:** once there are at least 3 scores, the level goes up if the mean of the last 3 is above 0.7. The history is then cleared.
- **Level down:** the level goes down if that mean is below 0.2. The history is cleared here too.
- **When it applies:** only when `reset()` gets neither `difficulty` nor `scenario_id`.
- **Where its state lives:** in the environment instance. Over HTTP every `/reset` starts at `easy`. Over `/ws` the state carries across episodes in one session. `inference.py` always passes `difficulty` explicitly, so it never uses the curriculum.

## Seeded variants (`server/scenario_engine.py`)

`reset(seed=s, difficulty=d)` produces a variant named `gen_<d>_<s>` from one of that tier's 5 templates:

- **Metrics:** error rates vary by ±20%, p99 latency by −15% to +30%, and memory by −3 to +5 points.
- **Red herrings:** a 50% chance of one extra red-herring service.
- **Optimal step count:** shifted by −1 to +2.

Root causes, keywords and expected fixes stay the same as the template.

## Simulated infrastructure (`server/infrastructure_sim.py`)

| Service | Port | Database | Calls |
|---|---|---|---|
| `api-gateway` | 8080 | none | auth, user, order, notification |
| `auth-service` | 8081 | auth-db | none |
| `user-service` | 8082 | users-db | none |
| `order-service` | 8083 | orders-db | payment, inventory, notification |
| `payment-service` | 8084 | payments-db | none |
| `inventory-service` | 8085 | inventory-db | none |
| `notification-service` | 8086 | none | none |

Healthy baseline metrics are drawn from the seed. Each scenario overrides metrics, config and health for the services in its causal chain and attaches a failure pattern that drives the log lines.

What fixes each failure pattern:

| Failure pattern | Fix in the simulator |
|---|---|
| Memory leak, expired TLS cert, stale DNS cache, clock skew, replication lag | `restart_service` |
| Connection pool, disk full, rate limiter, load-balancer config | `update_config` then `restart_service`. Any config change works; only the pool size value is read. |
| Cascading timeout (downstream service) | `restart_service` once its upstream is healthy, or after `update_config` on the same service |
| API version mismatch, wrong environment variable | `rollback_deploy` |
| Network partition | `scale_service` with more replicas |

Restarting a degraded service that has no failure pattern of its own also heals it.
