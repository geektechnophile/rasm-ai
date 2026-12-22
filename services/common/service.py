"""Start-up shared by the five Python services: guard first, then the self-scan, then listen."""
import contextlib, importlib, logging, sys

from common.netguard import install_network_guard

log = logging.getLogger("jarvis")


def run(target):
    """target is "module:function". Used by every `python -m <service>`."""
    install_network_guard()                       # before any other import, so nothing slips past it
    from common import secretscan
    if hits := secretscan.scan(["/app", "/config"]):
        sys.exit("Refusing to start. FOUND: " + ", ".join(hits))
    import uvicorn
    logging.basicConfig(level="INFO", format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel("WARNING")
    module, function = target.split(":")
    app = getattr(importlib.import_module(module), function)()
    # Plain asyncio, because uvloop bypasses the guard. No access log, because search words are in the URLs.
    uvicorn.run(app, host="0.0.0.0", port=8000, loop="asyncio", access_log=False, log_level="warning",
                server_header=False, timeout_graceful_shutdown=5)


def make_app(name, health=dict, lifespan=None):
    from fastapi import FastAPI
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse
    from common.errors import Fault

    # No /docs page: it loads scripts from a website. No telemetry: FastAPI can send requests and errors to a server.
    app = FastAPI(title=name, docs_url=None, redoc_url=None, openapi_url=None,
                  telemetry=dict.fromkeys(("auto_configure", "tracing", "metrics", "logs", "operation_spans"), False),
                  lifespan=lifespan or (lambda _: contextlib.nullcontext()))

    def answer(fault):
        return JSONResponse(fault.body(), fault.status)

    @app.exception_handler(Fault)
    async def on_fault(_, e):
        return answer(e)

    @app.exception_handler(RequestValidationError)
    async def on_invalid(_, e):                   # says which field is wrong, never repeats its content
        return answer(Fault("E_VALIDATION", "; ".join(
            f"{'.'.join(str(p) for p in x['loc'][1:]) or 'body'}: {x['msg']}" for x in e.errors())))

    @app.exception_handler(Exception)
    async def on_crash(_, e):
        log.error("%s crashed: %s", name, type(e).__name__)
        return answer(Fault("E_INTERNAL", f"{name} hit an unexpected error. See: docker compose logs {name}"))

    @app.get("/healthz")
    def healthz():
        return {"service": name, "ok": True, **health()}

    return app


def not_built_app(name, sprint):
    """A sealed, healthy container whose features come in a later sprint."""
    from common.errors import Fault
    app = make_app(name)

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def not_yet(path: str):
        raise Fault("E_NOT_BUILT", f"The {name} service is built in Sprint {sprint}.")

    return app
