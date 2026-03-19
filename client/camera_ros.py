from __future__ import annotations

import logging
import threading
from typing import Optional

import numpy as np

from .config import ClientConfig
from .encoder import scale_intrinsic
from .latest_frame_buffer import LatestFrameBuffer
from .metrics import monotonic_ms, now_ms
from .types import RawFrame


LOGGER = logging.getLogger(__name__)

try:
    import rospy
    from cv_bridge import CvBridge
    from message_filters import ApproximateTimeSynchronizer, Subscriber
    from sensor_msgs.msg import CameraInfo, Image
except ImportError as exc:  # pragma: no cover - depends on ROS runtime
    rospy = None
    CvBridge = None
    ApproximateTimeSynchronizer = None
    Subscriber = None
    CameraInfo = None
    Image = None
    ROS_IMPORT_ERROR = exc
else:
    ROS_IMPORT_ERROR = None


class RosCameraReader:
    def __init__(self, config: ClientConfig, output_buffer: LatestFrameBuffer[RawFrame]) -> None:
        if ROS_IMPORT_ERROR is not None:
            raise RuntimeError(
                "ROS Python dependencies are missing. Please source your ROS environment "
                "and install rospy, sensor_msgs, message_filters, and cv_bridge."
            ) from ROS_IMPORT_ERROR

        self._config = config
        self._output_buffer = output_buffer
        self._bridge = CvBridge()
        self._frame_id = 0
        self._lock = threading.Lock()
        self._rgb_info: Optional[CameraInfo] = None
        self._depth_info: Optional[CameraInfo] = None
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        rospy.init_node(self._config.ros_node_name, anonymous=False, disable_signals=True)
        rospy.Subscriber(self._config.rgb_info_topic, CameraInfo, self._on_rgb_info, queue_size=1)
        rospy.Subscriber(
            self._config.depth_info_topic, CameraInfo, self._on_depth_info, queue_size=1
        )
        rgb_sub = Subscriber(self._config.rgb_topic, Image)
        depth_sub = Subscriber(self._config.depth_topic, Image)
        synchronizer = ApproximateTimeSynchronizer(
            [rgb_sub, depth_sub],
            queue_size=2,
            slop=self._config.sync_slop,
        )
        synchronizer.registerCallback(self._on_synced_images)
        self._synchronizer = synchronizer
        self._started = True
        LOGGER.info(
            "ROS subscriptions ready rgb=%s depth=%s rgb_info=%s depth_info=%s",
            self._config.rgb_topic,
            self._config.depth_topic,
            self._config.rgb_info_topic,
            self._config.depth_info_topic,
        )

    def spin_once(self) -> None:
        if rospy is None:
            return
        rospy.sleep(0.05)

    def shutdown(self) -> None:
        if rospy is not None and not rospy.is_shutdown():
            try:
                rospy.signal_shutdown("client shutdown")
            except Exception:  # pragma: no cover - ROS cleanup best effort
                LOGGER.debug("rospy shutdown raised during cleanup", exc_info=True)

    def _on_rgb_info(self, message: CameraInfo) -> None:
        with self._lock:
            self._rgb_info = message

    def _on_depth_info(self, message: CameraInfo) -> None:
        with self._lock:
            self._depth_info = message

    def _on_synced_images(self, rgb_msg: Image, depth_msg: Image) -> None:
        capture_start_monotonic_ms = monotonic_ms()
        capture_start_ms = now_ms()
        with self._lock:
            rgb_info = self._rgb_info
            depth_info = self._depth_info
        if rgb_info is None or depth_info is None:
            LOGGER.debug("waiting for camera_info before publishing frames")
            return
        try:
            rgb_image = self._bridge.imgmsg_to_cv2(rgb_msg, desired_encoding="bgr8")
            depth_image = self._bridge.imgmsg_to_cv2(depth_msg, desired_encoding="passthrough")
        except Exception:
            LOGGER.exception("failed to convert ROS images to OpenCV")
            return

        intrinsic = self._build_intrinsic(rgb_info, depth_info)
        if intrinsic is None:
            LOGGER.warning("camera_info missing valid intrinsic, dropping frame")
            return

        self._frame_id += 1
        raw_frame = RawFrame(
            frame_id=self._frame_id,
            capture_ts_ms=capture_start_ms,
            capture_monotonic_ms=capture_start_monotonic_ms,
            rgb_image=np.asarray(rgb_image),
            depth_image=np.asarray(depth_image),
            intrinsic=intrinsic,
            image_load_or_capture_ms=max(monotonic_ms() - capture_start_monotonic_ms, 0.0),
        )
        self._output_buffer.put(raw_frame)

    def _build_intrinsic(
        self, rgb_info: CameraInfo, depth_info: CameraInfo
    ) -> Optional[list[list[float]]]:
        info = rgb_info if self._config.intrinsic_source == "rgb" else depth_info
        matrix = getattr(info, "K", None)
        if matrix is None:
            matrix = getattr(info, "k", None)
        if matrix is None or len(matrix) < 6:
            return None
        fx = float(matrix[0])
        fy = float(matrix[4])
        cx = float(matrix[2])
        cy = float(matrix[5])
        source_width = int(info.width)
        source_height = int(info.height)
        if fx <= 0.0 or fy <= 0.0 or source_width <= 0 or source_height <= 0:
            return None
        if self._config.intrinsic_source == "rgb":
            target_width = self._config.rgb_width
            target_height = self._config.rgb_height
        else:
            target_width = self._config.depth_width
            target_height = self._config.depth_height
        return scale_intrinsic(
            intrinsic=(fx, fy, cx, cy),
            source_width=source_width,
            source_height=source_height,
            target_width=target_width,
            target_height=target_height,
        )
