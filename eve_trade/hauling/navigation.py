from collections import defaultdict, deque
from math import floor
from typing import Iterable


class Navigation:
    def __init__(self, security: dict[int, float], gates: Iterable[tuple[int, int]]) -> None:
        self._security = security
        self._outbound: dict[int, list[int]] = defaultdict(list)
        self._inbound: dict[int, list[int]] = defaultdict(list)
        for origin, destination in gates:
            self._outbound[origin].append(destination)
            self._inbound[destination].append(origin)

    def security(self, system_id: int) -> dict[str, str] | None:
        status = self._security.get(system_id)
        if status is None:
            return None
        category = "high" if status >= 0.45 else "low" if status > 0 else "null"
        tenths = floor(abs(status) * 10 + 0.5)
        displayed = max(1, tenths) if status > 0 else -tenths
        return {"value": f"{displayed / 10:.1f}", "category": category}

    def jumps(self, pairs: set[tuple[int, int]]) -> dict[tuple[int, int], int]:
        known = {(a, b) for a, b in pairs if a in self._security and b in self._security}
        reverse = len({a for a, _ in known}) > len({b for _, b in known})
        # Search backward from shared destinations (e.g. a trade hub) when that takes fewer searches.
        graph = self._inbound if reverse else self._outbound
        targets: dict[int, set[int]] = defaultdict(set)
        for a, b in known:
            start, end = (b, a) if reverse else (a, b)
            targets[start].add(end)
        jumps = {}
        for start, remaining in targets.items():
            queue = deque([(start, 0)])
            visited = {start}
            while queue and remaining:
                system, distance = queue.popleft()
                if system in remaining:
                    pair = (system, start) if reverse else (start, system)
                    jumps[pair] = distance
                    remaining.remove(system)
                for neighbor in graph.get(system, ()):
                    if neighbor not in visited:
                        visited.add(neighbor)
                        queue.append((neighbor, distance + 1))
        return jumps
