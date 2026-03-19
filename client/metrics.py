from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional


LOGGER = logging.getLogger(__name__)


def now_ms() -> int:
    return int(time.time() * 1000)


def monotonic_ms() -> float:
    return time.perf_counter() * 1000.0


@dataclass
class ClientTiming:
    capture_ts_ms: int
    encode_start_ts_ms: Optional[int] = None
    send_start_ts_ms: Optional[int] = None
    recv_ts_ms: Optional[int] = None
    image_load_or_capture_ms: Optional[float] = None
    resize_ms: Optional[float] = None
    encode_ms: Optional[float] = None
    request_total_ms: Optional[float] = None
    roundtrip_ms: Optional[float] = None
    end_to_end_ms: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class LatestResultSnapshot:
    frame_id: int
    transport: str
    result: Dict[str, Any]
    client_timing: ClientTiming
    server_timing: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "frame_id": self.frame_id,
            "transport": self.transport,
            "result": self.result,
            "client_timing": self.client_timing.to_dict(),
            "server_timing": self.server_timing,
        }


def atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(tmp_path, path)


class ResultWriter:
    def __init__(self, latest_json: Optional[Path], save_json_dir: Optional[Path]) -> None:
        self._latest_json = latest_json
        self._save_json_dir = save_json_dir
        if self._save_json_dir is not None:
            self._save_json_dir.mkdir(parents=True, exist_ok=True)
        if self._latest_json is not None:
            self._latest_json.parent.mkdir(parents=True, exist_ok=True)

    def save(self, snapshot: LatestResultSnapshot) -> None:
        payload = snapshot.to_dict()
        if self._latest_json is not None:
            atomic_write_json(self._latest_json, payload)
        if self._save_json_dir is not None:
            timestamp = time.strftime("%Y%m%d_%H%M%S", time.localtime())
            filename = f"frame_{snapshot.frame_id:06d}_{timestamp}_{now_ms() % 1000:03d}.json"
            atomic_write_json(self._save_json_dir / filename, payload)


def extract_server_timing(result: Dict[str, Any]) -> Dict[str, Any]:
    timing = result.get("timing")
    return timing if isinstance(timing, dict) else {}


def log_frame_result(
    frame_id: int,
    transport: str,
    result: Dict[str, Any],
    client_timing: ClientTiming,
    show_stats: bool,
) -> None:
    server_timing = extract_server_timing(result)
    server_total_ms = _lookup_metric(server_timing, "server_total_ms", "total_ms")
    server_inference_ms = _lookup_metric(
        server_timing, "server_inference_ms", "inference_ms"
    )
    trajectory = result.get("trajectory")
    trajectory_points = len(trajectory) if isinstance(trajectory, list) else 0
    LOGGER.info(
        "frame=%s transport=%s end_to_end_ms=%s server_total_ms=%s "
        "server_inference_ms=%s trajectory_points=%s",
        frame_id,
        result.get("transport", transport),
        _fmt_ms(client_timing.end_to_end_ms),
        _fmt_ms(server_total_ms),
        _fmt_ms(server_inference_ms),
        trajectory_points,
    )
    if not show_stats:
        return
    LOGGER.info(
        "client_timing capture_ts_ms=%s encode_start_ts_ms=%s send_start_ts_ms=%s "
        "recv_ts_ms=%s image_load_or_capture_ms=%s resize_ms=%s encode_ms=%s "
        "request_total_ms=%s roundtrip_ms=%s end_to_end_ms=%s",
        client_timing.capture_ts_ms,
        client_timing.encode_start_ts_ms,
        client_timing.send_start_ts_ms,
        client_timing.recv_ts_ms,
        _fmt_ms(client_timing.image_load_or_capture_ms),
        _fmt_ms(client_timing.resize_ms),
        _fmt_ms(client_timing.encode_ms),
        _fmt_ms(client_timing.request_total_ms),
        _fmt_ms(client_timing.roundtrip_ms),
        _fmt_ms(client_timing.end_to_end_ms),
    )
    if server_timing:
        LOGGER.info(
            "server_timing server_parse_ms=%s server_decode_ms=%s "
            "server_inference_ms=%s server_total_ms=%s",
            _fmt_ms(_lookup_metric(server_timing, "server_parse_ms", "parse_ms")),
            _fmt_ms(_lookup_metric(server_timing, "server_decode_ms", "decode_ms")),
            _fmt_ms(
                _lookup_metric(server_timing, "server_inference_ms", "inference_ms")
            ),
            _fmt_ms(_lookup_metric(server_timing, "server_total_ms", "total_ms")),
        )


def _fmt_ms(value: Any) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return str(value)


def _lookup_metric(payload: Dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in payload:
            return payload[key]
    return None
