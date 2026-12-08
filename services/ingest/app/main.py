from fastapi import FastAPI

app = FastAPI(title="RF Alert Manager - Ingest")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "ingest"}
