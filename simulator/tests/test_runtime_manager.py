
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


import threading
import time


def wait_until(predicate, timeout=3.0, interval=0.02):
    """Wait until a condition becomes true or timeout."""
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True

        time.sleep(interval)

    return predicate()


def test_factory_start_stop_lifecycle(runtime):

    motor = create_motor("MOTOR_101")
    runtime.register_motor("FACTORY_01", motor)

    engine = runtime.get_factory("FACTORY_01")

    runtime.start_factory("FACTORY_01")

    assert wait_until(lambda: engine.is_running)

    status = runtime.get_factory_status("FACTORY_01")

    assert status["runtime_active"] is True
    assert status["engine_running"] is True
    assert status["thread"]["thread_alive"] is True
    assert status["consistency"]["consistent"] is True

    runtime.stop_factory("FACTORY_01")

    assert wait_until(lambda: not engine.is_running)

    status = runtime.get_factory_status("FACTORY_01")

    assert status["runtime_active"] is False
    assert status["engine_running"] is False
    assert status["thread"]["thread_alive"] is False
    assert status["consistency"]["consistent"] is True

    assert motor.state.value == "STOPPED"


def test_motor_stop_and_restart_while_factory_running(runtime):

    motor = create_motor("MOTOR_101")

    runtime.register_motor("FACTORY_01", motor)

    engine = runtime.get_factory("FACTORY_01")

    runtime.start_factory("FACTORY_01")

    assert wait_until(lambda: engine.is_running)

    stopped = runtime.stop_motor(
        "FACTORY_01",
        "MOTOR_101",
    )

    assert stopped["state"] == "STOPPED"
    assert engine.is_running

    status = runtime.get_factory_status("FACTORY_01")

    assert status["runtime_active"] is True
    assert status["consistency"]["consistent"] is True

    restarted = runtime.start_motor(
        "FACTORY_01",
        "MOTOR_101",
    )

    assert restarted["state"] == "RUNNING"
    assert engine.is_running

    runtime.stop_factory("FACTORY_01")

    assert motor.state.value == "STOPPED"


def test_engine_running_without_runtime_thread_is_inconsistent(runtime):

    engine = runtime.get_factory("FACTORY_01")

    # Simulate an engine that reports running without a runtime thread.
    result = runtime._get_consistency_status(
        engine=engine,
        thread_alive=False,
    )

    # The fixture engine is initially stopped. We use a minimal fake
    # engine here instead of manipulating FactoryEngine internals.
    class FakeEngine:

        is_running = True

        def list_motors(self):
            return []

    result = runtime._get_consistency_status(
        FakeEngine(),
        thread_alive=False,
    )

    assert result["consistent"] is False
    assert any(
        "Engine is running but runtime thread is inactive"
        in issue
        for issue in result["issues"]
    )


def test_runtime_thread_alive_with_stopped_engine_is_inconsistent(runtime):

    class FakeEngine:

        is_running = False

        def list_motors(self):
            return []

    result = runtime._get_consistency_status(
        FakeEngine(),
        thread_alive=True,
    )

    assert result["consistent"] is False
    assert any(
        "Runtime thread is active but engine is not running"
        in issue
        for issue in result["issues"]
    )


def test_running_motor_with_stopped_engine_is_inconsistent(runtime):

    class FakeMotor:

        motor_id = "MOTOR_999"
        state = "RUNNING"

    class FakeEngine:

        is_running = False

        def list_motors(self):
            return [FakeMotor()]

    result = runtime._get_consistency_status(
        FakeEngine(),
        thread_alive=False,
    )

    assert result["consistent"] is False
    assert any(
        "MOTOR_999" in issue
        for issue in result["issues"]
    )


def test_dead_thread_cleanup(runtime):

    dead_thread = threading.Thread(
        target=lambda: None,
        name="DeadRuntimeTestThread",
    )

    dead_thread.start()
    dead_thread.join(timeout=1)

    assert not dead_thread.is_alive()

    # Inject a stale thread registration.
    runtime._threads["FACTORY_01"] = dead_thread

    runtime.get_factory_status("FACTORY_01")

    assert "FACTORY_01" not in runtime._threads


def test_runtime_thread_crash_is_captured(runtime):

    engine = runtime.get_factory("FACTORY_01")

    def crashing_run(*args, **kwargs):
        raise RuntimeError("Simulated runtime crash")

    engine.run = crashing_run

    runtime.start_factory("FACTORY_01")

    assert wait_until(
        lambda: "FACTORY_01" not in runtime._threads
    )

    status = runtime.get_factory_status("FACTORY_01")

    assert status["runtime_active"] is False
    assert status["last_runtime_error"] is not None
    assert "Simulated runtime crash" in status["last_runtime_error"]




def test_runtime_status_returns_structured_motor_data(runtime):

    motor = create_motor("MOTOR_101")

    runtime.register_motor(
        "FACTORY_01",
        motor,
    )

    factory_status = runtime.get_factory_status(
        "FACTORY_01"
    )

    runtime_status = runtime.get_runtime_status()

    factory_motor = factory_status["motors"][0]

    global_motor = (
        runtime_status["factories"]["FACTORY_01"]["motors"][0]
    )

    expected_fields = {
        "motor_id",
        "name",
        "factory_id",
        "line_id",
        "bearing_condition",
        "sampling_mode",
        "state",
    }

    assert isinstance(factory_motor, dict)
    assert isinstance(global_motor, dict)

    assert expected_fields.issubset(factory_motor.keys())
    assert expected_fields.issubset(global_motor.keys())

    assert factory_motor["motor_id"] == "MOTOR_101"
    assert factory_motor["factory_id"] == "FACTORY_01"
    assert factory_motor["state"] == "STOPPED"

    assert global_motor["motor_id"] == "MOTOR_101"

    assert not any(
        isinstance(motor_data, str)
        for motor_data in factory_status["motors"]
    )

