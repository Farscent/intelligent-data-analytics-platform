"""HTTP API for the three phase workflows."""

import os
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, File, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from plotly.offline import get_plotlyjs
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from .data import MAX_BYTES, DataError, correlation, ingest, records, restore
from .demo_data import DEFINITIONS, sample_data
from .operations import Definition, PlanBody
from .planner import draft
from .store import Conflict, MissingRecord, Store

Version = Annotated[int, Field(gt=0)]


class Proposal(PlanBody):
    version: Version


class Prompt(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: Version
    prompt: str = Field(min_length=1, max_length=800)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: Annotated[bool, Field(strict=True)]


class RestoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current: Version
    target: Version


def create_app(database_url=None):
    store = Store(database_url or os.getenv("DATABASE_URL", "postgresql://idap:idap@127.0.0.1:5432/idap"))

    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(store.initialize)
        yield

    app = FastAPI(title="Intelligent Data Analytics Platform", version="1.0.0", lifespan=lifespan)
    origins = os.getenv("IDAP_WEB_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "PUT"],
                       allow_headers=["Content-Type"])

    @app.exception_handler(DataError)
    @app.exception_handler(MissingRecord)
    @app.exception_handler(Conflict)
    async def problem(_: Request, exc):
        status = 404 if isinstance(exc, MissingRecord) else 409 if isinstance(exc, Conflict) else 422
        return JSONResponse({"detail": str(exc)}, status_code=status)

    @app.exception_handler(RequestValidationError)
    async def validation_problem(_: Request, exc):
        return JSONResponse({"detail": [{"loc": error["loc"], "msg": error["msg"]}
                                        for error in exc.errors()]}, status_code=422)

    @app.get("/health")
    def health():
        with store.connect() as conn:
            conn.execute("SELECT 1")
        return {"status": "ready"}

    @app.get("/plotly.js", include_in_schema=False)
    def plotly_js():
        return Response(plotly_bundle(), media_type="application/javascript",
                        headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/datasets")
    def datasets():
        return store.datasets()

    @app.post("/datasets", status_code=201)
    async def upload(file: Annotated[UploadFile, File()]):
        name = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        try:
            if not name or len(name) > 180 or any(ord(char) < 32 for char in name):
                raise DataError("Use a filename of 1 to 180 printable characters.")
            payload = await file.read(MAX_BYTES + 1)
        finally:
            await file.close()
        return await run_in_threadpool(lambda: store.upload(name, len(payload), ingest(name, payload)))

    @app.post("/demo", status_code=201)
    def demo():
        payload = sample_data()
        return store.upload("sales_2026.csv", len(payload), ingest("sales_2026.csv", payload), DEFINITIONS)

    @app.get("/datasets/{dataset_id}")
    def dataset(dataset_id: UUID, version: Version | None = None):
        saved, definitions = store.context(dataset_id, version)
        return {**saved, "definitions": definitions}

    @app.get("/datasets/{dataset_id}/preview")
    def preview(dataset_id: UUID, version: Version | None = None,
                offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=100)] = 20):
        saved = store.version(dataset_id, version, content=True)
        frame = restore(saved["content"])
        return {"version": saved["version"], "total": len(frame), "columns": list(frame.columns),
                "rows": records(frame.iloc[offset:offset + limit])}

    @app.get("/datasets/{dataset_id}/correlation")
    def correlations(dataset_id: UUID, version: Version | None = None,
                     columns: Annotated[list[str] | None, Query(max_length=40)] = None):
        saved = store.version(dataset_id, version, content=True)
        numeric = [col["name"] for col in saved["profile"]["columns"] if col["type"] in {"Integer", "Float"}]
        names = columns or numeric[:40]
        if len(set(names)) != len(names):
            raise DataError("Select distinct correlation columns.")
        return correlation(restore(saved["content"]), names)

    @app.get("/datasets/{dataset_id}/download")
    def download(dataset_id: UUID, version: Version | None = None):
        saved = store.version(dataset_id, version, content=True)
        return Response(saved["content"], media_type="application/vnd.apache.parquet",
                        headers={"Content-Disposition": f'attachment; filename="dataset-v{saved["version"]}.parquet"'})

    @app.put("/datasets/{dataset_id}/definition")
    def set_definition(dataset_id: UUID, version: Version, column: Annotated[str, Query(min_length=1, max_length=120)], body: Definition):
        data = body.model_dump(mode="json")
        data["aggregations"].sort()
        store.save_definition(dataset_id, version, column, data)
        return data

    @app.get("/datasets/{dataset_id}/versions")
    def versions(dataset_id: UUID):
        return store.versions(dataset_id)

    @app.get("/datasets/{dataset_id}/history")
    def history(dataset_id: UUID):
        return store.history(dataset_id)

    @app.get("/datasets/{dataset_id}/plans")
    def pending(dataset_id: UUID, version: Version):
        return store.pending(dataset_id, version)

    @app.post("/datasets/{dataset_id}/plans", status_code=201)
    def propose(dataset_id: UUID, body: Proposal):
        return store.propose(dataset_id, body.version, body, "manual", "Manual cleaning plan")

    @app.post("/datasets/{dataset_id}/assistant", status_code=201)
    def assistant(dataset_id: UUID, body: Prompt):
        saved, definitions = store.context(dataset_id, body.version)
        plan = draft(body.prompt, saved["profile"], definitions)
        origin = "model" if os.getenv("IDAP_LLM_MODEL") else "offline planner"
        return store.propose(dataset_id, body.version, plan, origin, body.prompt, definitions)

    @app.post("/datasets/{dataset_id}/restore", status_code=201)
    def prepare_restore(dataset_id: UUID, body: RestoreRequest):
        return store.propose_restore(dataset_id, body.target, body.current)

    @app.post("/plans/{plan_id}/decision")
    def decide(plan_id: UUID, body: Decision):
        return store.decide(plan_id, body.approve)

    return app


@lru_cache
def plotly_bundle():
    return get_plotlyjs()


app = create_app()
