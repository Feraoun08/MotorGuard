
import logging

from fastapi import APIRouter, HTTPException, Request

from backend.api.schemas.runtime import (
    RuntimeCommandResponse,
    RuntimeMotorCommand,
    RuntimeStatusResponse,
)

logger = logging.getLogger("motorguard.api.runtime")

router = APIRouter(
    prefix="/api/runtime",
    tags=["Simulator Runtime"],
)


def get_runtime_service(request: Request):
    service = getattr(
        request.app.state,
        "runtime_command_service",
        None,
    )

    if service is None:
        raise HTTPException(
            status_code=503,
            detail="Runtime command service is unavailable.",
        )

    if not service.is_connected:
        raise HTTPException(
            status_code=503,
            detail="Runtime MQTT command service is disconnected.",
        )

    return service


def execute_runtime_command(
    service,
    command: str,
    payload: dict,
):
    try:
        response = service.execute(
            command=command,
            payload=payload,
        )

    except TimeoutError:
        raise HTTPException(
            status_code=504,
            detail=f"Simulator timeout executing {command}.",
        )

    except Exception:
        logger.exception(
            "Runtime command failed: %s",
            command,
        )

        raise HTTPException(
            status_code=502,
            detail="Runtime command communication failed.",
        )

    if not isinstance(response, dict):
        raise HTTPException(
            status_code=502,
            detail="Invalid simulator response.",
        )

    if not response.get("success", False):

        error = response.get(
            "error",
            "Runtime command failed.",
        )

        if "timeout" in str(error).lower():
            raise HTTPException(
                status_code=504,
                detail=str(error),
            )

        raise HTTPException(
            status_code=400,
            detail=str(error),
        )

    return response


# =============================================================
# GLOBAL STATUS
# =============================================================

@router.get(
    "/status",
    response_model=RuntimeStatusResponse,
)
def get_runtime_status(request: Request):

    service = get_runtime_service(request)

    response = execute_runtime_command(
        service,
        "GET_RUNTIME_STATUS",
        {},
    )

    return {
        "success": True,
        "result": response.get("result"),
    }


# =============================================================
# FACTORY CONTROL
# =============================================================

@router.post(
    "/factories/{factory_id}/start",
    response_model=RuntimeCommandResponse,
)
def start_factory(
    factory_id: str,
    request: Request,
):

    service = get_runtime_service(request)

    return execute_runtime_command(
        service,
        "START_FACTORY",
        {
            "factory_id": factory_id,
        },
    )


@router.post(
    '/factories/{factory_id}/stop',
    response_model=RuntimeCommandResponse,
)
def stop_factory(
    factory_id: str,
    request: Request,
):

    service = get_runtime_service(request)

    return execute_runtime_command(
        service,
        "STOP_FACTORY",
        {
            "factory_id": factory_id,
        },
    )


@router.get(
    '/factories/{factory_id}/status',
    response_model=RuntimeStatusResponse,
)
def get_factory_status(
    factory_id: str,
    request: Request,
):

    service = get_runtime_service(request)

    response = execute_runtime_command(
        service,
        "GET_FACTORY_STATUS",
        {
            "factory_id": factory_id,
        },
    )

    return {
        "success": True,
        "result": response.get("result"),
    }


# =============================================================
# MOTOR CONTROL
# =============================================================

@router.post(
    '/motors/{motor_id}/start',
    response_model=RuntimeCommandResponse,
)
def start_motor(
    motor_id: str,
    payload: RuntimeMotorCommand,
    request: Request,
):

    if payload.motor_id != motor_id:
        raise HTTPException(
            status_code=400,
            detail="Motor ID mismatch.",
        )

    service = get_runtime_service(request)

    return execute_runtime_command(
        service,
        "START_MOTOR",
        payload.model_dump(),
    )


@router.post(
    '/motors/{motor_id}/stop',
    response_model=RuntimeCommandResponse,
)
def stop_motor(
    motor_id: str,
    payload: RuntimeMotorCommand,
    request: Request,
):

    if payload.motor_id != motor_id:
        raise HTTPException(
            status_code=400,
            detail="Motor ID mismatch.",
        )

    service = get_runtime_service(request)

    return execute_runtime_command(
        service,
        "STOP_MOTOR",
        payload.model_dump(),
    )
