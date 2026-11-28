
import logging
import threading
from typing import Callable, Optional

from simulator.factory import FactoryEngine
from simulator.motor import VirtualMotor

logger = logging.getLogger("motorguard.simulator.runtime_manager")


class FactoryRuntimeManager:
    """
    Central runtime manager for factories and their motors.

    FactoryEngine remains responsible for:
        - telemetry generation
        - motor iteration
        - simulation cycles

    FactoryRuntimeManager is responsible for:
        - factory runtime registration
        - motor registration/removal
        - motor lifecycle control
        - runtime status aggregation
    """

    def __init__(
        self,
        on_reading: Optional[Callable[[dict], None]] = None,
    ):
        self._factories: dict[str, FactoryEngine] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._on_reading = on_reading

        self._lock = threading.RLock()

    # ---------------------------------------------------------
    # FACTORY REGISTRATION
    # ---------------------------------------------------------

    def register_factory(
        self,
        factory_id: str,
        engine: FactoryEngine,
    ) -> None:

        if not factory_id:
            raise ValueError("factory_id cannot be empty")

        with self._lock:

            if factory_id in self._factories:
                raise ValueError(
                    f"Factory already registered: {factory_id}"
                )

            self._factories[factory_id] = engine

            logger.info(
                "Factory registered | factory_id=%s",
                factory_id,
            )

    def unregister_factory(self, factory_id: str) -> FactoryEngine:

        with self._lock:

            engine = self._factories.get(factory_id)

            if engine is None:
                raise KeyError(
                    f"Factory not found: {factory_id}"
                )

            if engine.is_running:
                raise RuntimeError(
                    "Cannot unregister a running factory"
                )

            if engine.motor_count > 0:
                raise RuntimeError(
                    "Cannot unregister a factory containing motors"
                )

            del self._factories[factory_id]

            logger.info(
                "Factory unregistered | factory_id=%s",
                factory_id,
            )

            return engine

    def get_factory(self, factory_id: str) -> FactoryEngine:

        with self._lock:

            engine = self._factories.get(factory_id)

            if engine is None:
                raise KeyError(
                    f"Factory not found: {factory_id}"
                )

            return engine

    def list_factories(self) -> list[str]:

        with self._lock:
            return list(self._factories.keys())

    # ---------------------------------------------------------
    # MOTOR REGISTRATION
    # ---------------------------------------------------------

    def register_motor(
        self,
        factory_id: str,
        motor: VirtualMotor,
    ) -> dict:

        with self._lock:

            engine = self.get_factory(factory_id)

            if motor.config.factory_id != factory_id:
                raise ValueError(
                    f"Motor factory mismatch: "
                    f"{motor.config.factory_id} != {factory_id}"
                )

            engine.register_motor(motor)

            logger.info(
                "Motor registered | factory=%s motor=%s",
                factory_id,
                motor.motor_id,
            )

            return motor.to_dict()

    def unregister_motor(
        self,
        factory_id: str,
        motor_id: str,
    ) -> dict:

        with self._lock:

            engine = self.get_factory(factory_id)

            motor = engine.get_motor(motor_id)

            if motor is None:
                raise KeyError(
                    f"Motor not found: {motor_id}"
                )

            removed = engine.unregister_motor(motor_id)

            logger.info(
                "Motor removed | factory=%s motor=%s",
                factory_id,
                motor_id,
            )

            return removed.to_dict()

    # ---------------------------------------------------------
    # MOTOR LIFECYCLE
    # ---------------------------------------------------------

    def start_motor(
        self,
        factory_id: str,
        motor_id: str,
    ) -> dict:

        with self._lock:

            engine = self.get_factory(factory_id)

            return engine.start_motor(motor_id)

    def stop_motor(
        self,
        factory_id: str,
        motor_id: str,
    ) -> dict:

        with self._lock:

            engine = self.get_factory(factory_id)

            return engine.stop_motor(motor_id)

    # ---------------------------------------------------------
    # FACTORY SIMULATION LIFECYCLE
    # ---------------------------------------------------------

    def start_factory(self, factory_id: str) -> None:

        with self._lock:

            engine = self.get_factory(factory_id)

            existing_thread = self._threads.get(factory_id)

            if (
                existing_thread is not None
                and existing_thread.is_alive()
            ):
                logger.warning(
                    "Factory already running | factory_id=%s",
                    factory_id,
                )
                return

            thread = threading.Thread(
                target=engine.run,
                kwargs={
                    "max_cycles": None,
                    "on_reading": self._on_reading,
                },
                name=f"FactoryRuntime-{factory_id}",
                daemon=True,
            )

            self._threads[factory_id] = thread

            thread.start()

            logger.info(
                "Factory runtime started | factory_id=%s",
                factory_id,
            )

    def stop_factory(self, factory_id: str) -> None:

        with self._lock:

            engine = self.get_factory(factory_id)

            engine.stop()

            thread = self._threads.get(factory_id)

        if thread is not None and thread.is_alive():
            thread.join(timeout=5)

        logger.info(
            "Factory runtime stopped | factory_id=%s",
            factory_id,
        )

    # ---------------------------------------------------------
    # STATUS
    # ---------------------------------------------------------

    def get_factory_status(
        self,
        factory_id: str,
    ) -> dict:

        with self._lock:

            engine = self.get_factory(factory_id)

            thread = self._threads.get(factory_id)

            thread_alive = (
                thread is not None
                and thread.is_alive()
            )

            return {
                "factory_id": factory_id,
                "runtime_active": thread_alive,
                "engine_running": engine.is_running,
                "motor_count": engine.motor_count,
                "motors": engine.list_motors(),
            }

    def get_runtime_status(self) -> dict:

        with self._lock:

            factories = {}

            for factory_id, engine in self._factories.items():

                thread = self._threads.get(factory_id)

                factories[factory_id] = {
                    "runtime_active": (
                        thread is not None
                        and thread.is_alive()
                    ),
                    "engine_running": engine.is_running,
                    "motor_count": engine.motor_count,
                    "motors": engine.list_motors(),
                }

            total_motors = sum(
                engine.motor_count
                for engine in self._factories.values()
            )

            active_factories = sum(
                1
                for thread in self._threads.values()
                if thread.is_alive()
            )

            return {
                "factory_count": len(self._factories),
                "motor_count": total_motors,
                "active_factory_count": active_factories,
                "factories": factories,
            }
