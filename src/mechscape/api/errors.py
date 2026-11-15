"""Keep transport status codes out of scientific and application modules."""

from fastapi.responses import JSONResponse
from mechscape.errors import (
    MechScapeError,
    ProjectBusyError,
    ConflictError,
    ReadOnlyError,
    RecoveryRequiredError,
)
from pydantic import ValidationError


def install_errors(app):
    @app.exception_handler(MechScapeError)
    async def handle(request, error):
        status = (
            409
            if isinstance(
                error, (ProjectBusyError, ConflictError, ReadOnlyError, RecoveryRequiredError)
            )
            else 422
        )
        body = {"detail": str(error), "code": type(error).__name__}
        if isinstance(error, RecoveryRequiredError) and error.project_path:
            body["project_path"] = error.project_path
        return JSONResponse(body, status_code=status)

    @app.exception_handler(ValidationError)
    async def validation(request, error):
        return JSONResponse({"detail": str(error), "code": "ValidationError"}, status_code=422)

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        return JSONResponse({"detail": str(error)}, status_code=400)

    @app.exception_handler(KeyError)
    async def missing(request, error):
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.exception_handler(FileNotFoundError)
    async def missing_file(request, error):
        return JSONResponse({"detail": str(error)}, status_code=404)
