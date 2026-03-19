from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


DEFAULT_RGB_TOPIC = "/usb_cam_color/image_raw"
DEFAULT_DEPTH_TOPIC = "/camera/depth/image_raw"
DEFAULT_RGB_INFO_TOPIC = "/usb_cam_color/camera_info"
DEFAULT_DEPTH_INFO_TOPIC = "/camera/depth/camera_info"


@dataclass(frozen=True)
class ClientConfig:
    server_url: str
    transport: str
    goal_x: float
    goal_y: float
    rgb_topic: str
    depth_topic: str
    rgb_info_topic: str
    depth_info_topic: str
    rgb_width: int
    rgb_height: int
    depth_width: int
    depth_height: int
    jpeg_quality: int
    request_timeout: float
    save_json: Optional[Path]
    latest_json: Optional[Path]
    send_fps: float
    show_stats: bool
    batch_size: int
    stop_threshold: float
    sync_slop: float
    frame_timeout: float
    ros_node_name: str
    http_reset_timeout: float
    depth_u16_scale: float
    intrinsic_source: str
    zmq_send_endpoint: str
    zmq_recv_endpoint: str
    zmq_reset_timeout: float
    overlay_video: Optional[Path]
    overlay_fps: float


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be > 0")
    return parsed


def _non_negative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0.0:
        raise argparse.ArgumentTypeError("value must be >= 0")
    return parsed


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Low-latency RGB-D transport client for LoGoPlanner"
    )
    parser.add_argument(
        "--server-url",
        default="http://10.224.36.118:19999",
        help="LoGoPlanner server base URL for HTTP fast mode",
    )
    parser.add_argument(
        "--transport",
        choices=("http_fast", "zmq"),
        default="http_fast",
        help="Transport backend",
    )
    parser.add_argument("--goal-x", type=float, default=3.0, help="Goal X in meters")
    parser.add_argument("--goal-y", type=float, default=0.5, help="Goal Y in meters")
    parser.add_argument("--rgb-topic", default=DEFAULT_RGB_TOPIC, help="ROS RGB topic")
    parser.add_argument(
        "--depth-topic", default=DEFAULT_DEPTH_TOPIC, help="ROS depth topic"
    )
    parser.add_argument(
        "--rgb-info-topic",
        default=DEFAULT_RGB_INFO_TOPIC,
        help="ROS RGB camera_info topic",
    )
    parser.add_argument(
        "--depth-info-topic",
        default=DEFAULT_DEPTH_INFO_TOPIC,
        help="ROS depth camera_info topic",
    )
    parser.add_argument(
        "--rgb-width", type=_positive_int, default=320, help="RGB resize width"
    )
    parser.add_argument(
        "--rgb-height", type=_positive_int, default=240, help="RGB resize height"
    )
    parser.add_argument(
        "--depth-width", type=_positive_int, default=320, help="Depth resize width"
    )
    parser.add_argument(
        "--depth-height", type=_positive_int, default=240, help="Depth resize height"
    )
    parser.add_argument(
        "--jpeg-quality",
        type=int,
        default=60,
        help="JPEG quality for RGB image encoding",
    )
    parser.add_argument(
        "--request-timeout",
        type=_non_negative_float,
        default=5.0,
        help="Per-request timeout in seconds for step inference",
    )
    parser.add_argument(
        "--save-json",
        type=Path,
        default=None,
        help="Directory for saving every response as JSON",
    )
    parser.add_argument(
        "--latest-json",
        type=Path,
        default=Path("latest_result.json"),
        help="Path for the latest response JSON snapshot",
    )
    parser.add_argument(
        "--send-fps",
        type=_non_negative_float,
        default=5.0,
        help="Maximum send FPS. 0 disables rate limiting.",
    )
    parser.add_argument(
        "--show-stats",
        action="store_true",
        help="Print detailed local and server timing for each frame",
    )
    parser.add_argument(
        "--batch-size",
        type=_positive_int,
        default=1,
        help="Batch size sent during navigator_reset",
    )
    parser.add_argument(
        "--stop-threshold",
        type=float,
        default=-1.0,
        help="Stop threshold sent during navigator_reset",
    )
    parser.add_argument(
        "--sync-slop",
        type=_non_negative_float,
        default=0.08,
        help="ApproximateTimeSynchronizer slop in seconds",
    )
    parser.add_argument(
        "--frame-timeout",
        type=_non_negative_float,
        default=1.0,
        help="Timeout in seconds while waiting for a latest frame",
    )
    parser.add_argument(
        "--ros-node-name",
        default="logo_low_latency_client",
        help="ROS node name",
    )
    parser.add_argument(
        "--http-reset-timeout",
        type=_non_negative_float,
        default=5.0,
        help="Timeout in seconds for navigator_reset",
    )
    parser.add_argument(
        "--depth-u16-scale",
        type=_non_negative_float,
        default=1000.0,
        help=(
            "Scale factor used when converting floating-point depth to uint16 for PNG "
            "encoding. 1000.0 means meters -> millimeters."
        ),
    )
    parser.add_argument(
        "--intrinsic-source",
        choices=("rgb", "depth"),
        default="rgb",
        help="Which camera_info intrinsic to scale and send to the server",
    )
    parser.add_argument(
        "--zmq-send-endpoint",
        default="tcp://127.0.0.1:5555",
        help="ZMQ uplink endpoint used by the future bridge",
    )
    parser.add_argument(
        "--zmq-recv-endpoint",
        default="tcp://127.0.0.1:5556",
        help="ZMQ downlink endpoint used by the future bridge",
    )
    parser.add_argument(
        "--zmq-reset-timeout",
        type=_non_negative_float,
        default=5.0,
        help="Timeout in seconds while waiting for a ZMQ reset ack",
    )
    parser.add_argument(
        "--overlay-video",
        type=Path,
        default=None,
        help="Optional output mp4 path for live overlay video",
    )
    parser.add_argument(
        "--overlay-fps",
        type=_non_negative_float,
        default=0.0,
        help="Overlay video FPS. 0 means reuse send_fps, or 5 if send_fps is 0.",
    )
    return parser


def parse_args() -> ClientConfig:
    args = build_arg_parser().parse_args()
    return ClientConfig(
        server_url=args.server_url.rstrip("/"),
        transport=args.transport,
        goal_x=args.goal_x,
        goal_y=args.goal_y,
        rgb_topic=args.rgb_topic,
        depth_topic=args.depth_topic,
        rgb_info_topic=args.rgb_info_topic,
        depth_info_topic=args.depth_info_topic,
        rgb_width=args.rgb_width,
        rgb_height=args.rgb_height,
        depth_width=args.depth_width,
        depth_height=args.depth_height,
        jpeg_quality=args.jpeg_quality,
        request_timeout=args.request_timeout,
        save_json=args.save_json,
        latest_json=args.latest_json,
        send_fps=args.send_fps,
        show_stats=args.show_stats,
        batch_size=args.batch_size,
        stop_threshold=args.stop_threshold,
        sync_slop=args.sync_slop,
        frame_timeout=args.frame_timeout,
        ros_node_name=args.ros_node_name,
        http_reset_timeout=args.http_reset_timeout,
        depth_u16_scale=args.depth_u16_scale,
        intrinsic_source=args.intrinsic_source,
        zmq_send_endpoint=args.zmq_send_endpoint,
        zmq_recv_endpoint=args.zmq_recv_endpoint,
        zmq_reset_timeout=args.zmq_reset_timeout,
        overlay_video=args.overlay_video,
        overlay_fps=args.overlay_fps,
    )
