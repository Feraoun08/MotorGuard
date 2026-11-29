
import httpx
import pytest

from simulator.backend_asset_client import (
    BackendAssetClient,
    BackendAssetClientError,
)


BASE_URL = "http://127.0.0.1:8000"


@pytest.fixture
def client():
    instance = BackendAssetClient(
        base_url=BASE_URL,
        timeout=5.0,
    )

    yield instance

    instance.close()


# =========================================================
# HELPERS
# =========================================================

def mock_client_get(monkeypatch, handler):
    monkeypatch.setattr(
        httpx.Client,
        "get",
        handler,
    )


def make_response(url, status_code=200, json_data=None, content=None):
    request = httpx.Request(
        "GET",
        f"{BASE_URL}{url}",
    )

    if content is not None:
        return httpx.Response(
            status_code=status_code,
            content=content,
            request=request,
        )

    return httpx.Response(
        status_code=status_code,
        json=json_data,
        request=request,
    )


# =========================================================
# FACTORIES
# =========================================================

def test_fetch_factories(client, monkeypatch):

    expected_data = [
        {"id": "FACTORY_01", "name": "Factory 01"},
        {"id": "FACTORY_02", "name": "Factory 02"},
    ]

    def mock_get(self, url, *args, **kwargs):
        assert url == "/api/factories"

        return make_response(
            url,
            json_data=expected_data,
        )

    mock_client_get(monkeypatch, mock_get)

    result = client.fetch_factories()

    assert result == expected_data


# =========================================================
# PRODUCTION LINES
# =========================================================

def test_fetch_lines(client, monkeypatch):

    expected_data = [
        {"id": "LINE_01", "name": "Production Line 01"},
        {"id": "LINE_02", "name": "Production Line 02"},
    ]

    expected_endpoint = "/api/factories/FACTORY_01/lines"

    def mock_get(self, url, *args, **kwargs):
        assert url == expected_endpoint

        return make_response(
            url,
            json_data=expected_data,
        )

    mock_client_get(monkeypatch, mock_get)

    result = client.fetch_lines("FACTORY_01")

    assert result == expected_data


# =========================================================
# MOTORS
# =========================================================

def test_fetch_motors(client, monkeypatch):

    expected_data = [
        {
            "id": "MOTOR_001",
            "name": "Conveyor Motor",
            "factory_id": "FACTORY_01",
            "line_id": "LINE_01",
        },
        {
            "id": "MOTOR_002",
            "name": "Pump Motor",
            "factory_id": "FACTORY_01",
            "line_id": "LINE_01",
        },
    ]

    expected_endpoint = (
        "/api/factories/FACTORY_01/"
        "lines/LINE_01/motors"
    )

    def mock_get(self, url, *args, **kwargs):
        assert url == expected_endpoint

        return make_response(
            url,
            json_data=expected_data,
        )

    mock_client_get(monkeypatch, mock_get)

    result = client.fetch_motors(
        "FACTORY_01",
        "LINE_01",
    )

    assert result == expected_data


# =========================================================
# HTTP STATUS ERRORS
# =========================================================

@pytest.mark.parametrize(
    "status_code",
    [400, 404, 500, 503],
)
def test_http_status_error(
    client,
    monkeypatch,
    status_code,
):

    def mock_get(self, url, *args, **kwargs):
        return make_response(
            url,
            status_code=status_code,
        )

    mock_client_get(monkeypatch, mock_get)

    with pytest.raises(BackendAssetClientError):
        client.fetch_factories()


# =========================================================
# CONNECTION FAILURE
# =========================================================

def test_connection_error(client, monkeypatch):

    def mock_get(self, url, *args, **kwargs):
        request = httpx.Request(
            "GET",
            f"{BASE_URL}{url}",
        )

        raise httpx.ConnectError(
            "Connection refused",
            request=request,
        )

    mock_client_get(monkeypatch, mock_get)

    with pytest.raises(
        BackendAssetClientError,
        match="Unable to reach backend",
    ):
        client.fetch_factories()


# =========================================================
# TIMEOUT
# =========================================================

def test_timeout_error(client, monkeypatch):

    def mock_get(self, url, *args, **kwargs):
        request = httpx.Request(
            "GET",
            f"{BASE_URL}{url}",
        )

        raise httpx.TimeoutException(
            "Request timed out",
            request=request,
        )

    mock_client_get(monkeypatch, mock_get)

    with pytest.raises(
        BackendAssetClientError,
        match="Unable to reach backend",
    ):
        client.fetch_factories()


# =========================================================
# INVALID JSON
# =========================================================

def test_invalid_json(client, monkeypatch):

    def mock_get(self, url, *args, **kwargs):
        return make_response(
            url,
            content=b"not valid json",
        )

    mock_client_get(monkeypatch, mock_get)

    with pytest.raises(
        BackendAssetClientError,
        match="Invalid JSON response",
    ):
        client.fetch_factories()


# =========================================================
# INVALID API RESPONSE TYPES
# =========================================================

def test_factories_response_must_be_list(
    client,
    monkeypatch,
):

    def mock_get(self, url, *args, **kwargs):
        return make_response(
            url,
            json_data={"factories": []},
        )

    mock_client_get(monkeypatch, mock_get)

    with pytest.raises(
        BackendAssetClientError,
        match="Expected factory endpoint to return a list",
    ):
        client.fetch_factories()


def test_lines_response_must_be_list(
    client,
    monkeypatch,
):

    def mock_get(self, url, *args, **kwargs):
        return make_response(
            url,
            json_data={"lines": []},
        )

    mock_client_get(monkeypatch, mock_get)

    with pytest.raises(
        BackendAssetClientError,
        match="Expected lines list",
    ):
        client.fetch_lines("FACTORY_01")


def test_motors_response_must_be_list(
    client,
    monkeypatch,
):

    def mock_get(self, url, *args, **kwargs):
        return make_response(
            url,
            json_data={"motors": []},
        )

    mock_client_get(monkeypatch, mock_get)

    with pytest.raises(
        BackendAssetClientError,
        match="Expected motors list",
    ):
        client.fetch_motors(
            "FACTORY_01",
            "LINE_01",
        )
