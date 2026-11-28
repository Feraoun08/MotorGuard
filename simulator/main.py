
import logging

from simulator.telemetry import serialize_telemetry
from simulator.dataset_provider import DatasetProvider
from simulator.factory import FactoryEngine
from simulator.motor import MotorConfig, VirtualMotor
from simulator.sensors import SensorSimulator
from simulator.config import SamplingMode

from simulator.runtime_manager import FactoryRuntimeManager
from simulator.runtime_commands import RuntimeCommandInterface

from communication.mqtt_config import MQTTConfig
from communication.mqtt_publisher import MQTTPublisher
from communication.mqtt_factory_adapter import MQTTFactoryAdapter
from communication.runtime_command_subscriber import RuntimeCommandSubscriber


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger("motor_guard.main")


FACTORY_ID = "FACTORY_01"
TELEMETRY_INTERVAL = 2.0


def display_reading(reading: dict):
    """Display telemetry locally when MQTT is unavailable."""

    print("\n" + "=" * 70)
    print("MOTORGARD - LOCAL TELEMETRY")
    print("=" * 70)
    print(serialize_telemetry(reading))


def main():

    
    # 1. INITIALIZE SIMULATOR COMPONENTS
    

    dataset_provider = DatasetProvider(random_seed=42)

    sensor_simulator = SensorSimulator(random_seed=42)

    factory = FactoryEngine(
        dataset_provider=dataset_provider,
        sensor_simulator=sensor_simulator,
        interval_seconds=TELEMETRY_INTERVAL,
    )

    
    # 2. CREATE MOTORS
    

    motor_1 = VirtualMotor(
        config=MotorConfig(
            motor_id="MOTOR_001",
            name="Conveyor Motor",
            bearing_condition="Normal_1",
            factory_id=FACTORY_ID,
            line_id="LINE_01",
            sampling_mode=SamplingMode.RANDOM,
        )
    )

    motor_2 = VirtualMotor(
        config=MotorConfig(
            motor_id="MOTOR_002",
            name="Pump Motor",
            bearing_condition="Ball_007_1",
            factory_id=FACTORY_ID,
            line_id="LINE_01",
            sampling_mode=SamplingMode.RANDOM,
        )
    )

    motor_3 = VirtualMotor(
        config=MotorConfig(
            motor_id="MOTOR_003",
            name="Cooling Fan",
            bearing_condition="IR_014_1",
            factory_id=FACTORY_ID,
            line_id="LINE_02",
            sampling_mode=SamplingMode.SEQUENTIAL,
        )
    )

    motors = [
        motor_1,
        motor_2,
        motor_3,
    ]

    
    # 3. MQTT CONFIGURATION
    

    publisher = None
    mqtt_adapter = None
    runtime_subscriber = None

    mqtt_available = False
    runtime_commands_available = False

    published_readings = 0

    try:

        mqtt_config = MQTTConfig.from_env()

        # ------------------------------------------------------
        # 3.1 TELEMETRY PUBLISHER
        # ------------------------------------------------------

        publisher = MQTTPublisher(mqtt_config)

        mqtt_available = publisher.connect()

        if mqtt_available:

            mqtt_adapter = MQTTFactoryAdapter(publisher)

            logger.info(
                "MQTT telemetry publisher connected."
            )

        else:

            logger.warning(
                "Telemetry MQTT unavailable. "
                "Local telemetry output enabled."
            )

    except Exception:

        logger.exception(
            "MQTT telemetry publisher initialization failed."
        )

        mqtt_available = False

    
    # 4. TELEMETRY CALLBACK
    

    def handle_reading(reading: dict):

        nonlocal published_readings

        if mqtt_available and mqtt_adapter is not None:

            try:

                mqtt_adapter(reading)
                published_readings += 1

            except Exception:

                logger.exception(
                    "Failed to publish telemetry."
                )

        else:

            display_reading(reading)

    
    # 5. INITIALIZE RUNTIME MANAGER
    

    runtime_manager = FactoryRuntimeManager(
        on_reading=handle_reading,
    )

    runtime_command_interface = RuntimeCommandInterface(
        runtime_manager=runtime_manager,
    )

    
    # 6. REGISTER FACTORY
    

    runtime_manager.register_factory(
        FACTORY_ID,
        factory,
    )

    logger.info(
        "Runtime factory registered: %s",
        FACTORY_ID,
    )

    
    # 7. REGISTER MOTORS
    

    for motor in motors:

        runtime_manager.register_motor(
            FACTORY_ID,
            motor,
        )

        logger.info(
            "Motor registered: %s | %s",
            motor.motor_id,
            motor.name,
        )

    
    # 8. INITIAL MOTOR STATES
    

    for motor in motors:

        runtime_manager.start_motor(
            FACTORY_ID,
            motor.motor_id,
        )

        logger.info(
            "Motor started: %s",
            motor.motor_id,
        )

    
    # 9. INITIALIZE MQTT RUNTIME COMMAND SUBSCRIBER
    

    try:

        if mqtt_available:

            runtime_subscriber = RuntimeCommandSubscriber(
                config=mqtt_config,
                command_interface=runtime_command_interface,
            )

            runtime_commands_available = (
                runtime_subscriber.connect()
            )

            if runtime_commands_available:

                logger.info(
                    "Runtime command subscriber connected."
                )

                logger.info(
                    "Listening on runtime command topic."
                )

            else:

                logger.warning(
                    "Runtime command subscriber failed to connect."
                )

        else:

            logger.warning(
                "Runtime commands disabled because MQTT "
                "telemetry connection is unavailable."
            )

    except Exception:

        logger.exception(
            "Runtime command subscriber initialization failed."
        )

        runtime_commands_available = False

    
    # 10. START FACTORY RUNTIME
    

    try:

        runtime_manager.start_factory(
            FACTORY_ID,
        )

        logger.info(
            "Factory runtime started: %s",
            FACTORY_ID,
        )

        logger.info("=" * 70)
        logger.info("MOTORGUARD SIMULATOR RUNNING")
        logger.info("Factory: %s", FACTORY_ID)
        logger.info("Registered motors: %s", len(motors))
        logger.info(
            "Motor IDs: %s",
            ", ".join(motor.motor_id for motor in motors),
        )
        logger.info(
            "Telemetry interval: %s seconds",
            TELEMETRY_INTERVAL,
        )
        logger.info(
            "Telemetry MQTT: %s",
            "CONNECTED" if mqtt_available else "LOCAL MODE",
        )
        logger.info(
            "Runtime commands: %s",
            "CONNECTED" if runtime_commands_available else "DISABLED",
        )
        logger.info("Press CTRL+C to stop.")
        logger.info("=" * 70)

        # ------------------------------------------------------
        # Keep the main thread alive while runtime threads run.
        # ------------------------------------------------------

        import time

        while True:
            time.sleep(1)

    except KeyboardInterrupt:

        logger.info(
            "Shutdown requested by user."
        )

    except Exception:

        logger.exception(
            "Simulator terminated unexpectedly."
        )

    finally:

        # ======================================================
        # 11. SHUTDOWN FACTORY
        # ======================================================

        try:

            runtime_manager.stop_factory(
                FACTORY_ID,
            )

            logger.info(
                "Factory runtime stopped."
            )

        except Exception:

            logger.exception(
                "Failed to stop factory runtime cleanly."
            )

        # ======================================================
        # 12. SHUTDOWN RUNTIME MQTT SUBSCRIBER
        # ======================================================

        if runtime_subscriber is not None:

            try:

                runtime_subscriber.disconnect()

                logger.info(
                    "Runtime command subscriber disconnected."
                )

            except Exception:

                logger.exception(
                    "Runtime subscriber shutdown error."
                )

        # ======================================================
        # 13. SHUTDOWN TELEMETRY MQTT PUBLISHER
        # ======================================================

        if publisher is not None:

            try:

                publisher.disconnect()

                logger.info(
                    "Telemetry MQTT publisher disconnected."
                )

            except Exception:

                logger.exception(
                    "MQTT publisher shutdown error."
                )

        # ======================================================
        # 14. FINAL STATISTICS
        # ======================================================

        if mqtt_adapter is not None:

            logger.info(
                "MQTT publication statistics: %s",
                mqtt_adapter.get_statistics(),
            )

        if runtime_subscriber is not None:

            logger.info(
                "Runtime command statistics: %s",
                runtime_subscriber.get_statistics(),
            )

        logger.info(
            "Total telemetry readings published: %s",
            published_readings,
        )

        logger.info(
            "MotorGuard simulator shutdown completed."
        )


if __name__ == "__main__":
    main()
