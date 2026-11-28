
import json
import threading

import pytest

from backend.mqtt.runtime_command_service import (
    RuntimeCommandService,
    PendingCommand,
)


def create_service():

    from unittest.mock import MagicMock

    config = MagicMock()

    config.mqtt_client_id = "test_backend"
    config.mqtt_username = None
    config.mqtt_password = None
    config.mqtt_qos = 1
    config.mqtt_host = "localhost"
    config.mqtt_port = 1883
    config.mqtt_keepalive = 60

    return RuntimeCommandService(
        config=config,
        response_timeout=0.2,
    )


def test_service_initialization():

    service = create_service()

    assert service.is_connected is False
    assert service.sent_count == 0
    assert service.response_count == 0


def test_execute_requires_connection():

    service = create_service()

    with pytest.raises(RuntimeError):
        service.execute(
            command="START_MOTOR",
            payload={
                "factory_id": "FACTORY_01",
                "motor_id": "MOTOR_001",
            },
        )


def test_response_matching():

    service = create_service()

    pending = PendingCommand(
        event=threading.Event()
    )

    request_id = "request_001"

    service._pending[request_id] = pending

    class MockMessage:

        topic = (
            "motorguard/runtime/responses/request_001"
        )

        payload = json.dumps({
            "request_id": request_id,
            "success": True,
            "command": "START_MOTOR",
            "result": {
                "motor_id": "MOTOR_001",
                "state": "RUNNING",
            },
        }).encode("utf-8")

    service._on_message(
        None,
        None,
        MockMessage(),
    )

    assert pending.event.is_set()
    assert pending.response["success"] is True
    assert pending.response["request_id"] == request_id
    assert service.response_count == 1


def test_unknown_response_does_not_crash():

    service = create_service()

    class MockMessage:

        topic = "motorguard/runtime/responses/unknown"

        payload = json.dumps({
            "request_id": "unknown",
            "success": True,
        }).encode("utf-8")

    service._on_message(
        None,
        None,
        MockMessage(),
    )

    assert service.response_count == 0


def test_invalid_response_json():

    service = create_service()

    class MockMessage:

        topic = "motorguard/runtime/responses/test"
        payload = b"{invalid-json"

    service._on_message(
        None,
        None,
        MockMessage(),
    )

    assert service.response_count == 0


def test_statistics():

    service = create_service()

    stats = service.get_statistics()

    assert stats["connected"] is False
    assert stats["sent"] == 0
    assert stats["responses"] == 0
    assert stats["timeouts"] == 0
    assert stats["pending"] == 0
