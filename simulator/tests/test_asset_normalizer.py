from unittest.mock import Mock

import pytest

from simulator.asset_normalizer import (
    AssetNormalizer,
    AssetNormalizationError,
)


@pytest.fixture
def mock_client():
    return Mock()


@pytest.fixture
def normalizer(mock_client):
    return AssetNormalizer(mock_client)


# =========================================================
# MULTIPLE FACTORIES
# =========================================================

def test_normalize_multiple_factories(normalizer, mock_client):

    mock_client.fetch_factories.return_value = [
        {"id": "FACTORY_01", "name": "Factory 01"},
        {"id": "FACTORY_02", "name": "Factory 02"},
    ]

    mock_client.fetch_lines.side_effect = [
        [{"id": "LINE_01"}],
        [{"id": "LINE_02"}],
    ]

    mock_client.fetch_motors.side_effect = [
        [{"id": "MOTOR_001", "name": "Motor 1"}],
        [{"id": "MOTOR_002", "name": "Motor 2"}],
    ]

    result = normalizer.normalize()

    assert len(result["factories"]) == 2

    assert result["factories"][0]["id"] == "FACTORY_01"
    assert result["factories"][1]["id"] == "FACTORY_02"

    assert mock_client.fetch_lines.call_count == 2
    assert mock_client.fetch_motors.call_count == 2


# =========================================================
# MOTOR DEFAULTS
# =========================================================

def test_motor_defaults_are_applied(normalizer, mock_client):

    mock_client.fetch_factories.return_value = [
        {"id": "FACTORY_01"},
    ]

    mock_client.fetch_lines.return_value = [
        {"id": "LINE_01"},
    ]

    mock_client.fetch_motors.return_value = [
        {
            "id": "MOTOR_001",
            "name": "Conveyor Motor",
        }
    ]

    result = normalizer.normalize()

    motor = (
        result["factories"][0]["lines"][0]["motors"][0]
    )

    assert motor["bearing_condition"] == "Normal_1"
    assert motor["sampling_mode"] == "random"


# =========================================================
# PRESERVE EXISTING MOTOR CONFIGURATION
# =========================================================

def test_existing_motor_configuration_is_preserved(
    normalizer,
    mock_client,
):

    mock_client.fetch_factories.return_value = [
        {"id": "FACTORY_01"},
    ]

    mock_client.fetch_lines.return_value = [
        {"id": "LINE_01"},
    ]

    mock_client.fetch_motors.return_value = [
        {
            "id": "MOTOR_001",
            "name": "Pump Motor",
            "bearing_condition": "Ball_007_1",
            "sampling_mode": "sequential",
        }
    ]

    result = normalizer.normalize()

    motor = (
        result["factories"][0]["lines"][0]["motors"][0]
    )

    assert motor["bearing_condition"] == "Ball_007_1"
    assert motor["sampling_mode"] == "sequential"


# =========================================================
# EMPTY FACTORIES
# =========================================================

def test_empty_factory_list(normalizer, mock_client):

    mock_client.fetch_factories.return_value = []

    result = normalizer.normalize()

    assert result == {"factories": []}

    mock_client.fetch_lines.assert_not_called()
    mock_client.fetch_motors.assert_not_called()


# =========================================================
# FACTORY WITH NO LINES
# =========================================================

def test_factory_without_lines(normalizer, mock_client):

    mock_client.fetch_factories.return_value = [
        {"id": "FACTORY_01"},
    ]

    mock_client.fetch_lines.return_value = []

    result = normalizer.normalize()

    assert result == {
        "factories": [
            {
                "id": "FACTORY_01",
                "lines": [],
            }
        ]
    }

    mock_client.fetch_motors.assert_not_called()


# =========================================================
# LINE WITH NO MOTORS
# =========================================================

def test_line_without_motors(normalizer, mock_client):

    mock_client.fetch_factories.return_value = [
        {"id": "FACTORY_01"},
    ]

    mock_client.fetch_lines.return_value = [
        {"id": "LINE_01"},
    ]

    mock_client.fetch_motors.return_value = []

    result = normalizer.normalize()

    assert result["factories"][0]["lines"][0] == {
        "id": "LINE_01",
        "motors": [],
    }


# =========================================================
# INVALID FACTORY
# =========================================================

def test_missing_factory_id(normalizer, mock_client):

    mock_client.fetch_factories.return_value = [
        {"name": "Factory Without ID"},
    ]

    with pytest.raises(AssetNormalizationError):
        normalizer.normalize()


# =========================================================
# INVALID LINE
# =========================================================

def test_missing_line_id(normalizer, mock_client):

    mock_client.fetch_factories.return_value = [
        {"id": "FACTORY_01"},
    ]

    mock_client.fetch_lines.return_value = [
        {"name": "Line Without ID"},
    ]

    with pytest.raises(AssetNormalizationError):
        normalizer.normalize()


# =========================================================
# INVALID MOTOR
# =========================================================

def test_missing_motor_id(normalizer, mock_client):

    mock_client.fetch_factories.return_value = [
        {"id": "FACTORY_01"},
    ]

    mock_client.fetch_lines.return_value = [
        {"id": "LINE_01"},
    ]

    mock_client.fetch_motors.return_value = [
        {"name": "Motor Without ID"},
    ]

    with pytest.raises(AssetNormalizationError):
        normalizer.normalize()


def test_missing_motor_name(normalizer, mock_client):

    mock_client.fetch_factories.return_value = [
        {"id": "FACTORY_01"},
    ]

    mock_client.fetch_lines.return_value = [
        {"id": "LINE_01"},
    ]

    mock_client.fetch_motors.return_value = [
        {"id": "MOTOR_001"},
    ]

    with pytest.raises(AssetNormalizationError):
        normalizer.normalize()