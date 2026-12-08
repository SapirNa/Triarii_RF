# Decisions

## 1. Service boundary

Ingest answers "does the rule's condition hold?", including `min_duration_s`. Alerts
answers "what is the state of the alert?".

**Trade-off:** Ingest has to keep state for each signal.

## 2. RabbitMQ with Celery

RabbitMQ keeps messages on disk, so Alerts can restart or be redeployed without losing
work. Celery adds retries and periodic tasks, which auto-resolve needs.

- **One queue, `alerts.matches`:** queues follow consumers, and only Alerts consumes.
- **`acks_late` and `task_reject_on_worker_lost`:** by default Celery acknowledges a
  message before processing it, so a crash would lose it.
- **Idempotent processing:** a message can be delivered more than once and must not
  increase `occurrences` twice.
- **Worker concurrency of 1:** avoids races when opening alerts. A unique index on active
  alerts, `(rule_id, signal_id)`, is the second line of defence.

**Trade-off:** a single worker process limits throughput.

## 3. One PostgreSQL instance, separate table ownership

One database is enough at this scale. Single-writer tables keep the services decoupled
and make a later split possible.

**Trade-off:** the database is a shared point of failure, and contributing observations
are stored twice.

## 4. No Redis cache

Active alerts change constantly, so cached responses would be stale or continually
invalidated. Indexed PostgreSQL queries should be sufficient. We would revisit this if
measurements showed otherwise.

## 5. What counts as the same signal

Same rule, and frequency within a configurable tolerance (default ±100 kHz), regardless
of sensor. Measured frequency drifts slightly, so exact comparison would split one
transmission into several alerts.

**Trade-off:** two distant transmitters on the same frequency are treated as one signal.
Using `location` would fix this.

## 6. What counts as persisting

Elapsed time alone is not enough. With `min_duration_s: 10`, two strong observations at
second 0 and second 10 with nothing in between do **not** open an alert, because they
could be two separate bursts.

A signal persists while the gap between consecutive matches is at most `max_gap_s`. A
longer gap before the alert opens restarts the duration count. The proposed default is
5 seconds: the sample alert in the task has 47 occurrences in 92 seconds, or about one
every 2 seconds.

**Trade-off:** a sensor that reports less often than `max_gap_s` cannot open an alert
on its own.

## Open questions

- Late and out-of-order observations
- Whether a signal that is still active reopens an alert after a manual resolve
- Batch validation: reject the whole batch or only the invalid items
- Local or cloud VM, and how the pipeline reaches it

## Not production-ready

- Everything runs on one VM, which is a single point of failure.
