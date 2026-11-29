import logging

logger = logging.getLogger("motorguard.simulator.asset_normalizer")


class AssetNormalizationError(Exception):
    """Raised when backend assets cannot be normalized."""


class AssetNormalizer:
    """
    Converts backend factory, line and motor API responses
    into the nested structure expected by AssetSynchronizer.
    """

    DEFAULT_BEARING_CONDITION = "Normal_1"
    DEFAULT_SAMPLING_MODE = "random"

    def __init__(self, client):
        self.client = client

    def normalize(self) -> dict:
        normalized_factories = []

        factories = self.client.fetch_factories()

        for factory in factories:
            factory_id = factory.get("id")

            if not factory_id:
                raise AssetNormalizationError(
                    "Factory response is missing its ID."
                )

            lines = self.client.fetch_lines(factory_id)

            normalized_lines = []

            for line in lines:
                line_id = line.get("id")

                if not line_id:
                    raise AssetNormalizationError(
                        f"Line in factory {factory_id} "
                        "is missing its ID."
                    )

                motors = self.client.fetch_motors(
                    factory_id,
                    line_id,
                )

                normalized_motors = []

                for motor in motors:
                    motor_id = motor.get("id")
                    motor_name = motor.get("name")

                    if not motor_id:
                        raise AssetNormalizationError(
                            f"Motor in {factory_id}/{line_id} "
                            "is missing its ID."
                        )

                    if not motor_name:
                        raise AssetNormalizationError(
                            f"Motor {motor_id} is missing its name."
                        )

                    normalized_motors.append(
                        {
                            "id": motor_id,
                            "name": motor_name,
                            "bearing_condition": (
                                motor.get("bearing_condition")
                                or self.DEFAULT_BEARING_CONDITION
                            ),
                            "sampling_mode": (
                                motor.get("sampling_mode")
                                or self.DEFAULT_SAMPLING_MODE
                            ),
                        }
                    )

                normalized_lines.append(
                    {
                        "id": line_id,
                        "motors": normalized_motors,
                    }
                )

            normalized_factories.append(
                {
                    "id": factory_id,
                    "lines": normalized_lines,
                }
            )

        result = {
            "factories": normalized_factories,
        }

        logger.info(
            "Assets normalized | factories=%s | lines=%s | motors=%s",
            len(normalized_factories),
            sum(
                len(factory["lines"])
                for factory in normalized_factories
            ),
            sum(
                len(line["motors"])
                for factory in normalized_factories
                for line in factory["lines"]
            ),
        )

        return result