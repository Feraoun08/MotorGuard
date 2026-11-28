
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
        - runtime thread lifecycle
        - runtime status aggregation
        - lifecycle consistency checks
    """

    STOP_TIMEOUT_SECONDS = 5

    def __init__(
        self,
        on_reading: Optional[Callable[[dict], None]] = None,
    ):
        self._factories: dict[str, FactoryEngine] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._thread_errors: dict[str, Optional[str]] = {}
        self._on_reading = on_reading

        self._lock = threading.RLock()

    # ---------------------------------------------------------
    # INTERNAL RUNTIME HELPERS
    # ---------------------------------------------------------

    def _cleanup_dead_thread(
        self,
        factory_id: str,
    ) -> bool:
        """
        Remove a stale thread reference if the thread is no longer alive.

        Returns:
            True if a dead thread reference was removed.
        """

        thread = self._threads.get(factory_id)

        if thread is None:
            return False

        if thread.is_alive():
            return False

        self._threads.pop(factory_id, None)

        logger.debug(
            "Dead runtime thread cleaned up | factory_id=%s",
            factory_id,
        )

        return True

    def _run_factory(
        self,
        factory_id: str,
        engine: FactoryEngine,
    ) -> None:
        """
        Thread entry point for factory simulation.

        Keeps exceptions from silently disappearing and guarantees
        lifecycle registry cleanup when the thread exits.
        """

        current_thread = threading.current_thread()

        logger.info(
            "Factory simulation thread entered | factory_id=%s",
            factory_id,
        )

        try:
            engine.run(
                max_cycles=None,
                on_reading=self._on_reading,
            )

        except Exception as exc:
            error_message = f"{type(exc).__name__}: {exc}"

            with self._lock:
                self._thread_errors[factory_id] = error_message

            logger.exception(
                "Factory runtime crashed | factory_id=%s",
                factory_id,
            )

        finally:
            with self._lock:

                registered_thread = self._threads.get(factory_id)

                # Only remove the current thread's registration.
                # This prevents an older thread from accidentally
                # deleting a newer runtime thread registration.
                if registered_thread is current_thread:
                    self._threads.pop(factory_id, None)

            logger.info(
                "Factory simulation thread exited | factory_id=%s",
                factory_id,
            )

    def _get_thread_status(
        self,
        factory_id: str,
    ) -> dict:
        """
        Return the current thread lifecycle information.

        Must be called while holding self._lock.
        """

        thread = self._threads.get(factory_id)

        if thread is None:
            return {
                "thread_exists": False,
                "thread_alive": False,
                "thread_name": None,
            }

        return {
            "thread_exists": True,
            "thread_alive": thread.is_alive(),
            "thread_name": thread.name,
        }


    
    def _get_consistency_status(
        self,
        engine: FactoryEngine,
        thread_alive: bool,
    ) -> dict:
        """
        Reconcile factory engine, runtime thread, and motor states.

        Valid behavior:
        - Running factory + alive thread + running motors.
        - Running factory + alive thread + individually stopped motors.
        - Stopped factory + dead thread + stopped motors.

        Invalid behavior:
        - Engine running without an active runtime thread.
        - Runtime thread alive while engine is stopped.
        - Motors running while factory engine is stopped.
        """

        engine_running = engine.is_running
        motors = engine.list_motors()

        issues = []

        # -----------------------------------------------------
        # ENGINE / THREAD CONSISTENCY
        # -----------------------------------------------------

        if engine_running and not thread_alive:
            issues.append(
                "Engine is running but runtime thread is inactive"
            )

        if thread_alive and not engine_running:
            issues.append(
                "Runtime thread is active but engine is not running"
            )

        # -----------------------------------------------------
        # MOTOR / ENGINE CONSISTENCY
        # -----------------------------------------------------

        if not engine_running:

            for motor in motors:

                motor_state = getattr(motor, "state", None)

                # Support both Enum states and plain string states.
                state_value = getattr(
                    motor_state,
                    "value",
                    motor_state,
                )

                if (
                    state_value is not None
                    and str(state_value).upper() == "RUNNING"
                ):

                    motor_id = getattr(
                        motor,
                        "motor_id",
                        None,
                    )

                    if motor_id is None:
                        config = getattr(motor, "config", None)
                        motor_id = getattr(
                            config,
                            "motor_id",
                            "UNKNOWN",
                        )

                    issues.append(
                        f"Motor {motor_id} is RUNNING "
                        f"while factory engine is stopped"
                    )

        # -----------------------------------------------------
        # FINAL CONSISTENCY RESULT
        # -----------------------------------------------------

        return {
            "consistent": len(issues) == 0,
            "issues": issues,
        }




    # ---------------------------------------------------------
    # FACTORY REGISTRATION
    # ---------------------------------------------------------

    def register_factory(
        self,
        factory_id: str,
        engine: FactoryEngine,
    ) -> None:

        if not factory_id:
            raise ValueError(
                "factory_id cannot be empty"
            )

        if engine is None:
            raise ValueError(
                "Factory engine cannot be None"
            )

        with self._lock:

            if factory_id in self._factories:
                raise ValueError(
                    f"Factory already registered: {factory_id}"
                )

            self._factories[factory_id] = engine
            self._thread_errors[factory_id] = None

            logger.info(
                "Factory registered | factory_id=%s",
                factory_id,
            )

    def unregister_factory(
        self,
        factory_id: str,
    ) -> FactoryEngine:

        with self._lock:

            engine = self._factories.get(factory_id)

            if engine is None:
                raise KeyError(
                    f"Factory not found: {factory_id}"
                )

            self._cleanup_dead_thread(factory_id)

            thread = self._threads.get(factory_id)

            if thread is not None and thread.is_alive():
                raise RuntimeError(
                    "Cannot unregister a factory with an active runtime thread"
                )

            if engine.is_running:
                raise RuntimeError(
                    "Cannot unregister a running factory"
                )

            if engine.motor_count > 0:
                raise RuntimeError(
                    "Cannot unregister a factory containing motors"
                )

            self._threads.pop(factory_id, None)
            self._thread_errors.pop(factory_id, None)

            del self._factories[factory_id]

            logger.info(
                "Factory unregistered | factory_id=%s",
                factory_id,
            )

            return engine

    def get_factory(
        self,
        factory_id: str,
    ) -> FactoryEngine:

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

    def start_factory(
        self,
        factory_id: str,
    ) -> None:

        with self._lock:

            engine = self.get_factory(factory_id)

            # Remove references to previously terminated threads.
            self._cleanup_dead_thread(factory_id)

            existing_thread = self._threads.get(factory_id)

            # Prevent duplicate runtime threads.
            if (
                existing_thread is not None
                and existing_thread.is_alive()
            ):
                logger.warning(
                    "Factory already running | factory_id=%s",
                    factory_id,
                )
                return

            # Prevent a second simulation loop if the engine
            # is running outside the registered runtime thread.
            if engine.is_running:
                raise RuntimeError(
                    f"Factory engine is already running without "
                    f"a registered runtime thread: {factory_id}"
                )

            # Clear previous crash information on a new start.
            self._thread_errors[factory_id] = None

            thread = threading.Thread(
                target=self._run_factory,
                args=(factory_id, engine),
                name=f"FactoryRuntime-{factory_id}",
                daemon=True,
            )

            self._threads[factory_id] = thread

            try:
                thread.start()

            except Exception:
                self._threads.pop(factory_id, None)

                logger.exception(
                    "Failed to start factory runtime thread | factory_id=%s",
                    factory_id,
                )

                raise

            logger.info(
                "Factory runtime started | factory_id=%s thread=%s",
                factory_id,
                thread.name,
            )

    def stop_factory(
        self,
        factory_id: str,
    ) -> None:

        with self._lock:

            engine = self.get_factory(factory_id)

            thread = self._threads.get(factory_id)

            # Request engine shutdown.
            engine.stop()

        # Joining outside the manager lock avoids blocking
        # unrelated runtime operations while the thread exits.
        if thread is not None and thread.is_alive():

            thread.join(
                timeout=self.STOP_TIMEOUT_SECONDS
            )

        # Reconcile state after shutdown.
        with self._lock:

            self._cleanup_dead_thread(factory_id)

            remaining_thread = self._threads.get(factory_id)

            if (
                remaining_thread is not None
                and remaining_thread.is_alive()
            ):
                raise RuntimeError(
                    f"Factory runtime did not stop within "
                    f"{self.STOP_TIMEOUT_SECONDS} seconds: "
                    f"{factory_id}"
                )

            if engine.is_running:
                raise RuntimeError(
                    f"Factory engine still reports running "
                    f"after stop request: {factory_id}"
                )

        logger.info(
            "Factory runtime stopped | factory_id=%s",
            factory_id,
        )

    # ---------------------------------------------------------
    # FACTORY STATUS
    # ---------------------------------------------------------

    def get_factory_status(
        self,
        factory_id: str,
    ) -> dict:

        with self._lock:

            engine = self.get_factory(factory_id)

            self._cleanup_dead_thread(factory_id)

            thread_status = self._get_thread_status(
                factory_id
            )

            consistency = self._get_consistency_status(
                engine,
                thread_status["thread_alive"],
            )

            return {
                "factory_id": factory_id,
                "runtime_active": thread_status["thread_alive"],
                "engine_running": engine.is_running,
                "motor_count": engine.motor_count,
                "motors": [
    motor.to_dict()
    for motor in engine.list_motors()
],
                "thread": thread_status,
                "consistency": consistency,
                "last_runtime_error": self._thread_errors.get(
                    factory_id
                ),
            }

    # ---------------------------------------------------------
    # GLOBAL RUNTIME STATUS
    # ---------------------------------------------------------

    def get_runtime_status(self) -> dict:

        with self._lock:

            factories = {}

            total_motors = 0
            active_factories = 0
            inconsistent_factories = 0

            for factory_id, engine in self._factories.items():

                self._cleanup_dead_thread(factory_id)

                thread_status = self._get_thread_status(
                    factory_id
                )

                consistency = self._get_consistency_status(
                    engine,
                    thread_status["thread_alive"],
                )

                if thread_status["thread_alive"]:
                    active_factories += 1

                if not consistency["consistent"]:
                    inconsistent_factories += 1

                total_motors += engine.motor_count

                factories[factory_id] = {
                    "runtime_active": thread_status["thread_alive"],
                    "engine_running": engine.is_running,
                    "motor_count": engine.motor_count,
                    "motors": [
    motor.to_dict()
    for motor in engine.list_motors()
],
                    "thread": thread_status,
                    "consistency": consistency,
                    "last_runtime_error": self._thread_errors.get(
                        factory_id
                    ),
                }

            return {
                "factory_count": len(self._factories),
                "motor_count": total_motors,
                "active_factory_count": active_factories,
                "inconsistent_factory_count": inconsistent_factories,
                "runtime_consistent": (
                    inconsistent_factories == 0
                ),
                "factories": factories,
            }
