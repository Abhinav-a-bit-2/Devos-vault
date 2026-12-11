"""Bounded graph walks shared by downstream impact and the paper navigator."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from devos.ports import Storage

# One walk step: the relations to follow and the direction. "in" moves from an edge's object to its
# subject (who points at me), "out" from subject to object (what I point at).
Step = tuple[tuple[str, ...], str]

PER_NODE_EDGES = 200
MAX_EDGES = 1000


@dataclass
class Walk:
    distances: dict[str, int]
    edges: dict[str, dict[str, Any]] = field(default_factory=dict)
    truncated: bool = False


def walk(store: Storage, roots: dict[str, int], steps: tuple[Step, ...], *, depth: int, limit: int) -> Walk:
    """Breadth-first walk from ``roots`` (entity -> starting distance) up to ``depth``.

    Stops adding entities at ``limit`` and edges at 1000, reading at most 200 edges per entity and
    step, and marks the result truncated when any bound cut it short. Cycles are visited once.
    """
    result = Walk(dict(roots))
    frontier = sorted(roots, key=lambda entity_id: (roots[entity_id], entity_id))
    start = min(roots.values(), default=0)
    for level in range(start + 1, depth + 1):
        following: list[str] = []
        for current in frontier:
            for relations, direction in steps:
                rows = store.walk_edges(current, relations, direction, limit=PER_NODE_EDGES + 1)
                if len(rows) > PER_NODE_EDGES:
                    result.truncated = True
                for edge in rows:
                    other = edge["subject_id"] if direction == "in" else edge["object_id"]
                    if other not in result.distances:
                        if len(result.distances) >= limit:
                            result.truncated = True
                            continue
                        result.distances[other] = level
                        following.append(other)
                    if len(result.edges) >= MAX_EDGES and edge["id"] not in result.edges:
                        result.truncated = True
                    else:
                        result.edges[edge["id"]] = edge
        frontier = following
        if not frontier:
            break
    return result
