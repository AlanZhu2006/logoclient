from __future__ import annotations

import logging
from typing import Tuple

import cv2
import numpy as np

from .config import ClientConfig
from .metrics import ClientTiming, monotonic_ms, now_ms
from .types import EncodedFrame, RawFrame


LOGGER = logging.getLogger(__name__)


class FrameEncoder:
    def __init__(self, config: ClientConfig) -> None:
        self._config = config

    def encode(self, raw_frame: RawFrame) -> EncodedFrame:
        encode_start_ts_ms = now_ms()
        encode_start_monotonic_ms = monotonic_ms()
        resize_start_ms = monotonic_ms()
        rgb_resized = cv2.resize(
            raw_frame.rgb_image,
            (self._config.rgb_width, self._config.rgb_height),
            interpolation=cv2.INTER_AREA,
        )
        depth_resized = cv2.resize(
            raw_frame.depth_image,
            (self._config.depth_width, self._config.depth_height),
            interpolation=cv2.INTER_NEAREST,
        )
        resize_ms = monotonic_ms() - resize_start_ms

        encode_image_start_ms = monotonic_ms()
        image_jpeg = self._encode_rgb(rgb_resized)
        depth_png = self._encode_depth(depth_resized)
        encode_ms = monotonic_ms() - encode_image_start_ms

        client_timing = ClientTiming(
            capture_ts_ms=raw_frame.capture_ts_ms,
            encode_start_ts_ms=encode_start_ts_ms,
            image_load_or_capture_ms=raw_frame.image_load_or_capture_ms,
            resize_ms=resize_ms,
            encode_ms=encode_ms,
        )
        LOGGER.debug(
            "encoded frame=%s total_encode_stage_ms=%.2f",
            raw_frame.frame_id,
            monotonic_ms() - encode_start_monotonic_ms,
        )
        return EncodedFrame(
            frame_id=raw_frame.frame_id,
            capture_ts_ms=raw_frame.capture_ts_ms,
            capture_monotonic_ms=raw_frame.capture_monotonic_ms,
            intrinsic=raw_frame.intrinsic,
            image_jpeg=image_jpeg,
            depth_png=depth_png,
            client_timing=client_timing,
        )

    def _encode_rgb(self, rgb_image: np.ndarray) -> bytes:
        success, encoded = cv2.imencode(
            ".jpg",
            rgb_image,
            [int(cv2.IMWRITE_JPEG_QUALITY), self._config.jpeg_quality],
        )
        if not success:
            raise RuntimeError("failed to encode RGB frame to JPEG")
        return encoded.tobytes()

    def _encode_depth(self, depth_image: np.ndarray) -> bytes:
        depth_u16 = self._depth_to_u16(depth_image)
        success, encoded = cv2.imencode(".png", depth_u16)
        if not success:
            raise RuntimeError("failed to encode depth frame to PNG")
        return encoded.tobytes()

    def _depth_to_u16(self, depth_image: np.ndarray) -> np.ndarray:
        if depth_image.ndim != 2:
            raise ValueError("depth image must be single-channel")
        if depth_image.dtype == np.uint16:
            return depth_image
        if np.issubdtype(depth_image.dtype, np.floating):
            scaled = np.nan_to_num(depth_image, nan=0.0, posinf=0.0, neginf=0.0)
            scaled = np.clip(scaled * self._config.depth_u16_scale, 0.0, 65535.0)
            return scaled.astype(np.uint16)
        if depth_image.dtype == np.uint8:
            return depth_image.astype(np.uint16)
        if np.issubdtype(depth_image.dtype, np.integer):
            clipped = np.clip(depth_image, 0, 65535)
            return clipped.astype(np.uint16)
        raise TypeError(f"unsupported depth dtype for PNG encoding: {depth_image.dtype}")


def scale_intrinsic(
    intrinsic: Tuple[float, float, float, float],
    source_width: int,
    source_height: int,
    target_width: int,
    target_height: int,
) -> list[list[float]]:
    if source_width <= 0 or source_height <= 0:
        raise ValueError("source dimensions must be positive")
    fx, fy, cx, cy = intrinsic
    scale_x = target_width / float(source_width)
    scale_y = target_height / float(source_height)
    return [
        [fx * scale_x, 0.0, cx * scale_x],
        [0.0, fy * scale_y, cy * scale_y],
        [0.0, 0.0, 1.0],
    ]
