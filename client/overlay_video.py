from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from .metrics import LatestResultSnapshot
from .types import EncodedFrame


LOGGER = logging.getLogger(__name__)

PathPoint = Tuple[float, float, float]


class OverlayVideoWriter:
    """Writes a live overlay video from RGB frames plus inference results."""

    def __init__(self, output_path: Path, fps: float) -> None:
        self._output_path = output_path
        self._fps = fps
        self._writer: Optional[cv2.VideoWriter] = None
        self._frame_size: Optional[Tuple[int, int]] = None

    def write(
        self,
        frame: EncodedFrame,
        snapshot: LatestResultSnapshot,
        goal_x: float,
        goal_y: float,
    ) -> None:
        rgb_bgr = self._decode_rgb(frame.image_jpeg)
        canvas = self._build_canvas(rgb_bgr, snapshot, goal_x, goal_y)
        self._ensure_writer(canvas.shape[1], canvas.shape[0])
        if self._writer is None:
            raise RuntimeError("overlay writer failed to initialize")
        self._writer.write(canvas)

    def close(self) -> None:
        if self._writer is not None:
            self._writer.release()
            self._writer = None
            LOGGER.info("overlay video saved path=%s", self._output_path)

    def _ensure_writer(self, width: int, height: int) -> None:
        if self._writer is not None:
            return
        self._output_path.parent.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(self._output_path), fourcc, self._fps, (width, height))
        if not writer.isOpened():
            raise RuntimeError(f"failed to open overlay video writer: {self._output_path}")
        self._writer = writer
        self._frame_size = (width, height)
        LOGGER.info(
            "overlay video enabled path=%s fps=%.2f size=%sx%s",
            self._output_path,
            self._fps,
            width,
            height,
        )

    def _decode_rgb(self, image_jpeg: bytes) -> np.ndarray:
        array = np.frombuffer(image_jpeg, dtype=np.uint8)
        image = cv2.imdecode(array, cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError("failed to decode RGB JPEG for overlay video")
        return image

    def _build_canvas(
        self,
        rgb_bgr: np.ndarray,
        snapshot: LatestResultSnapshot,
        goal_x: float,
        goal_y: float,
    ) -> np.ndarray:
        rgb_h, rgb_w = rgb_bgr.shape[:2]
        map_size = max(320, rgb_h)
        text_area_height = 120
        canvas_h = max(rgb_h + text_area_height, map_size)
        canvas_w = rgb_w + map_size
        canvas = np.zeros((canvas_h, canvas_w, 3), dtype=np.uint8)
        canvas[:] = (18, 20, 24)

        canvas[0:rgb_h, 0:rgb_w] = rgb_bgr
        cv2.rectangle(canvas, (0, 0), (rgb_w - 1, rgb_h - 1), (70, 70, 70), 1)

        map_origin_x = rgb_w
        map_image = self._build_map_panel(map_size, snapshot.result, goal_x, goal_y)
        canvas[0:map_size, map_origin_x : map_origin_x + map_size] = map_image

        self._draw_header(canvas, rgb_w, snapshot)
        self._draw_text_panel(canvas, rgb_w, rgb_h, snapshot, goal_x, goal_y)
        return canvas

    def _draw_header(
        self,
        canvas: np.ndarray,
        rgb_w: int,
        snapshot: LatestResultSnapshot,
    ) -> None:
        title = f"frame {snapshot.frame_id}  transport {snapshot.result.get('transport', snapshot.transport)}"
        cv2.rectangle(canvas, (8, 8), (rgb_w - 8, 40), (0, 0, 0), -1)
        cv2.putText(
            canvas,
            title,
            (16, 30),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.62,
            (240, 240, 240),
            1,
            cv2.LINE_AA,
        )

    def _draw_text_panel(
        self,
        canvas: np.ndarray,
        rgb_w: int,
        rgb_h: int,
        snapshot: LatestResultSnapshot,
        goal_x: float,
        goal_y: float,
    ) -> None:
        panel_y = rgb_h + 8
        line_height = 22
        text_x = 16
        timing = snapshot.client_timing
        server_timing = snapshot.server_timing
        request_total_ms = timing.request_total_ms
        end_to_end_ms = timing.end_to_end_ms
        server_total_ms = _lookup_metric(server_timing, "server_total_ms", "total_ms")
        server_inference_ms = _lookup_metric(
            server_timing, "server_inference_ms", "inference_ms"
        )
        transport_overhead_ms = None
        if isinstance(request_total_ms, (int, float)) and isinstance(server_total_ms, (int, float)):
            transport_overhead_ms = float(request_total_ms) - float(server_total_ms)

        trajectory = _extract_trajectory(snapshot.result)
        lines = [
            f"goal: ({goal_x:.2f}, {goal_y:.2f}) m    trajectory points: {len(trajectory)}",
            (
                f"e2e: {_fmt_ms(end_to_end_ms)} ms    request: {_fmt_ms(request_total_ms)} ms    "
                f"transport: {_fmt_ms(transport_overhead_ms)} ms"
            ),
            (
                f"server total: {_fmt_ms(server_total_ms)} ms    "
                f"server infer: {_fmt_ms(server_inference_ms)} ms"
            ),
            (
                f"capture: {_fmt_ms(timing.image_load_or_capture_ms)} ms    "
                f"resize: {_fmt_ms(timing.resize_ms)} ms    "
                f"encode: {_fmt_ms(timing.encode_ms)} ms"
            ),
        ]
        for index, line in enumerate(lines):
            y = panel_y + index * line_height
            cv2.putText(
                canvas,
                line,
                (text_x, y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.58,
                (230, 230, 230),
                1,
                cv2.LINE_AA,
            )

    def _build_map_panel(
        self,
        map_size: int,
        result: Dict[str, Any],
        goal_x: float,
        goal_y: float,
    ) -> np.ndarray:
        panel = np.zeros((map_size, map_size, 3), dtype=np.uint8)
        panel[:] = (28, 30, 36)

        trajectory = _extract_trajectory(result)
        sub_point = _extract_point(result.get("sub_pointgoal_pd"))
        scale = _choose_scale(map_size, trajectory, goal_x, goal_y, sub_point)
        center_x = map_size // 2
        origin_y = map_size - 30

        for offset in range(0, 5):
            step_m = offset + 1
            pixel = int(step_m * scale)
            y = origin_y - pixel
            if y > 10:
                cv2.line(panel, (14, y), (map_size - 14, y), (52, 56, 66), 1)
                cv2.putText(
                    panel,
                    f"{step_m}m",
                    (10, y - 4),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.35,
                    (130, 136, 150),
                    1,
                    cv2.LINE_AA,
                )

        cv2.line(panel, (center_x, origin_y), (center_x, 10), (72, 76, 88), 1)
        cv2.line(panel, (10, origin_y), (map_size - 10, origin_y), (72, 76, 88), 1)

        robot_pt = (center_x, origin_y)
        cv2.circle(panel, robot_pt, 6, (255, 255, 255), -1)
        cv2.putText(
            panel,
            "robot",
            (center_x - 20, origin_y + 18),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.42,
            (230, 230, 230),
            1,
            cv2.LINE_AA,
        )

        goal_px = _to_map_pixel(goal_x, goal_y, center_x, origin_y, scale)
        if goal_px is not None:
            cv2.circle(panel, goal_px, 7, (0, 90, 255), 2)
            cv2.putText(
                panel,
                "goal",
                (goal_px[0] + 8, goal_px[1] - 8),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.44,
                (0, 170, 255),
                1,
                cv2.LINE_AA,
            )

        if sub_point is not None:
            sub_px = _to_map_pixel(sub_point[0], sub_point[1], center_x, origin_y, scale)
            if sub_px is not None:
                cv2.circle(panel, sub_px, 5, (0, 220, 255), -1)
                cv2.putText(
                    panel,
                    "sub-goal",
                    (sub_px[0] + 8, sub_px[1] + 14),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.40,
                    (0, 220, 255),
                    1,
                    cv2.LINE_AA,
                )

        if len(trajectory) >= 2:
            points = [
                _to_map_pixel(point[0], point[1], center_x, origin_y, scale)
                for point in trajectory
            ]
            points = [point for point in points if point is not None]
            for start, end in zip(points[:-1], points[1:]):
                cv2.line(panel, start, end, (60, 220, 120), 2, cv2.LINE_AA)
            if points:
                cv2.circle(panel, points[-1], 4, (80, 255, 150), -1)

        cv2.putText(
            panel,
            "top-down trajectory",
            (12, 22),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (235, 235, 235),
            1,
            cv2.LINE_AA,
        )
        return panel


def _extract_trajectory(result: Dict[str, Any]) -> List[PathPoint]:
    raw = result.get("trajectory")
    if not isinstance(raw, list) or not raw:
        return []
    if _is_point_list(raw):
        return [(float(p[0]), float(p[1]), float(p[2])) for p in raw]
    if len(raw) == 1 and isinstance(raw[0], list) and _is_point_list(raw[0]):
        return [(float(p[0]), float(p[1]), float(p[2])) for p in raw[0]]
    return []


def _extract_point(value: Any) -> Optional[Tuple[float, float, float]]:
    if isinstance(value, Sequence) and len(value) == 1 and isinstance(value[0], Sequence):
        value = value[0]
    if isinstance(value, Sequence) and len(value) >= 3:
        try:
            return (float(value[0]), float(value[1]), float(value[2]))
        except (TypeError, ValueError):
            return None
    return None


def _is_point_list(value: Sequence[Any]) -> bool:
    if not value:
        return False
    for item in value:
        if not isinstance(item, Sequence) or len(item) < 3:
            return False
        if not all(isinstance(item[index], (int, float)) for index in range(3)):
            return False
    return True


def _choose_scale(
    map_size: int,
    trajectory: Sequence[PathPoint],
    goal_x: float,
    goal_y: float,
    sub_point: Optional[Tuple[float, float, float]],
) -> float:
    max_x = max([goal_x, 1.5] + [point[0] for point in trajectory] + ([sub_point[0]] if sub_point else []))
    lateral = [abs(goal_y)] + [abs(point[1]) for point in trajectory]
    if sub_point is not None:
        lateral.append(abs(sub_point[1]))
    max_y = max([0.8] + lateral)
    usable_h = map_size - 60
    usable_w = (map_size // 2) - 20
    scale_x = usable_h / max(max_x + 0.4, 1.0)
    scale_y = usable_w / max(max_y + 0.4, 0.8)
    return max(18.0, min(scale_x, scale_y))


def _to_map_pixel(
    x: float,
    y: float,
    center_x: int,
    origin_y: int,
    scale: float,
) -> Optional[Tuple[int, int]]:
    try:
        pixel_x = int(round(center_x - y * scale))
        pixel_y = int(round(origin_y - x * scale))
    except (TypeError, ValueError):
        return None
    return (pixel_x, pixel_y)


def _lookup_metric(payload: Dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in payload:
            return payload[key]
    return None


def _fmt_ms(value: Any) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return str(value)

