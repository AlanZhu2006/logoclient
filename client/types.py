from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

import numpy as np

from .metrics import ClientTiming


IntrinsicMatrix = List[List[float]]


@dataclass
class RawFrame:
    frame_id: int
    capture_ts_ms: int
    capture_monotonic_ms: float
    rgb_image: np.ndarray
    depth_image: np.ndarray
    intrinsic: IntrinsicMatrix
    image_load_or_capture_ms: float


@dataclass
class EncodedFrame:
    frame_id: int
    capture_ts_ms: int
    capture_monotonic_ms: float
    intrinsic: IntrinsicMatrix
    image_jpeg: bytes
    depth_png: bytes
    client_timing: ClientTiming


@dataclass
class TransportResponse:
    transport: str
    result: Dict[str, Any]
