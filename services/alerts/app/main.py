from fastapi import FastAPI

app = FastAPI(title="RF Alert Manager - Alerts")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "alerts"}
