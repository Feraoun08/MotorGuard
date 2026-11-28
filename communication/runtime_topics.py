
import re


RUNTIME_COMMAND_TOPIC = "motorguard/runtime/commands"
RUNTIME_STATUS_TOPIC = "motorguard/runtime/status"

RUNTIME_RESPONSE_PREFIX = "motorguard/runtime/responses"

REQUEST_ID_PATTERN = re.compile(
    r"^[A-Za-z0-9_-]{1,100}$"
)


def runtime_response_topic(request_id: str) -> str:

    if not isinstance(request_id, str):
        raise TypeError("request_id must be a string")

    if not REQUEST_ID_PATTERN.fullmatch(request_id):
        raise ValueError("Invalid request_id")

    return f"{RUNTIME_RESPONSE_PREFIX}/{request_id}"


def validate_runtime_request_id(request_id: str) -> bool:

    if not isinstance(request_id, str):
        return False

    return bool(
        REQUEST_ID_PATTERN.fullmatch(request_id)
    )
