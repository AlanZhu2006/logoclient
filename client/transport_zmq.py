from __future__ import annotations

import logging

import msgpack
import zmq

from .config import ClientConfig
from .transport_base import TransportClient
from .types import EncodedFrame, TransportResponse


LOGGER = logging.getLogger(__name__)


class ZmqTransport(TransportClient):
    """Low-latency ZMQ transport scaffold.

    Chosen pattern:
    - uplink: PUSH
    - downlink: PULL

    This keeps socket buffering policy explicit with HWM=1 and LINGER=0 on both
    sides, which fits latest-frame-only streaming. A future server bridge can use
    frame_id to correlate replies. The current client keeps at most one request
    in flight, so strict request-response ordering is not required.
    """

    def __init__(self, config: ClientConfig) -> None:
        self._config = config
        self._context = zmq.Context.instance()
        self._push = self._context.socket(zmq.PUSH)
        self._pull = self._context.socket(zmq.PULL)
        for socket in (self._push, self._pull):
            socket.setsockopt(zmq.SNDHWM, 1)
            socket.setsockopt(zmq.RCVHWM, 1)
            socket.setsockopt(zmq.LINGER, 0)
        self._push.connect(self._config.zmq_send_endpoint)
        self._pull.connect(self._config.zmq_recv_endpoint)
        self._poller = zmq.Poller()
        self._poller.register(self._pull, zmq.POLLIN)
        self._initialized = False

    def reset(self, intrinsic: list[list[float]]) -> None:
        message = {
            "type": "reset",
            "intrinsic": intrinsic,
            "stop_threshold": [self._config.stop_threshold],
            "batch_size": self._config.batch_size,
        }
        self._push.send(msgpack.packb(message, use_bin_type=True))
        timeout_ms = int(self._config.zmq_reset_timeout * 1000)
        events = dict(self._poller.poll(timeout_ms))
        if self._pull not in events:
            raise TimeoutError("timed out waiting for ZMQ reset ack")
        reply = msgpack.unpackb(self._pull.recv(), raw=False)
        if isinstance(reply, dict) and reply.get("status") not in (None, "ok"):
            raise RuntimeError(f"reset rejected by ZMQ server: {reply}")
        LOGGER.info("navigator_reset ok transport=zmq")
        self._initialized = True

    def infer(self, frame: EncodedFrame, goal_x: float, goal_y: float) -> TransportResponse:
        if not self._initialized:
            raise RuntimeError("reset() must succeed before infer()")
        message = {
            "type": "step",
            "frame_id": frame.frame_id,
            "capture_ts_ms": frame.capture_ts_ms,
            "send_ts_ms": frame.client_timing.send_start_ts_ms,
            "intrinsic": frame.intrinsic,
            "goal_x": [float(goal_x)],
            "goal_y": [float(goal_y)],
            "image_jpeg": frame.image_jpeg,
            "depth_png": frame.depth_png,
        }
        self._push.send(msgpack.packb(message, use_bin_type=True))
        timeout_ms = int(self._config.request_timeout * 1000)
        events = dict(self._poller.poll(timeout_ms))
        if self._pull not in events:
            raise TimeoutError("timed out waiting for ZMQ inference response")
        result = msgpack.unpackb(self._pull.recv(), raw=False)
        if not isinstance(result, dict):
            raise RuntimeError("invalid ZMQ response payload")
        return TransportResponse(transport="zmq", result=result)

    def close(self) -> None:
        self._poller.unregister(self._pull)
        self._push.close(0)
        self._pull.close(0)

