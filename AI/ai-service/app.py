from fastapi import FastAPI

app = FastAPI(
    title="AI Service - Multi-Provider Agent Decision Support",
    version="0.1.0",
    description="Read-only analytics microservice. See /docs for the full contract.",
)


@app.get("/health")
def health():
    return {"status": "ok"}
