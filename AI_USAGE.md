# AI usage

## Tool

I used Claude Code (Claude Opus 5.5) in VS Code throughout the task.

## How I used it

- **Design:** I led the design in a conversation and asked the AI to challenge and correct it.
- **Code:** the AI wrote most of the code, tests, infrastructure, pipeline and documentation.
  I reviewed the code and checked that it is clearly organised into folders and files.
- **Testing:** the AI ran the tests, the full stack, VM reboots and failed deployments. I
  checked that the tests pass, and ran the simulator and a rollback against the VM.
- **Pipeline protection:** I configured GitHub so that changes reach `main` only through a pull
  request with passing tests, and workflows from external contributors need approval.
- **Control:** I approved the commits and merged the pull requests.

## Decisions

| Topic | What happened |
|---|---|
| Broker | I chose RabbitMQ with Celery. The AI pointed out that Celery acknowledges messages too early by default. |
| Redis cache | I suggested it. The AI argued that it was not needed, and I agreed. |
| What a signal is | I first treated every observation as separate. The AI explained why they must be grouped, and I accepted its ±100 kHz definition. |
| Two strong readings with a gap | I decided that they must not open an alert. This led to `max_gap_s`. |
| Diagram | I asked for the tables and primary keys to be included. |
| Order of work | I separated the DevOps work from the services, each in its own branch. |

## Where the AI was wrong

| Mistake | How it was found | Fix |
|---|---|---|
| First design showed the services only writing to the database | I pointed out that Alerts must also read from it | Made the connection two-way |
| Diagram showed the Alerts API with no link to Celery | I noticed it when reviewing the diagram | Grouped them as one service |
| Infrastructure tests took too long and held up the rest of the work | I noticed the delay | I asked for them to run in parallel with writing the services |
| Recommended Vagrant with VirtualBox | The VM hung during repeated boots | Moved to Multipass on Hyper-V |
| Said the same Vagrant setup would work on Hyper-V | The Ubuntu box has no Hyper-V version | Moved to Multipass |
| Deploy script approved a broken proxy, because old Nginx workers still answered after a reload | Deployment test in the VM | The proxy is recreated before the health check |
| Filtering alerts by sensor returned an error | Automated test | Used the PostgreSQL array type |
| Celery beat had no health check, which would have failed the deployment | Full-stack test | Added one |
| Committed files when I had asked only for a branch | I noticed it | I required approval before every commit |
