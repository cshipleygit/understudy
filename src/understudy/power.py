"""GPU energy of a local run (SPEC §8.3): `nvidia-smi` power draw, sampled once a second.

Only the GPU is measured, so the figure is a lower bound on the run's electricity. It
covers the whole agent loop, including the time the model waits on tool calls. If the
reading isn't available the run still happens and records no energy (never a guess).
"""

from __future__ import annotations

import itertools
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from types import TracebackType
from typing import Self

PowerReader = Callable[[], float | None]


def read_gpu_watts() -> float | None:
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return None
    try:
        res = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [exe, "--query-gpu=power.draw", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        return float(res.stdout.strip().splitlines()[0])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return None


class PowerSampler:
    """`with PowerSampler() as p: ...`, then `p.summary()`."""

    def __init__(self, read: PowerReader = read_gpu_watts, interval_s: float = 1.0) -> None:
        self._read = read
        self._interval = interval_s
        self._samples: list[tuple[float, float]] = []  # (monotonic seconds, watts)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _sample(self) -> None:
        watts = self._read()
        if watts is not None:
            self._samples.append((time.monotonic(), watts))

    def _loop(self) -> None:
        due = time.monotonic()
        while not self._stop.is_set():
            self._sample()
            due += self._interval
            self._stop.wait(max(0.0, due - time.monotonic()))

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._stop.set()
        self._thread.join(timeout=10)
        self._sample()  # closes the last interval

    def summary(self) -> dict[str, float] | None:
        """Energy by the trapezoid rule over the samples; None with fewer than two."""
        s = self._samples
        if len(s) < 2:
            return None
        joules = sum((t1 - t0) * (w0 + w1) / 2 for (t0, w0), (t1, w1) in itertools.pairwise(s))
        span = s[-1][0] - s[0][0]
        return {
            "wh": round(joules / 3600, 4),
            "mean_w": round(joules / span, 1) if span > 0 else 0.0,
            "samples": len(s),
        }
