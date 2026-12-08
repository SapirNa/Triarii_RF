# Architecture

RF sensors report observations over HTTP. The **Ingest** service validates and stores
them and evaluates rules. The **Alerts** service owns the alert lifecycle. They
communicate asynchronously through RabbitMQ.

## Components

```mermaid
flowchart TD
    C[Sensors / Users] -->|HTTP| P

    subgraph VM["Ubuntu 24.04 VM - Docker Compose"]
        P[Reverse proxy]

        subgraph ING["Ingest service"]
            IA["Ingest API<br/>validation + rule engine"]
        end

        MQ[["RabbitMQ<br/>queue: alerts.matches"]]

        subgraph ALR["Alerts service (one image, three processes)"]
            AA["Alerts API<br/>query, ack, resolve"]
            W["Celery worker<br/>open, update, auto-resolve"]
            B["Celery beat<br/>scheduler"]
        end

        subgraph DB["PostgreSQL"]
            IT[("Ingest tables<br/>observations - PK observation_id<br/>sensors - PK sensor_id<br/>rules - PK rule_id<br/>signals - PK signal_id")]
            AT[("Alerts tables<br/>alerts - PK alert_id<br/>alert_observations - PK rule_id + observation_id")]
        end

        P --> IA
        P --> AA
        IA -->|match messages| MQ
        MQ --> W
        B -->|periodic auto-resolve task| MQ
        IA <--> IT
        AA <--> AT
        W <--> AT
    end
```

The Alerts API and the Celery worker belong to the same service but do not call each
other. They share the alerts tables: the worker writes alerts as matches arrive, and the
API reads them and applies acknowledge and resolve directly, so the user gets an immediate
answer.

| Component | Responsibility |
|---|---|
| Reverse proxy | Public entry point for the API; routes by path |
| Ingest API | Observations, sensors and rules endpoints; signal tracking; decides whether a rule's condition holds, including `min_duration_s` |
| RabbitMQ | Durable buffer between the services |
| Alerts worker | Opens, updates and auto-resolves alerts |
| Celery beat | Triggers the periodic auto-resolve check |
| Alerts API | Alert queries, acknowledge, manual resolve |
| PostgreSQL | Persistent storage for both services |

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

## Data model

Both services use one PostgreSQL instance, but each table is written by one service only.

| Service | Table | Primary key | Contents |
|---|---|---|---|
| Ingest | `observations` | `observation_id` | Every valid observation |
| Ingest | `sensors` | `sensor_id` | Known sensors and last-seen time |
| Ingest | `rules` | `rule_id` | Rule configuration |
| Ingest | `signals` | `signal_id` | Signals that have persisted for `min_duration_s` |
| Alerts | `alerts` | `alert_id` | Alerts and their state |
| Alerts | `alert_observations` | `rule_id` + `observation_id` | Copy of each contributing observation |

```mermaid
erDiagram
    sensors ||--o{ observations : reports
    rules ||--o{ signals : tracks
    alerts ||--|{ alert_observations : contains

    sensors {
        text sensor_id PK
        timestamptz last_seen
    }
    observations {
        uuid observation_id PK
        text sensor_id FK
        timestamptz timestamp
        float frequency_mhz
        float bandwidth_khz
        float power_dbm
        float lat
        float lon
    }
    rules {
        text rule_id PK
        text name
        text type
        float min_mhz
        float max_mhz
        float threshold_dbm
        int min_duration_s
        int max_gap_s
        float tolerance_khz
        int resolve_after_s
        text severity
        boolean enabled
    }
    signals {
        uuid signal_id PK
        text rule_id FK
        float frequency_mhz
        timestamptz first_match
        timestamptz last_match
    }
    alerts {
        text alert_id PK
        text rule_id
        uuid signal_id
        text state
        text severity
        float frequency_mhz
        text[] sensor_ids
        timestamptz first_seen
        timestamptz last_seen
        int occurrences
        float peak_power_dbm
        int resolve_after_s
        timestamptz updated_at
        timestamptz acknowledged_at
        timestamptz resolved_at
    }
    alert_observations {
        text rule_id PK
        uuid observation_id PK
        text alert_id FK
        text sensor_id
        timestamptz timestamp
        float frequency_mhz
        float bandwidth_khz
        float power_dbm
        float lat
        float lon
    }
```

- `observation_id` is derived from the observation's content, so resending the same
  observation stores it once.
- There are no foreign keys between the two services' tables. Alerts gets everything it
  needs from the message, including `severity` and `resolve_after_s`, and alert history
  survives when a rule is deleted.
- A partial unique index on `alerts (rule_id, signal_id)` where `state <> 'RESOLVED'`
  allows only one active alert per signal.
- The primary key of `alert_observations` means an observation counts once per rule, even
  if its message is delivered twice. With `alert_id` in the key instead, a message
  redelivered after the alert was resolved would open a false new alert.

## Deployment

```mermaid
flowchart LR
    M[Merge to main] --> T[Test] --> B[Build images]
    B -->|tagged with commit SHA| G[(GHCR)]
    B --> R

    subgraph VM["Ubuntu 24.04 VM"]
        R[GitHub Actions runner] -->|sudo| D[rf-deploy]
        D --> S[Docker Compose stack]
    end

    G -->|pull| D
```

- Tests and builds run on GitHub-hosted runners. Deploy, verify and rollback run inside the VM.
- `rf-deploy` starts the requested version and checks its health. If that fails, it returns to
  the previous version and the pipeline fails.
- The firewall allows only SSH and HTTP. Container logs are limited to 30 MB each and system
  logs to 200 MB.
- Docker starts on boot and restarts the containers. Database and queue data are kept in
  volumes.
