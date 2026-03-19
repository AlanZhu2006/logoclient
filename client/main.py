from __future__ import annotations

import logging
import threading
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Optional

from .config import ClientConfig, parse_args
from .latest_frame_buffer import LatestFrameBuffer
from .metrics import (
    LatestResultSnapshot,
    ResultWriter,
    extract_server_timing,
    log_frame_result,
    monotonic_ms,
    now_ms,
)
from .transport_base import TransportClient
from .types import EncodedFrame, RawFrame

if TYPE_CHECKING:
    from .camera_ros import RosCameraReader


LOGGER = logging.getLogger(__name__)


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


class EncodeWorker(threading.Thread):
    def __init__(
        self,
        config: ClientConfig,
        raw_buffer: LatestFrameBuffer[RawFrame],
        encoded_buffer: LatestFrameBuffer[EncodedFrame],
        stop_event: threading.Event,
    ) -> None:
        super().__init__(name="encode-worker", daemon=True)
        self._config = config
        self._raw_buffer = raw_buffer
        self._encoded_buffer = encoded_buffer
        self._stop_event = stop_event
        from .encoder import FrameEncoder

        self._encoder = FrameEncoder(config)

    def run(self) -> None:
        while not self._stop_event.is_set():
            raw_frame = self._raw_buffer.get(timeout=self._config.frame_timeout)
            if raw_frame is None:
                continue
            try:
                encoded_frame = self._encoder.encode(raw_frame)
            except Exception:
                LOGGER.exception("encode failed for frame=%s", raw_frame.frame_id)
                continue
            self._encoded_buffer.put(encoded_frame)


class SendWorker(threading.Thread):
    def __init__(
        self,
        config: ClientConfig,
        encoded_buffer: LatestFrameBuffer[EncodedFrame],
        transport: TransportClient,
        result_writer: ResultWriter,
        overlay_writer,
        stop_event: threading.Event,
    ) -> None:
        super().__init__(name="send-worker", daemon=True)
        self._config = config
        self._encoded_buffer = encoded_buffer
        self._transport = transport
        self._result_writer = result_writer
        self._overlay_writer = overlay_writer
        self._stop_event = stop_event
        self._reset_done = False
        self._next_send_deadline = time.monotonic()
        self._latest_result: Optional[LatestResultSnapshot] = None

    def run(self) -> None:
        while not self._stop_event.is_set():
            self._wait_for_next_send_slot()
            encoded_frame = self._encoded_buffer.get(timeout=self._config.frame_timeout)
            if encoded_frame is None:
                continue
            if not self._reset_done:
                try:
                    self._transport.reset(encoded_frame.intrinsic)
                except Exception:
                    LOGGER.exception("navigator_reset failed")
                    time.sleep(1.0)
                    continue
                self._reset_done = True

            send_start_ts_ms = now_ms()
            request_start_monotonic_ms = monotonic_ms()
            frame_for_send = replace(
                encoded_frame,
                client_timing=replace(
                    encoded_frame.client_timing,
                    send_start_ts_ms=send_start_ts_ms,
                ),
            )
            try:
                transport_response = self._transport.infer(
                    frame_for_send,
                    goal_x=self._config.goal_x,
                    goal_y=self._config.goal_y,
                )
            except Exception:
                LOGGER.exception("request failed for frame=%s", frame_for_send.frame_id)
                continue

            recv_ts_ms = now_ms()
            recv_monotonic_ms = monotonic_ms()
            request_total_ms = recv_monotonic_ms - request_start_monotonic_ms
            client_timing = replace(
                frame_for_send.client_timing,
                recv_ts_ms=recv_ts_ms,
                request_total_ms=request_total_ms,
                roundtrip_ms=request_total_ms,
                end_to_end_ms=recv_monotonic_ms - frame_for_send.capture_monotonic_ms,
            )
            snapshot = LatestResultSnapshot(
                frame_id=frame_for_send.frame_id,
                transport=transport_response.transport,
                result=transport_response.result,
                client_timing=client_timing,
                server_timing=extract_server_timing(transport_response.result),
            )
            self._latest_result = snapshot
            try:
                self._result_writer.save(snapshot)
            except Exception:
                LOGGER.exception("failed to save JSON result for frame=%s", frame_for_send.frame_id)
            if self._overlay_writer is not None:
                try:
                    self._overlay_writer.write(
                        frame_for_send,
                        snapshot,
                        goal_x=self._config.goal_x,
                        goal_y=self._config.goal_y,
                    )
                except Exception:
                    LOGGER.exception(
                        "failed to write overlay video frame=%s", frame_for_send.frame_id
                    )
            log_frame_result(
                frame_id=frame_for_send.frame_id,
                transport=transport_response.transport,
                result=transport_response.result,
                client_timing=client_timing,
                show_stats=self._config.show_stats,
            )

    def _wait_for_next_send_slot(self) -> None:
        if self._config.send_fps <= 0:
            return
        now_monotonic = time.monotonic()
        if now_monotonic < self._next_send_deadline:
            time.sleep(self._next_send_deadline - now_monotonic)
        interval = 1.0 / self._config.send_fps
        self._next_send_deadline = max(self._next_send_deadline + interval, time.monotonic())


class CaptureWorker(threading.Thread):
    def __init__(
        self,
        config: ClientConfig,
        ros_reader: "RosCameraReader",
        stop_event: threading.Event,
    ) -> None:
        super().__init__(name="capture-worker", daemon=True)
        self._config = config
        self._ros_reader = ros_reader
        self._stop_event = stop_event

    def run(self) -> None:
        self._ros_reader.start()
        while not self._stop_event.is_set():
            self._ros_reader.spin_once()


def build_transport(config: ClientConfig) -> TransportClient:
    if config.transport == "http_fast":
        from .transport_http_fast import HttpFastTransport

        return HttpFastTransport(config)
    if config.transport == "zmq":
        from .transport_zmq import ZmqTransport

        return ZmqTransport(config)
    raise ValueError(f"unsupported transport: {config.transport}")


def main() -> int:
    configure_logging()
    config = parse_args()
    from .camera_ros import RosCameraReader
    from .overlay_video import OverlayVideoWriter

    raw_buffer: LatestFrameBuffer[RawFrame] = LatestFrameBuffer()
    encoded_buffer: LatestFrameBuffer[EncodedFrame] = LatestFrameBuffer()
    stop_event = threading.Event()
    result_writer = ResultWriter(config.latest_json, config.save_json)
    overlay_writer = None
    if config.overlay_video is not None:
        overlay_fps = config.overlay_fps
        if overlay_fps <= 0:
            overlay_fps = config.send_fps if config.send_fps > 0 else 5.0
        overlay_writer = OverlayVideoWriter(config.overlay_video, overlay_fps)
    transport = build_transport(config)
    ros_reader = RosCameraReader(config, raw_buffer)
    capture_worker = CaptureWorker(config, ros_reader, stop_event)
    encode_worker = EncodeWorker(config, raw_buffer, encoded_buffer, stop_event)
    send_worker = SendWorker(
        config,
        encoded_buffer,
        transport,
        result_writer,
        overlay_writer,
        stop_event,
    )

    try:
        capture_worker.start()
        encode_worker.start()
        send_worker.start()
        LOGGER.info(
            "client started transport=%s send_fps=%s latest_frame_only=true queue_size=1",
            config.transport,
            config.send_fps,
        )
        while capture_worker.is_alive() and not stop_event.is_set():
            time.sleep(0.2)
    except KeyboardInterrupt:
        LOGGER.info("keyboard interrupt received, shutting down")
    finally:
        stop_event.set()
        raw_buffer.close()
        encoded_buffer.close()
        ros_reader.shutdown()
        capture_worker.join(timeout=2.0)
        encode_worker.join(timeout=2.0)
        send_worker.join(timeout=2.0)
        transport.close()
        if overlay_writer is not None:
            overlay_writer.close()
        LOGGER.info(
            "buffer stats raw=%s encoded=%s",
            raw_buffer.stats(),
            encoded_buffer.stats(),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
