import logging
import os
from typing import Any

import httpx

logger = logging.getLogger("motorguard.simulator.backend_asset_client")


class BackendAssetClientError(RuntimeError):
    """Raised when backend asset retrieval fails."""


class BackendAssetClient:
    """
    HTTP client responsible for retrieving factory assets
    from the MotorGuard REST API.

    It does not register assets in the simulator.
    """

    DEFAULT_BASE_URL = "http://127.0.0.1:8000"
    DEFAULT_TIMEOUT = 10.0

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ):
        self.base_url = (
            base_url
            or os.getenv(
                "MOTORGUARD_API_URL",
                self.DEFAULT_BASE_URL,
            )
        ).rstrip("/")

        self.timeout = timeout

        self.client = httpx.Client(
            base_url=self.base_url,
            timeout=self.timeout,
        )

    # =========================================================
    # HTTP
    # =========================================================

    def _get(self, endpoint: str) -> Any:
        try:
            response = self.client.get(endpoint)
            response.raise_for_status()

            return response.json()

        except httpx.HTTPStatusError as exc:
            logger.error(
                "Backend HTTP error | endpoint=%s | status=%s",
                endpoint,
                exc.response.status_code,
            )

            raise BackendAssetClientError(
                f"Backend returned HTTP "
                f"{exc.response.status_code} "
                f"for {endpoint}"
            ) from exc

        except httpx.RequestError as exc:
            logger.error(
                "Backend connection error | endpoint=%s | error=%s",
                endpoint,
                exc,
            )

            raise BackendAssetClientError(
                f"Unable to reach backend for {endpoint}"
            ) from exc

        except ValueError as exc:
            raise BackendAssetClientError(
                f"Invalid JSON response from {endpoint}"
            ) from exc

    # =========================================================
    # FACTORIES
    # =========================================================

    def fetch_factories(self) -> list[dict]:
        data = self._get("/api/factories")

        if not isinstance(data, list):
            raise BackendAssetClientError(
                "Expected factory endpoint to return a list"
            )

        return data

    # =========================================================
    # PRODUCTION LINES
    # =========================================================

    def fetch_lines(
        self,
        factory_id: str,
    ) -> list[dict]:
        endpoint = (
            f"/api/factories/{factory_id}/lines"
        )

        data = self._get(endpoint)

        if not isinstance(data, list):
            raise BackendAssetClientError(
                f"Expected lines list for factory {factory_id}"
            )

        return data

    # =========================================================
    # MOTORS
    # =========================================================

    def fetch_motors(
        self,
        factory_id: str,
        line_id: str,
    ) -> list[dict]:
        endpoint = (
            f"/api/factories/{factory_id}/lines/"
            f"{line_id}/motors"
        )

        data = self._get(endpoint)

        if not isinstance(data, list):
            raise BackendAssetClientError(
                f"Expected motors list for line {line_id}"
            )

        return data

    # =========================================================
    # FULL ASSET TREE
    # =========================================================

    def fetch_factory_assets(self) -> dict:
        """
        Retrieve the complete asset hierarchy:

        Factory
            └── Lines
                  └── Motors
        """

        factories = self.fetch_factories()

        result = {
            "factories": [],
        }

        for factory in factories:

            factory_id = factory.get("id")

            if not factory_id:
                raise BackendAssetClientError(
                    "Factory response is missing its id"
                )

            lines = self.fetch_lines(factory_id)

            factory_asset = {
                "id": factory_id,
                "name": factory.get("name", factory_id),
                "lines": [],
            }

            for line in lines:

                line_id = line.get("id")

                if not line_id:
                    raise BackendAssetClientError(
                        f"Line response is missing id "
                        f"for factory {factory_id}"
                    )

                motors = self.fetch_motors(
                    factory_id,
                    line_id,
                )

                line_asset = {
                    "id": line_id,
                    "motors": [],
                }

                for motor in motors:

                    motor_id = motor.get("id")

                    if not motor_id:
                        raise BackendAssetClientError(
                            f"Motor response is missing id "
                            f"for line {line_id}"
                        )

                    line_asset["motors"].append(
                        {
                            "id": motor_id,
                            "name": motor.get(
                                "name",
                                motor_id,
                            ),
                            "bearing_condition": "Normal_1",
                            "sampling_mode": "random",
                        }
                    )

                factory_asset["lines"].append(
                    line_asset
                )

            result["factories"].append(
                factory_asset
            )

        logger.info(
            "Backend assets fetched | factories=%s",
            len(result["factories"]),
        )

        return result

    # =========================================================
    # CLEANUP
    # =========================================================

    def close(self) -> None:
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(
        self,
        exc_type,
        exc_value,
        traceback,
    ):
        self.close()