from __future__ import annotations

import logging

import msgpack
import requests

from .config import ClientConfig
from .transport_base import TransportClient
from .types import EncodedFrame, TransportResponse


LOGGER = logging.getLogger(__name__)


class HttpFastTransport(TransportClient):
    def __init__(self, config: ClientConfig) -> None:
        self._config = config
        self._session = requests.Session()
        self._session.headers.update({"Connection": "keep-alive"})
        self._initialized = False

    def reset(self, intrinsic: list[list[float]]) -> None:
        payload = {
            "intrinsic": intrinsic,
            "stop_threshold": [self._config.stop_threshold],
            "batch_size": self._config.batch_size,
        }
        url = f"{self._config.server_url}/navigator_reset"
        response = self._session.post(
            url,
            json=payload,
            timeout=self._config.http_reset_timeout,
        )
        response.raise_for_status()
        LOGGER.info("navigator_reset ok transport=http_fast status=%s", response.status_code)
        self._initialized = True

    def infer(self, frame: EncodedFrame, goal_x: float, goal_y: float) -> TransportResponse:
        if not self._initialized:
            raise RuntimeError("reset() must succeed before infer()")
        payload = msgpack.packb(
            {
                "image_jpeg": frame.image_jpeg,
                "depth_png": frame.depth_png,
                "goal_x": [float(goal_x)],
                "goal_y": [float(goal_y)],
            },
            use_bin_type=True,
        )
        response = self._session.post(
            f"{self._config.server_url}/pointgoal_step_fast",
            data=payload,
            headers={"Content-Type": "application/octet-stream"},
            timeout=self._config.request_timeout,
        )
        response.raise_for_status()
        return TransportResponse(transport="http_fast", result=response.json())

    def close(self) -> None:
        self._session.close()

