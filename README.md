# RF Alert Manager

Backend for an RF spectrum monitoring network. Sensors report observations over HTTP,
configurable rules are evaluated, and alerts are opened, updated and resolved.

- [ARCHITECTURE.md](ARCHITECTURE.md): components, data flow, data model, deployment
- [DECISIONS.md](DECISIONS.md): decisions, trade-offs and known gaps
- [AI_USAGE.md](AI_USAGE.md): how AI tools were used
- [docs/screenshots](docs/screenshots): the VM, containers, simulator, pipeline and rollback

**Stack:** Python, FastAPI, Celery, RabbitMQ, PostgreSQL, Nginx, Docker Compose, Multipass,
GitHub Actions.

## Provision the VM and deploy

Requires an x86-64 computer with about 3 GB of free memory, and
[Multipass](https://canonical.com/multipass/install).

1. Clone the repository and create the VM. This takes about 3 minutes:

   ```
   git clone https://github.com/SapirNa/Triarii_RF.git
   cd Triarii_RF
   multipass launch 24.04 --name rf-alert-manager --cpus 2 --memory 2G --disk 20G --timeout 900 --cloud-init infra/cloud-init.yaml
   ```

2. Print the latest commit on `main`, and deploy it:

   ```
   git rev-parse origin/main
   multipass exec rf-alert-manager -- sudo rf-deploy <commit-sha>
   ```

3. Find the VM's IP address with `multipass list` and open `http://<vm-ip>/health`. On Windows
   you can also use `http://rf-alert-manager.mshome.net/health`.

The services start automatically when the VM boots. Passwords are generated on the VM and
never leave it. To delete the VM, run `multipass delete --purge rf-alert-manager`.

## Automatic deployment

A merge to `main` runs tests, builds images tagged with the commit SHA, deploys them to the
VM and verifies the result. The deploy runs on a GitHub Actions runner inside the VM.

To register the runner once, as the repository owner, copy the token from **Settings >
Actions > Runners > New self-hosted runner**:

```
multipass exec rf-alert-manager -- sudo install-runner <token>
```

In a fork, first change the repository and image names in `infra/cloud-init.yaml`,
`compose.yaml` and `.github/workflows/ci.yml`.

## Rollback

A deployment that fails its health check returns to the previous version automatically.

To roll back manually, use **Actions > Rollback > Run workflow**, or run:

```
multipass exec rf-alert-manager -- sudo rf-deploy previous
```

It takes about 15 seconds. Running it again returns to the newer version. A full commit SHA
from `main` can be used instead of `previous`.

## Run locally

Requires Docker with Compose. Copy `.env.example` to `.env`, set the two passwords, and run:

```
docker compose up -d --build --wait
```

The API is on http://localhost and the RabbitMQ management UI on http://localhost:15672
(user `rf`).

## Run the simulator

Requires Python 3.9 or later, with no extra packages:

```
python simulator/simulator.py --url http://<vm-ip> --rate 10
```

It sends background noise, a short burst and a strong emitter that disappears. It passes if
exactly one alert opens and then resolves automatically, which takes about 90 seconds.

## Run the tests

Requires Python 3.11 or later and Docker. **The tests delete all tables in the database they
use.**

```
docker run -d --rm --name rf-test-db -p 5432:5432 -e POSTGRES_USER=rf -e POSTGRES_PASSWORD=rf -e POSTGRES_DB=rf postgres:17-alpine
cd services/ingest
pip install -r requirements-dev.txt
python -m pytest
```

Repeat the last three commands in `services/alerts`, then run `docker stop rf-test-db`.

## API

| Endpoint | Methods |
|---|---|
| `/api/v1/observations` | `POST` (one or an array), `GET` (`sensor_id`, `min_mhz`, `max_mhz`, `from`, `to`) |
| `/api/v1/sensors` | `GET` |
| `/api/v1/rules`, `/api/v1/rules/{rule_id}` | `GET`, `POST`, `PUT`, `DELETE` |
| `/api/v1/alerts` | `GET` (`state`, `severity`, `sensor_id`, `min_mhz`, `max_mhz`) |
| `/api/v1/alerts/{alert_id}` | `GET` |
| `/api/v1/alerts/{alert_id}/ack`, `/api/v1/alerts/{alert_id}/resolve` | `POST` |
| `/health`, `/metrics` | `GET`, for Ingest |
| `/alerts/health`, `/alerts/metrics` | `GET`, for Alerts |

Initial rules are loaded from [services/ingest/rules.yaml](services/ingest/rules.yaml).
