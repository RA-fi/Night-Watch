import json
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from engine import NightWatchEngine
from validator import ValidationError, validate_event


load_dotenv()


def _reject_json_constant(value: str) -> None:
    raise ValueError("invalid JSON numeric constant: {}".format(value))


def create_app(engine: Any = None) -> FastAPI:
    application = FastAPI(title="Night Watch")
    application.state.engine = engine or NightWatchEngine()

    @application.get("/health")
    async def health() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @application.post("/decide")
    async def decide(request: Request) -> JSONResponse:
        raw_body = await request.body()
        try:
            payload = json.loads(raw_body, parse_constant=_reject_json_constant)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return JSONResponse(
                status_code=400, content={"error": "MALFORMED_JSON"}
            )
        if not isinstance(payload, dict):
            return JSONResponse(
                status_code=400, content={"error": "MALFORMED_JSON"}
            )

        try:
            event = validate_event(payload)
        except ValidationError as exc:
            error_code = exc.code.split(":", 1)[0]
            return JSONResponse(
                status_code=400, content={"error": error_code}
            )

        status, body = await application.state.engine.decide(event)
        return JSONResponse(status_code=status, content=body)

    return application


app = create_app()
