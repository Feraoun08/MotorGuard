
import logging
from typing import Callable, Any

from simulator.factory import FactoryEngine
from simulator.motor import MotorConfig, VirtualMotor
from simulator.runtime_manager import FactoryRuntimeManager

logger = logging.getLogger("motorguard.simulator.asset_sync")


class AssetSynchronizer:
    """
    Synchronizes persisted factory assets with simulator runtime.

    Expected asset hierarchy:

        Factory
          -> Production Lines
              -> Motors

    Existing runtime objects are preserved.
    Missing runtime objects are registered.
    """

    DEFAULT_BEARING_CONDITION = "Normal_1"
    DEFAULT_SAMPLING_MODE = "RANDOM"

    def __init__(
        self,
        runtime_manager: FactoryRuntimeManager,
        engine_factory: Callable[[str], FactoryEngine],
    ):
        self.runtime_manager = runtime_manager
        self.engine_factory = engine_factory

    # ---------------------------------------------------------
    # VALIDATION
    # ---------------------------------------------------------

    @staticmethod
    def _required_string(
        data: dict,
        field: str,
    ) -> str:

        value = data.get(field)

        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"Asset field '{field}' must be a non-empty string"
            )

        return value.strip()

    @staticmethod
    def _validate_collection(
        value: Any,
        field: str,
    ) -> list:

        if value is None:
            return []

        if not isinstance(value, list):
            raise ValueError(
                f"Asset field '{field}' must be a list"
            )

        return value

    # ---------------------------------------------------------
    # FACTORY SYNCHRONIZATION
    # ---------------------------------------------------------

    def _ensure_factory(
        self,
        factory_asset: dict,
    ) -> FactoryEngine:

        factory_id = self._required_string(
            factory_asset,
            "id",
        )

        if factory_id in self.runtime_manager.list_factories():

            return self.runtime_manager.get_factory(
                factory_id
            )

        engine = self.engine_factory(factory_id)

        self.runtime_manager.register_factory(
            factory_id,
            engine,
        )

        logger.info(
            "Asset sync registered factory | factory_id=%s",
            factory_id,
        )

        return engine

    # ---------------------------------------------------------
    # MOTOR SYNCHRONIZATION
    # ---------------------------------------------------------

    def _build_motor(
        self,
        factory_id: str,
        line_id: str,
        motor_asset: dict,
    ) -> VirtualMotor:

        motor_id = self._required_string(
            motor_asset,
            "id",
        )

        name = self._required_string(
            motor_asset,
            "name",
        )

        bearing_condition = motor_asset.get(
            "bearing_condition",
            self.DEFAULT_BEARING_CONDITION,
        )

        sampling_mode = motor_asset.get(
            "sampling_mode",
            self.DEFAULT_SAMPLING_MODE,
        )

        if not isinstance(bearing_condition, str):
            raise ValueError(
                f"Invalid bearing condition for motor {motor_id}"
            )

        if not isinstance(sampling_mode, str):
            raise ValueError(
                f"Invalid sampling mode for motor {motor_id}"
            )

        config = MotorConfig(
            motor_id=motor_id,
            name=name,
            bearing_condition=bearing_condition,
            factory_id=factory_id,
            line_id=line_id,
            sampling_mode=sampling_mode,
        )

        return VirtualMotor(config=config)

    def _sync_line(
        self,
        factory_id: str,
        line_asset: dict,
        report: dict,
    ) -> None:

        line_id = self._required_string(
            line_asset,
            "id",
        )

        motors = self._validate_collection(
            line_asset.get("motors"),
            "motors",
        )

        engine = self.runtime_manager.get_factory(
            factory_id
        )

        for motor_asset in motors:

            if not isinstance(motor_asset, dict):
                raise ValueError(
                    f"Motor asset in {line_id} must be an object"
                )

            motor_id = self._required_string(
                motor_asset,
                "id",
            )

            existing_motor = engine.get_motor(
                motor_id
            )

            if existing_motor is not None:

                report["motors_existing"].append(
                    f"{factory_id}/{motor_id}"
                )

                continue

            motor = self._build_motor(
                factory_id=factory_id,
                line_id=line_id,
                motor_asset=motor_asset,
            )

            self.runtime_manager.register_motor(
                factory_id,
                motor,
            )

            report["motors_registered"].append(
                f"{factory_id}/{motor_id}"
            )

            logger.info(
                "Asset sync registered motor | factory=%s line=%s motor=%s",
                factory_id,
                line_id,
                motor_id,
            )

    # ---------------------------------------------------------
    # PUBLIC SYNCHRONIZATION API
    # ---------------------------------------------------------

    def sync_factory(
        self,
        factory_asset: dict,
    ) -> dict:

        if not isinstance(factory_asset, dict):
            raise ValueError(
                "Factory asset must be a dictionary"
            )

        factory_id = self._required_string(
            factory_asset,
            "id",
        )

        report = {
            "factory_id": factory_id,
            "factory_registered": False,
            "motors_registered": [],
            "motors_existing": [],
        }

        existed = factory_id in self.runtime_manager.list_factories()

        self._ensure_factory(factory_asset)

        report["factory_registered"] = not existed

        lines = self._validate_collection(
            factory_asset.get("lines"),
            "lines",
        )

        for line_asset in lines:

            if not isinstance(line_asset, dict):
                raise ValueError(
                    "Production line asset must be a dictionary"
                )

            self._sync_line(
                factory_id=factory_id,
                line_asset=line_asset,
                report=report,
            )

        return report

    def sync_assets(
        self,
        assets: dict,
    ) -> dict:

        if not isinstance(assets, dict):
            raise ValueError(
                "Assets payload must be a dictionary"
            )

        factories = self._validate_collection(
            assets.get("factories"),
            "factories",
        )

        report = {
            "factories_registered": [],
            "factories_existing": [],
            "motors_registered": [],
            "motors_existing": [],
            "errors": [],
        }

        for factory_asset in factories:

            try:

                result = self.sync_factory(
                    factory_asset
            )

                if result["factory_registered"]:
                    report["factories_registered"].append(
                        result["factory_id"]
                    )
                else:
                    report["factories_existing"].append(
                        result["factory_id"]
                    )

                report["motors_registered"].extend(
                    result["motors_registered"]
                )

                report["motors_existing"].extend(
                    result["motors_existing"]
                )

            except (ValueError, KeyError, RuntimeError, TypeError) as exc:

                factory_id = (
                    factory_asset.get("id")
                    if isinstance(factory_asset, dict)
                    else None
                )

                report["errors"].append({
                    "factory_id": factory_id,
                    "error": str(exc),
                })

                logger.exception(
                    "Factory asset synchronization failed | factory=%s",
                    factory_id,
                )

        report["success"] = not report["errors"]

        return report
