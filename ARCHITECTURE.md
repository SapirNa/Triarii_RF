# Architecture

RF sensors report observations over HTTP. The **Ingest** service validates and stores
them and evaluates rules. The **Alerts** service owns the alert lifecycle. They
communicate asynchronously through RabbitMQ.

## Components

```mermaid
flowchart TD
    C[Sensors / Users] -->|HTTP| P[Reverse proxy]

    subgraph VM["Ubuntu 24.04 VM - Docker Compose"]
        P --> IA[Ingest API<br/>validation + rule engine]
        P --> AA[Alerts API]
        IA -->|match messages| MQ[(RabbitMQ<br/>queue: alerts.matches)]
        MQ --> W[Alerts worker<br/>Celery]
        B[Celery beat] -->|periodic auto-resolve task| MQ
        IA <--> DB[(PostgreSQL)]
        AA <--> DB
        W <--> DB
    end
```

| Component | Responsibility |
|---|---|
| Reverse proxy | Public entry point for the API; routes by path |
| Ingest API | Observations, sensors and rules endpoints; signal tracking; decides whether a rule's condition holds, including `min_duration_s` |
| RabbitMQ | Durable buffer between the services |
| Alerts worker | Opens, updates and auto-resolves alerts |
| Celery beat | Triggers the periodic auto-resolve check |
| Alerts API | Alert queries, acknowledge, manual resolve |
| PostgreSQL | Persistent storage for both services |

The Alerts API, worker and beat are separate processes running from the same image.

## Data flow

1. A sensor posts an observation. Ingest validates and stores it.
2. Ingest checks it against the enabled rules. If it matches, it is assigned to a signal.
3. Once the signal has persisted for `min_duration_s`, Ingest publishes its matches to
   `alerts.matches`. Each message carries the `signal_id` and the observation data.
4. The worker updates the active alert for that rule and signal, or opens a new one.
5. If no match arrives for `resolve_after_s`, the alert is resolved automatically.

If Alerts is down, Ingest keeps accepting observations and messages wait in the queue.

## Observation and signal

An **observation** is a single measurement. A **signal** is the transmission behind it,
usually reported by many observations and possibly by several sensors.

| Time | Sensor | Frequency (MHz) | Signal |
|---|---|---|---|
| 10:15:30 | sensor-03 | 2437.00 | A |
| 10:15:32 | sensor-03 | 2437.02 | A |
| 10:15:32 | sensor-05 | 2436.98 | A |
| 10:15:34 | sensor-03 | 2460.00 | B |

## Data ownership

Both services use one PostgreSQL instance, but each table is written by one service only.

| Service | Tables |
|---|---|
| Ingest | `observations`, `sensors`, `rules` |
| Alerts | `alerts`, `alert_observations` |

`alert_observations` holds a copy of each contributing observation, taken from the
message, so Alerts never reads Ingest's tables.
