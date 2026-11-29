
import logging
import time

from simulator.telemetry import serialize_telemetry
from simulator.dataset_provider import DatasetProvider
from simulator.factory import FactoryEngine
from simulator.motor import VirtualMotor
from simulator.sensors import SensorSimulator

from simulator.runtime_manager import FactoryRuntimeManager
from simulator.runtime_commands import RuntimeCommandInterface

from simulator.backend_asset_client import BackendAssetClient
from simulator.asset_normalizer import AssetNormalizer
from simulator.asset_synchronizer import AssetSynchronizer

from communication.mqtt_config import MQTTConfig
from communication.mqtt_publisher import MQTTPublisher
from communication.mqtt_factory_adapter import MQTTFactoryAdapter
from communication.runtime_command_subscriber import RuntimeCommandSubscriber


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger("motor_guard.main")

TELEMETRY_INTERVAL = 2.0


def display_reading(reading: dict):
    """Display telemetry locally when MQTT is unavailable."""

    print("\n" + "=" * 70)
    print("MOTORGARD - LOCAL TELEMETRY")
    print("=" * 70)
    print(serialize_telemetry(reading))


def main():

    # =========================================================
    # 1. MQTT INITIALIZATION
    # =========================================================

    publisher = None
    mqtt_adapter = None
    runtime_subscriber = None
    mqtt_config = None

    mqtt_available = False
    runtime_commands_available = False
    published_readings = 0

    try:

        mqtt_config = MQTTConfig.from_env()

        publisher = MQTTPublisher(mqtt_config)
        mqtt_available = publisher.connect()

        if mqtt_available:

            mqtt_adapter = MQTTFactoryAdapter(publisher)

            logger.info("MQTT telemetry publisher connected.")

        else:

            logger.warning(
                "Telemetry MQTT unavailable. Local output enabled."
            )

    except Exception:

        logger.exception("MQTT initialization failed.")
        mqtt_available = False

    # =========================================================
    # 2. TELEMETRY CALLBACK
    # =========================================================

    def handle_reading(reading: dict):

        nonlocal published_readings

        if mqtt_available and mqtt_adapter is not None:

            try:

                mqtt_adapter(reading)
                published_readings += 1

            except Exception:

                logger.exception("Telemetry publication failed.")

        else:

            display_reading(reading)

    # =========================================================
    # 3. RUNTIME MANAGER
    # =========================================================

    runtime_manager = FactoryRuntimeManager(
        on_reading=handle_reading,
    )

    runtime_command_interface = RuntimeCommandInterface(
        runtime_manager=runtime_manager,
    )

    # =========================================================
    # 4. BACKEND ASSET LOADING
    # =========================================================

    asset_client = None
    asset_report = None
    factories = []

    try:

        asset_client = BackendAssetClient()

        normalizer = AssetNormalizer(
            client=asset_client,
        )

        assets = normalizer.normalize()

        logger.info(
            "Backend asset discovery completed."
        )

        # Create a dedicated simulation engine per factory.
        def create_factory_engine(factory_id: str):

            return FactoryEngine(
                dataset_provider=DatasetProvider(),
                sensor_simulator=SensorSimulator(),
                interval_seconds=TELEMETRY_INTERVAL,
            )

        synchronizer = AssetSynchronizer(
            runtime_manager=runtime_manager,
            engine_factory=create_factory_engine,
        )

        asset_report = synchronizer.sync_assets(assets)

        logger.info(
            "Asset synchronization report: %s",
            asset_report,
        )

        if not asset_report["success"]:
            raise RuntimeError(
                "Asset synchronization failed. "
                "Check synchronization report."
            )

        factories = assets.get("factories", [])

        if not factories:
            raise RuntimeError(
                "Backend returned no factories to simulate."
            )

    except Exception:

        logger.exception(
            "Backend asset loading or synchronization failed."
        )

        if asset_client is not None:
            asset_client.close()

        if publisher is not None:
            publisher.disconnect()

        return

    # =========================================================
    # 5. START DISCOVERED MOTORS
    # =========================================================

    started_motors = []

    for factory_asset in factories:

        factory_id = factory_asset["id"]

        for line in factory_asset.get("lines", []):

            for motor_asset in line.get("motors", []):

                motor_id = motor_asset["id"]

                try:

                    runtime_manager.start_motor(
                        factory_id,
                        motor_id,
                    )

                    started_motors.append(
                        (factory_id, motor_id)
                    )

                    logger.info(
                        "Motor started | factory=%s | motor=%s",
                        factory_id,
                        motor_id,
                    )

                except Exception:

                    logger.exception(
                        "Motor start failed | factory=%s | motor=%s",
                        factory_id,
                        motor_id,
                    )

    # =========================================================
    # 6. MQTT RUNTIME COMMAND SUBSCRIBER
    # =========================================================

    try:

        if mqtt_available and mqtt_config is not None:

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

            else:

                logger.warning(
                    "Runtime command subscriber failed to connect."
                )

        else:

            logger.warning(
                "Runtime commands disabled because MQTT is unavailable."
            )

    except Exception:

        logger.exception(
            "Runtime command subscriber initialization failed."
        )

        runtime_commands_available = False

    # =========================================================
    # 7. START FACTORIES
    # =========================================================

    started_factories = []

    try:

        for factory_asset in factories:

            factory_id = factory_asset["id"]

            runtime_manager.start_factory(factory_id)

            started_factories.append(factory_id)

            logger.info(
                "Factory runtime started: %s",
                factory_id,
            )

        total_motors = sum(
            len(line.get("motors", []))
            for factory in factories
            for line in factory.get("lines", [])
        )

        logger.info("=" * 70)
        logger.info("MOTORGUARD SIMULATOR RUNNING")
        logger.info("Factories: %s", len(started_factories))
        logger.info("Factory IDs: %s", started_factories)
        logger.info("Motors discovered: %s", total_motors)
        logger.info("Motors started: %s", len(started_motors))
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

        while True:
            time.sleep(1)

    except KeyboardInterrupt:

        logger.info("Shutdown requested by user.")

    except Exception:

        logger.exception("Simulator terminated unexpectedly.")

    finally:

        # -----------------------------------------------------
        # 8. STOP FACTORIES
        # -----------------------------------------------------

        for factory_id in reversed(started_factories):

            try:

                runtime_manager.stop_factory(factory_id)

                logger.info(
                    "Factory stopped: %s",
                    factory_id,
                )

            except Exception:

                logger.exception(
                    "Failed stopping factory: %s",
                    factory_id,
                )

        # -----------------------------------------------------
        # 9. DISCONNECT RUNTIME SUBSCRIBER
        # -----------------------------------------------------

        if runtime_subscriber is not None:

            try:

                runtime_subscriber.disconnect()

            except Exception:

                logger.exception(
                    "Runtime subscriber shutdown failed."
                )

        # -----------------------------------------------------
        # 10. DISCONNECT TELEMETRY MQTT
        # -----------------------------------------------------

        if publisher is not None:

            try:

                publisher.disconnect()

            except Exception:

                logger.exception(
                    "MQTT publisher shutdown failed."
                )

        # -----------------------------------------------------
        # 11. CLOSE BACKEND CLIENT
        # -----------------------------------------------------

        if asset_client is not None:

            try:

                asset_client.close()

            except Exception:

                logger.exception(
                    "Backend asset client shutdown failed."
                )

        # -----------------------------------------------------
        # 12. STATISTICS
        # -----------------------------------------------------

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
