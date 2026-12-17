"""Local agents. An agent receives a public observation, never a game handle."""

from dataclasses import dataclass

STRATEGIES = ("hybrid", "mcts", "ppo", "heuristic")
DEFAULT_SIMS = 1536


@dataclass(frozen=True)
class Decision:
    picks: list[int]
    # Diagnostics are optional, so simple policies don't need a search backend.
    simulations: int = 0
    nodes: int = 0
    elapsed_ms: float = 0
    visits: tuple[int, ...] = ()
    values: tuple[float, ...] = ()
    branches: int = 0
