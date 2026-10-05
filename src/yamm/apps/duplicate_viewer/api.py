"""FastAPI application for the duplicate viewer."""

from fastapi import FastAPI


def create_app() -> FastAPI:
    """Create the duplicate viewer API."""
    app = FastAPI(title="YAMM Duplicate Viewer")

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


def run() -> None:
    """Start the development server."""
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=8002)
