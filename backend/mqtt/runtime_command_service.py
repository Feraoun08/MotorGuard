
import json
import logging
import threading
import uuid
from dataclasses import dataclass
from typing import Any

import paho.mqtt.client as mqtt

from backend.config import BackendConfig
from communication.runtime_topics import (
    RUNTIME_COMMAND_TOPIC,
    RUNTIME_RESPONSE_PREFIX,
)

logger = logging.getLogger("motorguard.backend.runtime_commands")


@dataclass
class PendingCommand:
    event: threading.Event
    response: dict | None = None


class RuntimeCommandService:

    RESPONSE_SUBSCRIPTION = (
        f"{RUNTIME_RESPONSE_PREFIX}/+"
    )

    def __init__(
        self,
        config: BackendConfig,
        response_timeout: float = 10.0,
    ):

        if response_timeout <= 0:
            raise ValueError(
                "response_timeout must be positive"
            )

        self.config = config
        self.response_timeout = response_timeout

        self.connected_event = threading.Event()
        self.shutdown_event = threading.Event()

        self._lock = threading.RLock()
        self._pending: dict[str, PendingCommand] = {}

        self._connected = False
        self._loop_started = False

        self.sent_count = 0
        self.response_count = 0
        self.timeout_count = 0
        self.failed_count = 0

        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"{config.mqtt_client_id}_runtime_commands",
            protocol=mqtt.MQTTv311,
            clean_session=True,
        )

        if config.mqtt_username:
            self.client.username_pw_set(
                config.mqtt_username,
                config.mqtt_password,
            )

        self.client.reconnect_delay_set(
            min_delay=1,
            max_delay=30,
        )

        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    # ---------------------------------------------------------
    # CONNECTION
    # ---------------------------------------------------------

    def _on_connect(
        self,
        client,
        userdata,
        connect_flags,
        reason_code,
        properties,
    ):

        if reason_code != 0:

            self._connected = False
            self.connected_event.clear()

            logger.error(
                "Runtime command connection rejected: %s",
                reason_code,
            )

            return

        self._connected = True
        self.connected_event.set()

        logger.info(
            "Backend runtime command service connected to MQTT"
        )

        result, mid = client.subscribe(
            self.RESPONSE_SUBSCRIPTION,
            qos=self.config.mqtt_qos,
        )

        if result != mqtt.MQTT_ERR_SUCCESS:

            logger.error(
                "Runtime response subscription failed | rc=%s",
                result,
            )

    def _on_disconnect(
        self,
        client,
        userdata,
        disconnect_flags,
        reason_code,
        properties,
    ):

        self._connected = False
        self.connected_event.clear()

        if not self.shutdown_event.is_set():

            logger.warning(
                "Runtime command service disconnected | reason=%s",
                reason_code,
            )

    # ---------------------------------------------------------
    # RESPONSE HANDLING
    # ---------------------------------------------------------

    def _on_message(
        self,
        client,
        userdata,
        message,
    ):

        try:

            response = json.loads(
                message.payload.decode("utf-8")
            )

            if not isinstance(response, dict):
                raise ValueError(
                    "Runtime response must be an object"
                )

            request_id = response.get("request_id")

            if not isinstance(request_id, str):
                raise ValueError(
                    "Runtime response missing request_id"
                )

        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):

            logger.warning(
                "Invalid runtime response | topic=%s",
                message.topic,
            )

            return

        with self._lock:

            pending = self._pending.get(request_id)

            if pending is None:

                logger.debug(
                    "Response received for unknown/expired request | request=%s",
                    request_id,
                )

                return

            pending.response = response
            pending.event.set()

            self.response_count += 1

    # ---------------------------------------------------------
    # COMMAND EXECUTION
    # ---------------------------------------------------------

    def execute(
        self,
        command: str,
        payload: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict:

        if not isinstance(command, str) or not command.strip():

            raise ValueError(
                "Command must be a non-empty string"
            )

        if payload is None:
            payload = {}

        if not isinstance(payload, dict):

            raise TypeError(
                "Command payload must be a dictionary"
            )

        if not self._connected:

            raise RuntimeError(
                "Runtime command service is not connected to MQTT"
            )

        wait_timeout = (
            self.response_timeout
            if timeout is None
            else timeout
        )

        if wait_timeout <= 0:

            raise ValueError(
                "Command timeout must be positive"
            )

        request_id = uuid.uuid4().hex

        pending = PendingCommand(
            event=threading.Event()
        )

        with self._lock:
            self._pending[request_id] = pending

        command_data = {
            "request_id": request_id,
            "command": command.strip().upper(),
            "payload": payload,
        }

        try:

            result = self.client.publish(
                topic=RUNTIME_COMMAND_TOPIC,
                payload=json.dumps(command_data),
                qos=self.config.mqtt_qos,
                retain=False,
            )

            if result.rc != mqtt.MQTT_ERR_SUCCESS:

                raise RuntimeError(
                    f"MQTT publish failed: {result.rc}"
                )

            self.sent_count += 1

            if not pending.event.wait(wait_timeout):

                self.timeout_count += 1

                return {
                    "success": False,
                    "request_id": request_id,
                    "command": command.strip().upper(),
                    "error": (
                        "Simulator did not respond before timeout"
                    ),
                }

            response = pending.response

            if response is None:

                return {
                    "success": False,
                    "request_id": request_id,
                    "command": command.strip().upper(),
                    "error": "Empty runtime response",
                }

            return response

        except Exception:

            self.failed_count += 1

            logger.exception(
                "Runtime command execution failed | command=%s",
                command,
            )

            raise

        finally:

            with self._lock:
                self._pending.pop(request_id, None)

    # ---------------------------------------------------------
    # CONNECTION LIFECYCLE
    # ---------------------------------------------------------

    def connect(self) -> bool:

        if self._connected:
            return True

        self.shutdown_event.clear()
        self.connected_event.clear()

        try:

            self.client.connect(
                host=self.config.mqtt_host,
                port=self.config.mqtt_port,
                keepalive=self.config.mqtt_keepalive,
            )

            self.client.loop_start()
            self._loop_started = True

            return self.connected_event.wait(
                timeout=10
            )

        except Exception:

            logger.exception(
                "Backend runtime command service connection failed"
            )

            self.disconnect()
            return False

    def disconnect(self):

        self.shutdown_event.set()

        if self._connected:
            self.client.disconnect()

        if self._loop_started:
            self.client.loop_stop()
            self._loop_started = False

        self._connected = False
        self.connected_event.clear()

        # Wake pending requests so callers do not wait for full timeout.
        with self._lock:

            for pending in self._pending.values():

                pending.response = {
                    "success": False,
                    "error": "Runtime command service disconnected",
                }

                pending.event.set()

    # ---------------------------------------------------------
    # STATUS
    # ---------------------------------------------------------

    def get_statistics(self) -> dict:

        return {
            "connected": self._connected,
            "sent": self.sent_count,
            "responses": self.response_count,
            "timeouts": self.timeout_count,
            "failures": self.failed_count,
            "pending": len(self._pending),
        }

    @property
    def is_connected(self) -> bool:
        return self._connected
