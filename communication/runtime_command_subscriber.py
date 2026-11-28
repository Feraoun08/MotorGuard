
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
    """
    MQTT subscriber responsible for receiving runtime commands
    and forwarding them to RuntimeCommandInterface.

    MQTT flow:
        Backend
            |
            | publish command
            v
        motorguard/runtime/commands
            |
            v
        RuntimeCommandSubscriber
            |
            v
        RuntimeCommandInterface
            |
            v
        FactoryRuntimeManager
            |
            | execute command
            v
        MQTT response topic:
        motorguard/runtime/responses/{request_id}
    """

    def __init__(
        self,
        config: MQTTConfig,
        command_interface: RuntimeCommandInterface,
    ):
        self.config = config
        self.command_interface = command_interface

        self.connected_event = threading.Event()
        self.subscribed_event = threading.Event()
        self.shutdown_event = threading.Event()

        self._connected = False
        self._subscribed = False
        self._loop_started = False

        self.received_count = 0
        self.executed_count = 0
        self.failed_count = 0

        self._runtime_client_id = (
            f"{config.client_id}_runtime_commands"
        )

        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=self._runtime_client_id,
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

        # MQTT callbacks
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_subscribe = self._on_subscribe
        self.client.on_message = self._on_message

    # =========================================================
    # CONNECTION CALLBACKS
    # =========================================================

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
            self._subscribed = False

            self.connected_event.clear()
            self.subscribed_event.clear()

            logger.error(
                "Runtime MQTT connection rejected | reason=%s",
                reason_code,
            )
            return

        self._connected = True
        self._subscribed = False

        self.connected_event.set()
        self.subscribed_event.clear()

        logger.info(
            "Runtime command subscriber connected | host=%s | port=%s",
            self.config.host,
            self.config.port,
        )

        result, message_id = client.subscribe(
            RUNTIME_COMMAND_TOPIC,
            qos=self.config.qos,
        )

        if result != mqtt.MQTT_ERR_SUCCESS:
            logger.error(
                "Runtime command subscription request failed | rc=%s",
                result,
            )
            return

        logger.info(
            "Runtime subscription requested | topic=%s | mid=%s",
            RUNTIME_COMMAND_TOPIC,
            message_id,
        )

    def _on_subscribe(
        self,
        client,
        userdata,
        message_id,
        reason_codes,
        properties,
    ):
        try:
            subscription_failed = any(
                getattr(reason_code, "is_failure", False)
                for reason_code in reason_codes
            )

            if subscription_failed:
                logger.error(
                    "Runtime command subscription rejected | "
                    "reason_codes=%s",
                    reason_codes,
                )
                self._subscribed = False
                self.subscribed_event.clear()
                return

            self._subscribed = True
            self.subscribed_event.set()

            logger.info(
                "Runtime command subscription confirmed | topic=%s",
                RUNTIME_COMMAND_TOPIC,
            )

            self._publish_status("ONLINE")

        except Exception:
            logger.exception(
                "Error processing runtime subscription acknowledgement"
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
        self._subscribed = False

        self.connected_event.clear()
        self.subscribed_event.clear()

        if not self.shutdown_event.is_set():
            logger.warning(
                "Runtime MQTT disconnected | reason=%s",
                reason_code,
            )

    # =========================================================
    # STATUS
    # =========================================================

    def _publish_status(self, status: str) -> None:
        if not self.client.is_connected():
            logger.warning(
                "Cannot publish runtime status; MQTT is disconnected"
            )
            return

        payload = {
            "status": status,
            "client_id": self._runtime_client_id,
        }

        try:
            result = self.client.publish(
                topic=RUNTIME_STATUS_TOPIC,
                payload=json.dumps(payload),
                qos=self.config.qos,
                retain=True,
            )

            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                logger.error(
                    "Runtime status publishing failed | "
                    "status=%s | rc=%s",
                    status,
                    result.rc,
                )
                return

            logger.info(
                "Runtime status published | status=%s | client_id=%s",
                status,
                self._runtime_client_id,
            )

        except Exception:
            logger.exception(
                "Failed to publish runtime status | status=%s",
                status,
            )

    # =========================================================
    # COMMAND HANDLING
    # =========================================================

    def _on_message(
        self,
        client,
        userdata,
        message,
    ):
        self.received_count += 1

        request_id = None
        command = None

        try:
            command_data = json.loads(
                message.payload.decode("utf-8")
            )

            if not isinstance(command_data, dict):
                raise ValueError(
                    "Command message must contain a JSON object"
                )

            request_id = command_data.get("request_id")
            command = command_data.get("command")
            payload = command_data.get("payload", {})

            if not isinstance(request_id, str) or not request_id.strip():
                raise ValueError("Missing or invalid request_id")

            if not isinstance(command, str) or not command.strip():
                raise ValueError("Missing or invalid command")

            if not isinstance(payload, dict):
                raise ValueError(
                    "Command payload must be a JSON object"
                )

            logger.info(
                "Runtime command received | command=%s | request_id=%s",
                command,
                request_id,
            )

            # Execute the command through the command interface.
            result = self.command_interface.execute(
                command=command,
                payload=payload,
            )

            if not isinstance(result, dict):
                raise TypeError(
                    "RuntimeCommandInterface.execute must return a dict"
                )

            response = {
                "request_id": request_id,
                "command": command,
                **result,
            }

            if result.get("success", False):
                self.executed_count += 1

                logger.info(
                    "Runtime command executed successfully | "
                    "command=%s | request_id=%s",
                    command,
                    request_id,
                )
            else:
                self.failed_count += 1

                logger.warning(
                    "Runtime command failed | command=%s | "
                    "request_id=%s | result=%s",
                    command,
                    request_id,
                    result,
                )

        except Exception as exc:
            self.failed_count += 1

            logger.exception(
                "Runtime command processing failed | topic=%s",
                message.topic,
            )

            response = {
                "request_id": request_id,
                "command": command,
                "success": False,
                "error": str(exc),
            }

        # If no valid request ID exists, we cannot construct
        # a correlated response topic.
        if not isinstance(response.get("request_id"), str):
            logger.error(
                "Runtime command response skipped: "
                "invalid request ID",
            )
            return

        self._publish_response(response)

    # =========================================================
    # RESPONSE PUBLISHING
    # =========================================================

    @staticmethod
    def _json_safe(value):
        """
        Convert runtime command results into JSON-serializable data.

        Prevent Python objects such as VirtualMotor instances from
        breaking MQTT response serialization.
        """

        if value is None or isinstance(value, (str, int, float, bool)):
            return value

        if isinstance(value, dict):
            return {
                str(key): RuntimeCommandSubscriber._json_safe(item)
                for key, item in value.items()
            }

        if isinstance(value, (list, tuple, set)):
            return [
                RuntimeCommandSubscriber._json_safe(item)
                for item in value
            ]

        # Objects that cannot be serialized directly (e.g. VirtualMotor).
        # Return a safe descriptive representation instead of crashing.
        return {
            "type": type(value).__name__,
            "repr": repr(value),
        }

    
    def _publish_response(
        self,
        response: dict[str, Any],
    ) -> None:
        request_id = response.get("request_id")

        if not isinstance(request_id, str) or not request_id:
            logger.error(
                "Cannot publish runtime response without request ID"
            )
            return

        try:
            topic = runtime_response_topic(request_id)

            # Convert nested Python objects to JSON-safe values.
            safe_response = self._json_safe(response)

            result = self.client.publish(
                topic=topic,
                payload=json.dumps(safe_response),
                qos=self.config.qos,
                retain=False,
            )

            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                logger.error(
                    "Runtime response publish failed | "
                    "request_id=%s | rc=%s",
                    request_id,
                    result.rc,
                )
                return

            logger.info(
                "Runtime response published | topic=%s | request_id=%s",
                topic,
                request_id,
            )

        except Exception:
            logger.exception(
                "Runtime response publishing exception | request_id=%s",
                request_id,
            )

    # =========================================================
    # START / STOP
    # =========================================================

    def connect(self) -> bool:
        if self._connected and self._subscribed:
            return True

        self.shutdown_event.clear()
        self.connected_event.clear()
        self.subscribed_event.clear()

        self._connected = False
        self._subscribed = False

        try:
            logger.info(
                "Connecting runtime command subscriber | "
                "host=%s | port=%s",
                self.config.host,
                self.config.port,
            )

            self.client.connect(
                host=self.config.host,
                port=self.config.port,
                keepalive=self.config.keepalive,
            )

            self.client.loop_start()
            self._loop_started = True

            # Wait for MQTT connection.
            if not self.connected_event.wait(
                timeout=self.config.connect_timeout
            ):
                logger.error(
                    "Runtime MQTT connection timed out"
                )
                self.disconnect()
                return False

            # Wait for SUBACK. This is important because a connection
            # alone does not mean the command topic is ready.
            if not self.subscribed_event.wait(
                timeout=self.config.connect_timeout
            ):
                logger.error(
                    "Runtime MQTT subscription timed out | topic=%s",
                    RUNTIME_COMMAND_TOPIC,
                )
                self.disconnect()
                return False

            logger.info(
                "Runtime command subscriber is READY"
            )

            return True

        except Exception:
            logger.exception(
                "Runtime command subscriber connection failed"
            )

            self.disconnect()
            return False

    def disconnect(self):
        self.shutdown_event.set()

        try:
            if self._connected:
                self._publish_status("OFFLINE")
                self.client.disconnect()

        except Exception:
            logger.exception(
                "Error while disconnecting runtime MQTT client"
            )

        finally:
            if self._loop_started:
                self.client.loop_stop()
                self._loop_started = False

            self._connected = False
            self._subscribed = False

            self.connected_event.clear()
            self.subscribed_event.clear()

            logger.info(
                "Runtime command subscriber disconnected"
            )

    # =========================================================
    # STATISTICS
    # =========================================================

    def get_statistics(self) -> dict:
        return {
            "connected": self._connected,
            "subscribed": self._subscribed,
            "received": self.received_count,
            "executed": self.executed_count,
            "failed": self.failed_count,
        }

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def is_ready(self) -> bool:
        return self._connected and self._subscribed
