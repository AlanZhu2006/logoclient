from __future__ import annotations

from abc import ABC, abstractmethod

from .types import EncodedFrame, TransportResponse


class TransportClient(ABC):
    @abstractmethod
    def reset(self, intrinsic: list[list[float]]) -> None:
        raise NotImplementedError

    @abstractmethod
    def infer(self, frame: EncodedFrame, goal_x: float, goal_y: float) -> TransportResponse:
        raise NotImplementedError

    @abstractmethod
    def close(self) -> None:
        raise NotImplementedError

