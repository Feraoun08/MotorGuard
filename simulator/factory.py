
import logging
import threading
from datetime import datetime, timezone
from typing import Callable, Optional

from simulator.config import MotorState
from simulator.sensors import SensorSimulator
from simulator.scenarios import apply_scenario
from simulator.motor import MotorConfig, VirtualMotor


logger = logging.getLogger("motor_guard.factory")


class FactoryEngine:
    """
    Runtime engine for a factory containing multiple virtual motors.

    Supports:
    - Dynamic motor registration and removal
    - Individual motor start/stop
    - Runtime scenario changes
    - Thread-safe motor registry access
    - Runtime motor status inspection
    - Independent telemetry generation per motor
    """

    def __init__(
        self,
        dataset_provider,
        sensor_simulator: Optional[SensorSimulator] = None,
        interval_seconds: float = 2.0,
    ):
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")

        self.dataset_provider = dataset_provider

        self.sensor_simulator = (
            sensor_simulator or SensorSimulator()
        )

        self.interval_seconds = interval_seconds

        self.motors: dict[str, VirtualMotor] = {}

        self._registry_lock = threading.RLock()
        self._stop_event = threading.Event()
        self._running = False

    # ==========================================================
    # MOTOR REGISTRY
    # ==========================================================

    def register_motor(self, motor: VirtualMotor):
        """
        Register a motor at runtime.

        Motor IDs must be unique within this FactoryEngine.
        """

        if not isinstance(motor, VirtualMotor):
            raise TypeError(
                "motor must be a VirtualMotor instance"
            )

        with self._registry_lock:

            if motor.motor_id in self.motors:
                raise ValueError(
                    f"Motor already registered: {motor.motor_id}"
                )

            self.motors[motor.motor_id] = motor

        logger.info(
            "Motor registered: %s",
            motor.motor_id,
        )

        return motor

    def register_motor_from_config(
        self,
        config: MotorConfig,
    ) -> VirtualMotor:
        """
        Construct and register a motor from a MotorConfig.

        Useful for future API-driven dynamic registration.
        """

        motor = VirtualMotor(config=config)

        self.register_motor(motor)

        return motor

    def unregister_motor(self, motor_id: str):
        """
        Remove a registered motor.

        Running motors must be stopped before removal.
        """

        with self._registry_lock:

            motor = self.get_motor(motor_id)

            if motor.state != MotorState.STOPPED:
                raise RuntimeError(
                    f"Cannot unregister running motor: {motor_id}. "
                    "Stop the motor first."
                )

            del self.motors[motor_id]

        logger.info(
            "Motor removed: %s",
            motor_id,
        )

        return motor

    def get_motor(self, motor_id: str) -> VirtualMotor:
        """Retrieve a registered motor."""

        with self._registry_lock:

            try:
                return self.motors[motor_id]

            except KeyError:
                raise ValueError(
                    f"Motor not registered: {motor_id}"
                ) from None

    def has_motor(self, motor_id: str) -> bool:
        """Check whether a motor is registered."""

        with self._registry_lock:
            return motor_id in self.motors

    def list_motors(self) -> list[VirtualMotor]:
        """Return a snapshot of all registered motors."""

        with self._registry_lock:
            return list(self.motors.values())

    @property
    def motor_count(self) -> int:
        """Number of currently registered motors."""

        with self._registry_lock:
            return len(self.motors)

    def get_motor_status(self, motor_id: str) -> dict:
        """Return runtime status for one motor."""

        motor = self.get_motor(motor_id)

        return motor.to_dict()

    def get_runtime_status(self) -> dict:
        """Return a snapshot of the entire factory runtime."""

        with self._registry_lock:

            motor_statuses = [
                motor.to_dict()
                for motor in self.motors.values()
            ]

            running_count = sum(
                motor.state == MotorState.RUNNING
                for motor in self.motors.values()
            )

            stopped_count = sum(
                motor.state == MotorState.STOPPED
                for motor in self.motors.values()
            )

            return {
                "simulation_running": self._running,
                "motor_count": len(self.motors),
                "running_motors": running_count,
                "stopped_motors": stopped_count,
                "motors": motor_statuses,
            }

    # ==========================================================
    # MOTOR CONTROL
    # ==========================================================

    def start_motor(self, motor_id: str):
        """Start an individual registered motor."""

        with self._registry_lock:

            motor = self.get_motor(motor_id)

            motor.start()

        logger.info(
            "Motor started: %s",
            motor_id,
        )

        return motor.to_dict()

    def stop_motor(self, motor_id: str):
        """Stop an individual registered motor."""

        with self._registry_lock:

            motor = self.get_motor(motor_id)

            motor.stop()

        logger.info(
            "Motor stopped: %s",
            motor_id,
        )

        return motor.to_dict()

    def change_scenario(
        self,
        motor_id: str,
        scenario_name: str,
    ):
        """
        Change the bearing scenario of a registered motor
        during simulation.
        """

        with self._registry_lock:

            motor = self.get_motor(motor_id)

            scenario = apply_scenario(
                motor,
                scenario_name,
            )

        logger.info(
            "Scenario changed for %s: %s",
            motor_id,
            scenario.name,
        )

        return scenario

    # ==========================================================
    # MEASUREMENT GENERATION
    # ==========================================================

    def generate_motor_reading(self, motor: VirtualMotor):
        """
        Generate vibration and synthetic sensor measurements
        for one motor.
        """

        vibration = motor.generate_vibration(
            self.dataset_provider
        )

        is_faulty = (
            motor.bearing_condition != "Normal_1"
        )

        sensors = self.sensor_simulator.generate(
            motor_state=motor.state,
            is_faulty=is_faulty,
        )

        timestamp = datetime.now(timezone.utc).isoformat()

        return {
            "timestamp": timestamp,
            "motor_id": motor.motor_id,
            "motor_name": motor.name,
            "factory_id": motor.config.factory_id,
            "line_id": motor.config.line_id,
            "motor_state": motor.state.value,
            "bearing_condition": motor.bearing_condition,
            "vibration": vibration.features,
            "ground_truth": vibration.ground_truth,
            "sensors": sensors.to_dict(),
            "simulation": {
                "is_simulated": True,
                "vibration_source": "CWRU_PREPARED_CSV",
                "additional_sensor_source": "SYNTHETIC",
            },
        }

    def run_once(self) -> list[dict]:
        """
        Execute one factory cycle.

        The registry lock ensures that a motor is not removed
        while its measurement is being generated.
        """

        results = []

        with self._registry_lock:

            motors_snapshot = list(self.motors.values())

            for motor in motors_snapshot:

                if motor.state == MotorState.STOPPED:
                    continue

                try:
                    reading = self.generate_motor_reading(motor)

                    results.append(reading)

                except Exception:
                    logger.exception(
                        "Measurement generation failed for motor %s",
                        motor.motor_id,
                    )

        return results

    # ==========================================================
    # SIMULATION LOOP
    # ==========================================================

    def run(
        self,
        max_cycles: Optional[int] = None,
        on_reading: Optional[Callable[[dict], None]] = None,
    ):
        """
        Run the factory continuously.

        max_cycles=None means run until stop() is called
        or Ctrl+C is pressed.

        Motors can be registered or stopped while the
        simulation is running.

        on_reading processes every generated measurement.
        """

        if self._running:
            raise RuntimeError(
                "Factory simulation is already running."
            )

        self._running = True
        self._stop_event.clear()

        cycle = 0

        logger.info(
            "Factory simulation started with %s motors.",
            self.motor_count,
        )

        try:

            while not self._stop_event.is_set():

                cycle += 1

                readings = self.run_once()

                for reading in readings:

                    if on_reading is not None:

                        try:
                            on_reading(reading)

                        except Exception:
                            logger.exception(
                                "Reading callback failed for motor %s",
                                reading.get("motor_id"),
                            )

                    else:
                        print(reading)

                if (
                    max_cycles is not None
                    and cycle >= max_cycles
                ):
                    break

                self._stop_event.wait(
                    self.interval_seconds
                )

        finally:

            self._running = False

            logger.info(
                "Factory simulation stopped after %s cycles.",
                cycle,
            )

    def stop(self):
        """Request a graceful simulation shutdown."""

        self._stop_event.set()

    @property
    def is_running(self) -> bool:
        return self._running
