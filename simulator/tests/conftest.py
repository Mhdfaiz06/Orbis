from datetime import datetime

import pytest

from simulator.clock import Clock
from simulator.world import World


class FakeReal:
    """Stands in for time.monotonic so tests control real time."""

    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


START = datetime(2026, 12, 18, 8, 0)


@pytest.fixture
def real():
    return FakeReal()


@pytest.fixture
def world(real):
    return World(Clock(start=START, real=real))
