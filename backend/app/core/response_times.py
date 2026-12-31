"""How long the latest requests took, kept in the memory of this process."""

from collections import deque
from datetime import UTC, datetime

import numpy as np

from app.schemas.performance import ResponseTimes, RouteTimes

KEPT = 1_000


class RecentRequests:
    """Used only by the event loop, one request at a time, so it needs no lock.

    The number of endpoints is fixed, so the memory is too. With several API processes, each would
    know only its own requests, and a system for metrics would have to take over.
    """

    def __init__(self) -> None:
        self._since = datetime.now(UTC)
        self._found: dict[tuple[str, str], deque[tuple[float, bool]]] = {}

    def add(self, method: str, route: str, ms: float, failed: bool) -> None:
        self._found.setdefault((route, method), deque(maxlen=KEPT)).append((ms, failed))

    def summary(self) -> ResponseTimes:
        routes = []
        for (route, method), requests in self._found.items():
            p50, p95, p99 = np.percentile([ms for ms, _ in requests], [50, 95, 99])
            routes.append(
                RouteTimes(
                    method=method,
                    route=route,
                    requests=len(requests),
                    server_errors=sum(failed for _, failed in requests),
                    p50_ms=round(p50, 1),
                    p95_ms=round(p95, 1),
                    p99_ms=round(p99, 1),
                )
            )
        routes.sort(key=lambda r: (-r.p95_ms, r.route, r.method))
        return ResponseTimes(since=self._since, kept=KEPT, routes=routes)
