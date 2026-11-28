
import pytest

from communication.runtime_topics import (
    runtime_response_topic,
    validate_runtime_request_id,
)


def test_response_topic():

    assert runtime_response_topic(
        "abc123"
    ) == "motorguard/runtime/responses/abc123"


def test_request_id_validation():

    assert validate_runtime_request_id("abc123")
    assert validate_runtime_request_id("req_001")
    assert validate_runtime_request_id("req-001")

    assert not validate_runtime_request_id("")
    assert not validate_runtime_request_id("../invalid")
    assert not validate_runtime_request_id("invalid/id")


def test_invalid_request_id_raises():

    with pytest.raises(ValueError):
        runtime_response_topic("../invalid")
