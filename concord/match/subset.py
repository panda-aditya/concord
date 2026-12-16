"""Bounded subset-sum search over settlement amounts.

Behind a small interface (`SubsetFinder`) so a compiled implementation can replace this one if
profiling ever justifies it. The search is exact over integer paise and deterministic: the same
candidates in any order give the same solutions in the same order.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SubsetSearch:
    solutions: tuple[tuple[str, ...], ...]
    """Each solution is a tuple of candidate ids, sorted. Solutions are sorted too."""
    complete: bool
    """False if the search stopped early (solution or work cap). An incomplete search with one
    solution must not be treated as unique."""


class SubsetFinder(Protocol):
    def __call__(
        self,
        target: int,
        candidates: Sequence[tuple[str, int]],
        *,
        min_size: int,
        max_size: int,
        max_solutions: int,
        max_nodes: int,
        slack: int = 0,
    ) -> SubsetSearch: ...


def find_subsets(
    target: int,
    candidates: Sequence[tuple[str, int]],
    *,
    min_size: int = 1,
    max_size: int = 6,
    max_solutions: int = 8,
    max_nodes: int = 200_000,
    slack: int = 0,
) -> SubsetSearch:
    """Subsets of `candidates` (`(id, amount)`, amounts > 0) whose amounts sum to between
    `target` and `target + slack` (exactly `target` by default).

    Depth-first over candidates sorted by amount (largest first) then id, pruned by the sum of
    what's left. Stops after `max_solutions` solutions or `max_nodes` visited nodes, and
    reports itself incomplete when the `max_size` cap cut off a branch that could still reach
    the target, so a capped search is never mistaken for a unique answer.
    """
    if slack < 0:
        raise ValueError("slack must be non-negative")
    if any(amount <= 0 for _, amount in candidates):
        raise ValueError("subset candidates must have positive amounts")
    items = sorted(candidates, key=lambda c: (-c[1], c[0]))
    suffix = [0] * (len(items) + 1)
    for i in range(len(items) - 1, -1, -1):
        suffix[i] = suffix[i + 1] + items[i][1]

    solutions: list[tuple[str, ...]] = []
    chosen: list[str] = []
    nodes = 0
    stopped = False

    def visit(start: int, remaining: int) -> None:
        """`remaining` is target minus the chosen sum; a solution has -slack <= remaining <= 0."""
        nonlocal nodes, stopped
        if stopped:
            return
        nodes += 1
        if nodes > max_nodes or len(solutions) >= max_solutions:
            stopped = True
            return
        if remaining <= 0 and len(chosen) >= min_size:
            solutions.append(tuple(sorted(chosen)))
        if suffix[start] < remaining:
            return
        if len(chosen) >= max_size:
            if remaining + slack > 0 and any(a <= remaining + slack for _, a in items[start:]):
                # A larger set might still fit; the size cap hides it, so the search can't
                # claim to have seen every solution.
                stopped = True
            return
        for i in range(start, len(items)):
            item_id, amount = items[i]
            if amount > remaining + slack:
                continue
            if suffix[i] < remaining:
                return
            chosen.append(item_id)
            visit(i + 1, remaining - amount)
            chosen.pop()
            if stopped:
                return

    if target > 0:
        visit(0, target)
    if len(solutions) >= max_solutions:
        stopped = True
    return SubsetSearch(solutions=tuple(sorted(solutions)), complete=not stopped)
