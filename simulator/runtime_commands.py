
import logging
from typing import Any

from simulator.runtime_manager import FactoryRuntimeManager

logger = logging.getLogger("motorguard.simulator.runtime_commands")


class RuntimeCommandInterface:
    """
    Validates and executes simulator runtime commands.

    This layer does not communicate over MQTT or HTTP yet.
    It is the internal command handler that those transports
    will call later.
    """

    SUPPORTED_COMMANDS = {
        "START_FACTORY",
        "STOP_FACTORY",
        "REGISTER_MOTOR",
        "UNREGISTER_MOTOR",
        "START_MOTOR",
        "STOP_MOTOR",
        "GET_FACTORY_STATUS",
        "GET_RUNTIME_STATUS",
    }

    def __init__(self, runtime_manager: FactoryRuntimeManager):
        self.runtime_manager = runtime_manager

    @staticmethod
    def _required(
        payload: dict[str, Any],
        field: str,
    ) -> Any:

        value = payload.get(field)

        if value is None or value == "":
            raise ValueError(
                f"Missing required field: {field}"
            )

        return value

    def execute(
        self,
        command: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:

        payload = payload or {}

        if not isinstance(payload, dict):
            raise ValueError("Command payload must be a dictionary")

        command = command.upper().strip()

        if command not in self.SUPPORTED_COMMANDS:
            raise ValueError(
                f"Unsupported runtime command: {command}"
            )

        try:

            result = self._dispatch(command, payload)

            return {
                "success": True,
                "command": command,
                "result": result,
            }

        except (ValueError, KeyError, RuntimeError, TypeError) as exc:

            logger.warning(
                "Runtime command rejected | command=%s error=%s",
                command,
                exc,
            )

            return {
                "success": False,
                "command": command,
                "error": str(exc),
            }

    def _dispatch(
        self,
        command: str,
        payload: dict[str, Any],
    ) -> Any:

        if command == "START_FACTORY":

            factory_id = self._required(
                payload,
                "factory_id",
            )

            self.runtime_manager.start_factory(factory_id)

            return self.runtime_manager.get_factory_status(
                factory_id
            )

        if command == "STOP_FACTORY":

            factory_id = self._required(
                payload,
                "factory_id",
            )

            self.runtime_manager.stop_factory(factory_id)

            return self.runtime_manager.get_factory_status(
                factory_id
            )

        if command == "START_MOTOR":

            factory_id = self._required(
                payload,
                "factory_id",
            )

            motor_id = self._required(
                payload,
                "motor_id",
            )

            return self.runtime_manager.start_motor(
                factory_id,
                motor_id,
            )

        if command == "STOP_MOTOR":

            factory_id = self._required(
                payload,
                "factory_id",
            )

            motor_id = self._required(
                payload,
                "motor_id",
            )

            return self.runtime_manager.stop_motor(
                factory_id,
                motor_id,
            )

        if command == "UNREGISTER_MOTOR":

            factory_id = self._required(
                payload,
                "factory_id",
            )

            motor_id = self._required(
                payload,
                "motor_id",
            )

            return self.runtime_manager.unregister_motor(
                factory_id,
                motor_id,
            )

        if command == "REGISTER_MOTOR":

            raise ValueError(
                "REGISTER_MOTOR requires an asset configuration. "
                "Use AssetSynchronizer to register motors."
            )

        if command == "GET_FACTORY_STATUS":

            factory_id = self._required(
                payload,
                "factory_id",
            )

            return self.runtime_manager.get_factory_status(
                factory_id
            )

        if command == "GET_RUNTIME_STATUS":

            return self.runtime_manager.get_runtime_status()

        raise ValueError(
            f"Command not implemented: {command}"
        )
