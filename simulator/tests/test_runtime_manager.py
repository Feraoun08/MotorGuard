
import pytest

from simulator.runtime_manager import FactoryRuntimeManager
from simulator.factory import FactoryEngine
from simulator.motor import MotorConfig, VirtualMotor
from simulator.dataset_provider import DatasetProvider
from simulator.sensors import SensorSimulator


@pytest.fixture
def runtime():

    provider = DatasetProvider(random_seed=42)
    sensor_simulator = SensorSimulator(random_seed=42)

    engine = FactoryEngine(
        dataset_provider=provider,
        sensor_simulator=sensor_simulator,
        interval_seconds=0.1,
    )

    manager = FactoryRuntimeManager()

    manager.register_factory("FACTORY_01", engine)

    return manager


def create_motor(motor_id, factory_id="FACTORY_01"):

    config = MotorConfig(
        motor_id=motor_id,
        name=f"Motor {motor_id}",
        bearing_condition="Normal_1",
        factory_id=factory_id,
        line_id="LINE_01",
    )

    return VirtualMotor(config=config)


def test_factory_registration(runtime):

    assert runtime.list_factories() == ["FACTORY_01"]


def test_motor_registration(runtime):

    motor = create_motor("MOTOR_101")

    result = runtime.register_motor(
        "FACTORY_01",
        motor,
    )

    assert result["motor_id"] == "MOTOR_101"

    engine = runtime.get_factory("FACTORY_01")

    assert engine.has_motor("MOTOR_101")


def test_duplicate_motor_registration(runtime):

    motor = create_motor("MOTOR_101")

    runtime.register_motor("FACTORY_01", motor)

    duplicate = create_motor("MOTOR_101")

    with pytest.raises(ValueError):
        runtime.register_motor(
            "FACTORY_01",
            duplicate,
        )


def test_motor_start_stop(runtime):

    motor = create_motor("MOTOR_101")

    runtime.register_motor("FACTORY_01", motor)

    started = runtime.start_motor(
        "FACTORY_01",
        "MOTOR_101",
    )

    assert started["state"] == "RUNNING"

    stopped = runtime.stop_motor(
        "FACTORY_01",
        "MOTOR_101",
    )

    assert stopped["state"] == "STOPPED"


def test_motor_removal(runtime):

    motor = create_motor("MOTOR_101")

    runtime.register_motor("FACTORY_01", motor)

    removed = runtime.unregister_motor(
        "FACTORY_01",
        "MOTOR_101",
    )

    assert removed["motor_id"] == "MOTOR_101"

    assert runtime.get_factory("FACTORY_01").motor_count == 0


def test_factory_status(runtime):

    motor = create_motor("MOTOR_101")

    runtime.register_motor("FACTORY_01", motor)

    status = runtime.get_factory_status("FACTORY_01")

    assert status["factory_id"] == "FACTORY_01"
    assert status["motor_count"] == 1


def test_runtime_status(runtime):

    motor = create_motor("MOTOR_101")

    runtime.register_motor("FACTORY_01", motor)

    status = runtime.get_runtime_status()

    assert status["factory_count"] == 1
    assert status["motor_count"] == 1
    assert "FACTORY_01" in status["factories"]


def test_motor_factory_mismatch(runtime):

    motor = create_motor(
        "MOTOR_101",
        factory_id="FACTORY_99",
    )

    with pytest.raises(ValueError):
        runtime.register_motor(
            "FACTORY_01",
            motor,
        )


def test_factory_removal_with_motors_fails(runtime):

    motor = create_motor("MOTOR_101")

    runtime.register_motor(
        "FACTORY_01",
        motor,
    )

    with pytest.raises(RuntimeError):
        runtime.unregister_factory("FACTORY_01")
