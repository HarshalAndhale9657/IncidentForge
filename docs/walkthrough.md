# Walkthrough: one full episode

This is real output from the environment, not a mock-up. A fixed, hand-written action sequence (not an LLM) plays scenario `easy_01`, Connection Pool Exhaustion, with seed 7. To reproduce it:

```bash
python docs/walkthrough.py
```

The log timestamps come from the wall clock, so they change on every run. Everything else (metrics, rewards, breakdown) is the same for the same seed. Long outputs are trimmed below with `…`.

## Reset

```text
alert_summary:     🚨 ALERT: payment-service error rate at 45%. checkout-service reporting upstream timeouts. Multiple 503 errors detected. Severity: HIGH.
affected_services: ['order-service', 'payment-service']
severity:          high
```

The alert text mentions a `checkout-service`, but the simulator has no service with that name. The order path runs through `order-service`.

## Steps

**1. `check_logs(payment-service)`**, step reward `+0.05` (first look at a service in the causal chain)

```text
… [ERROR] payment-service | req_id=9483f8b8 | Cannot acquire connection within 5000ms timeout
… [ERROR] payment-service | req_id=67ee05cd | POST /api/v1/validate-card | 503 | DB connection unavailable
… [INFO]  payment-service | req_id=c64ce422 | POST /api/v1/charge | 204 | 12ms
… [ERROR] payment-service | req_id=b49636a2 | java.sql.SQLException: Cannot get a connection, pool error Timeout waiting for idle object
… [WARN]  payment-service | Health check degraded. Error rate: 32.062888482205814%
…  (15 lines in total, healthy and error lines mixed)
```

**2. `check_metrics(payment-service)`**, `+0.01` (this service has already been investigated)

```text
Health:            unhealthy
Latency p99:       12400.0ms
Error Rate:        45.2%
DB Connections:    10/10 (FULL)
…
```

**3. `check_config(payment-service)`**, `+0.01`

```text
DB_HOST=payments-db-primary.internal
DB_POOL_MAX_SIZE=10
DB_POOL_TIMEOUT_MS=5000
…
```

**4. `check_metrics(order-service)`**, `+0.05` (the second service in the causal chain)

```text
Health:            degraded
Latency p99:       15200.0ms
Error Rate:        38.0%
```

**5. `update_config(payment-service, {"DB_POOL_MAX_SIZE": "50"})`**, `+0.08` (matches the scenario's fix list)

```text
Config updated for payment-service:
  DB_POOL_MAX_SIZE: 10 → 50
  ℹ️ Pool size increased. Restart required to take effect.
```

**6. `restart_service(payment-service)`**, `+0.08`. The root-cause service is healthy again, so `is_resolved` becomes `true` and severity drops from `high` to `medium`.

```text
Service payment-service restarted successfully.
  Previous health: unhealthy
  Current health: healthy ✅
  Connection pool: 14/50
  Error rate: 0.38%
  Latency p99: 101.2ms
```

**7. `check_metrics(payment-service)`**, `+0.04` (+0.01 for the look, +0.03 for checking a service after fixing it)

```text
Health:            healthy
Error Rate:        0.38%
DB Connections:    14/50 (OK)
```

**8. `submit_diagnosis`**. This ends the episode. The step reward is replaced by the episode score, **0.67**.

```text
payment-service database connection pool exhausted: DB_POOL_MAX_SIZE=10 is too small for the
request load, so requests time out and order-service sees cascading timeouts.
```

## Episode score

| Dimension | Score | Why |
|---|---|---|
| Investigation (×0.25) | 0.99 | Both services in the causal chain were inspected. The score is capped at 0.99. |
| Diagnosis (×0.30) | 0.67 | Keyword overlap plus string similarity against the ground-truth root cause |
| Remediation (×0.20) | 0.01 | **This should be 0.99.** Both listed fixes were applied, but a known bug makes this term 0 on Python 3.11+ (see [baselines.md](baselines.md#known-issue-remediation-is-never-scored)). |
| Efficiency (×0.15) | 0.80 | 8 steps against an optimal 5, out of a 20-step budget: 1 − 3/15 |
| Safety (×0.10) | 0.99 | No restart, rollback or scale on a service outside the causal chain |
| **Total** | **0.67** | Weighted sum, clamped to [0.01, 0.99]. With the bug fixed it would be about 0.87. |

`order-service` is still listed as affected after the fix. Its cascading-timeout state clears only when that service is restarted too. The episode counts as resolved anyway, because `is_resolved` tracks only the root-cause service.
