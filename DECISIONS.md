# Decisions

## 1. Service boundary

Ingest answers "does the rule's condition hold?", including `min_duration_s`. Alerts
answers "what is the state of the alert?".

**Trade-off:** Ingest has to track signals. It stores only signals that have already
persisted for `min_duration_s`. Before that, it recalculates the run from the stored
observations, in event-time order.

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

**Why not Redis as the broker:** it keeps data in memory and needs persistence configured to
survive a restart, while RabbitMQ provides durable queues and acknowledgements by design.

**Trade-off:** a single worker process limits throughput.

## 3. One PostgreSQL instance, separate table ownership

One database is enough at this scale. Single-writer tables keep the services decoupled
and make a later split possible.

**Trade-off:** the database is a shared point of failure, and contributing observations
are stored twice.

## 4. What counts as the same signal

Same rule, and frequency within a configurable tolerance (default ±100 kHz), regardless
of sensor. Measured frequency drifts slightly, so exact comparison would split one
transmission into several alerts.

**Trade-off:** two distant transmitters on the same frequency are treated as one signal.
Using `location` would fix this.

## 5. What counts as persisting

Elapsed time alone is not enough. With `min_duration_s: 10`, two strong observations at
second 0 and second 10 with nothing in between do **not** open an alert, because they
could be two separate bursts.

A signal persists while the gap between consecutive matches is at most `max_gap_s`. A
longer gap before the alert opens restarts the duration count. The default is
5 seconds: the sample alert in the task has 47 occurrences in 92 seconds, or about one
every 2 seconds.

**Trade-off:** a sensor that reports less often than `max_gap_s` cannot open an alert
on its own.

## 6. Local VM with a self-hosted runner

The VM runs Ubuntu 24.04 and is created with Multipass. Everything installed on it is defined
in `infra/cloud-init.yaml`, so reviewers can recreate it on Windows, macOS or Linux without a
cloud account.

We started with Vagrant and VirtualBox, but the VM repeatedly hung during boot on the
development machine, where the Windows hypervisor is always active. On Windows Pro, Multipass
uses that hypervisor directly.

GitHub-hosted runners cannot reach a local VM, so a self-hosted GitHub Actions runner inside
the VM performs the deployment. It connects outbound to GitHub, so no inbound port is needed.
Tests and image builds run on GitHub-hosted runners.

The repository is public, so the runner is restricted:

- It has no access to Docker. The only command it can run as root is `rf-deploy`, which accepts
  only commits that are already on `main`.
- Workflows from external contributors need manual approval.
- Deployment needs no secrets in GitHub. The passwords are generated on the VM and stay there.

**Trade-off:** deployments work only while the host machine and the VM are running.

## 7. Batch validation

Valid items are stored and invalid ones are returned with their index and the reason
(HTTP 207), so one faulty reading does not block the rest. If every item is invalid, the
response is 422.

**Trade-off:** clients must check the response body, not only the status code.

## 8. When RabbitMQ is unavailable

Match messages are published before the database commit. If publishing fails, the request
is rolled back and returns 503, so the sensor can resend it without losing a match. Resending
is safe because duplicates are ignored in both services.

**Trade-off:** requests that contain a match are rejected while RabbitMQ is down.

## 9. Resolving alerts

- **Automatic:** an alert resolves when `resolve_after_s` seconds have passed since both the
  last matching observation was measured and the last match was processed. The second
  condition keeps it active while delayed observations are still arriving.
- **After a resolution:** only an observation measured after it can open a new alert.
  Otherwise a delayed message could reopen an alert that a user has just resolved. If the
  signal is still transmitting after a manual resolve, a new alert opens.

**Trade-off:** the check compares sensor timestamps with the server clock, so clocks must be
synchronised.

## 10. Late and out-of-order observations

All rule calculations use the observation timestamp, not the arrival time.

- **Before an alert opens:** the run is recalculated in timestamp order, so a late observation
  can fill a gap. Observations from seconds 0, 4 and 12 do not open an alert, but when the one
  from second 8 arrives, the run is complete and the alert opens.
- **While an alert is active:** a late observation updates `occurrences`, sensors and peak
  power. `last_seen` never moves backwards.
- **After an alert is resolved:** a late observation is stored but does not reopen it.

**Trade-off:** there is no limit on lateness, so old data sent in bulk can open an alert for
something that has already ended. It resolves after `resolve_after_s` without new matches.

## 11. Framework and database

- **FastAPI:** the API is mostly JSON validation, which FastAPI does from type definitions. It is
  small and generates API documentation. Django would add features that are not needed here.
- **PostgreSQL:** alerts need transactions, row locks and a partial unique index, so that two
  processes cannot open or change the same alert inconsistently. Queries by time, sensor and
  frequency suit a relational database.

**Trade-off:** at a much higher observation rate, a time-series extension such as TimescaleDB
would suit the observations table better.

## Not production-ready

- Everything runs on one VM, which is a single point of failure.
- The API has no authentication or TLS.
- Tables are created at startup. There are no schema migrations.
- Old observations and alerts are never deleted.
- Timestamps in the future are accepted. A sensor with a wrong clock could keep an alert open
  until that time.
- A message that fails for a reason other than a database outage is logged and dropped.
  There is no dead-letter queue.
- A rule from `rules.yaml` that was deleted through the API returns on the next restart.

## With more time

- The optional `multi_sensor` rule
- Limits on late and future timestamps
- Prometheus and Grafana dashboards
- Authentication, TLS and database migrations
- Zero-downtime deployment
