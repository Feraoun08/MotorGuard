from typing import Any

from pydantic import BaseModel, Field


class RuntimeCommandResponse(BaseModel):
    success: bool
    command: str | None = None
    request_id: str | None = None
    result: Any = None
    error: str | None = None


class RuntimeStatusResponse(BaseModel):
    success: bool
    result: Any = None
    error: str | None = None


class RuntimeMotorCommand(BaseModel):
    factory_id: str = Field(min_length=1)
    motor_id: str = Field(min_length=1)


class RuntimeFactoryCommand(BaseModel):
    factory_id: str = Field(min_length=1)