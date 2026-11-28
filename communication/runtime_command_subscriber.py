
import json
import logging
import threading
from typing import Any

import paho.mqtt.client as mqtt

from communication.mqtt_config import MQTTConfig
from communication.runtime_topics import (
    RUNTIME_COMMAND_TOPIC,
    RUNTIME_STATUS_TOPIC,
    runtime_response_topic,
)
from simulator.runtime_commands import RuntimeCommandInterface

logger = logging.getLogger("motorguard.mqtt.runtime_commands")


class RuntimeCommandSubscriber:

    def __init__(
        self,
        config: MQTTConfig,
        command_interface: RuntimeCommandInterface,
    ):
        self.config = config
        self.command_interface = command_interface

        self.connected_event = threading.Event()
        self.shutdown_event = threading.Event()

        self._connected = False
        self._loop_started = False

        self.received_count = 0
        self.executed_count = 0
        self.failed_count = 0

        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"{config.client_id}_runtime_commands",
            protocol=mqtt.MQTTv311,
            clean_session=True,
        )

        if config.username:
            self.client.username_pw_set(
                config.username,
                config.password,
            )

        self.client.reconnect_delay_set(
            min_delay=config.reconnect_min_delay,
            max_delay=config.reconnect_max_delay,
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
                "Runtime MQTT connection rejected: %s",
                reason_code,
            )
            return

        self._connected = True
        self.connected_event.set()

        logger.info(
            "Runtime command subscriber connected to %s:%s",
            self.config.host,
            self.config.port,
        )

        result, mid = client.subscribe(
            RUNTIME_COMMAND_TOPIC,
            qos=self.config.qos,
        )

        if result != mqtt.MQTT_ERR_SUCCESS:
            logger.error(
                "Runtime command subscription failed | rc=%s",
                result,
            )
            return

        self._publish_status("ONLINE")

        logger.info(
            "Subscribed to runtime commands | topic=%s",
            RUNTIME_COMMAND_TOPIC,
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
                "Runtime MQTT disconnected | reason=%s",
                reason_code,
            )

    # ---------------------------------------------------------
    # STATUS
    # ---------------------------------------------------------

    def _publish_status(self, status: str):

        if not self._connected:
            return

        payload = {
            "status": status,
            "client_id": self.client.client_id.decode()
            if isinstance(self.client.client_id, bytes)
            else str(self.client.client_id),
        }

        try:
            self.client.publish(
                RUNTIME_STATUS_TOPIC,
                json.dumps(payload),
                qos=self.config.qos,
                retain=True,
            )
        except Exception:
            logger.exception("Failed to publish runtime status")

    # ---------------------------------------------------------
    # COMMAND HANDLING
    # ---------------------------------------------------------

    def _on_message(
        self,
        client,
        userdata,
        message,
    ):

        self.received_count += 1

        try:
            command_data = json.loads(
                message.payload.decode("utf-8")
            )

            if not isinstance(command_data, dict):
                raise ValueError(
                    "Command payload must be a JSON object"
                )

            request_id = command_data.get("request_id")
            command = command_data.get("command")
            payload = command_data.get("payload", {})

            if not isinstance(request_id, str) or not request_id:
                raise ValueError("Missing request_id")

            if not isinstance(command, str) or not command:
                raise ValueError("Missing command")

            if not isinstance(payload, dict):
                raise ValueError("Command payload must be an object")

            result = self.command_interface.execute(
                command=command,
                payload=payload,
            )

            response = {
                "request_id": request_id,
                **result,
            }

            if result.get("success"):
                self.executed_count += 1
            else:
                self.failed_count += 1

        except Exception as exc:

            self.failed_count += 1

            logger.exception(
                "Runtime command processing failed"
            )

            request_id = None

            try:
                request_id = command_data.get("request_id")
            except Exception:
                pass

            response = {
                "request_id": request_id,
                "success": False,
                "error": str(exc),
            }

        # Malformed messages without a valid request ID cannot
        # have a valid response topic.
        if not isinstance(response.get("request_id"), str):
            logger.error(
                "Runtime command rejected without valid request ID"
            )
            return

        try:

            topic = runtime_response_topic(
                response["request_id"]
            )

            publish_result = client.publish(
                topic=topic,
                payload=json.dumps(response),
                qos=self.config.qos,
                retain=False,
            )

            if publish_result.rc != mqtt.MQTT_ERR_SUCCESS:
                logger.error(
                    "Runtime response publishing failed | request=%s",
                    response["request_id"],
                )

        except Exception:

            logger.exception(
                "Runtime response could not be published"
            )

    # ---------------------------------------------------------
    # START / STOP
    # ---------------------------------------------------------

    def connect(self) -> bool:

        if self._connected:
            return True

        self.shutdown_event.clear()
        self.connected_event.clear()

        try:

            self.client.connect(
                host=self.config.host,
                port=self.config.port,
                keepalive=self.config.keepalive,
            )

            self.client.loop_start()
            self._loop_started = True

            return self.connected_event.wait(
                timeout=self.config.connect_timeout
            )

        except Exception:

            logger.exception(
                "Runtime command MQTT connection failed"
            )

            self.disconnect()
            return False

    def disconnect(self):

        self.shutdown_event.set()

        if self._connected:
            self._publish_status("OFFLINE")
            self.client.disconnect()

        if self._loop_started:
            self.client.loop_stop()
            self._loop_started = False

        self._connected = False
        self.connected_event.clear()

    # ---------------------------------------------------------
    # STATISTICS
    # ---------------------------------------------------------

    def get_statistics(self) -> dict:

        return {
            "connected": self._connected,
            "received": self.received_count,
            "executed": self.executed_count,
            "failed": self.failed_count,
        }

    @property
    def is_connected(self) -> bool:
        return self._connected
