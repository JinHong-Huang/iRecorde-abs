from __future__ import annotations

import random
from pathlib import Path


class SequenceGenerationError(RuntimeError):
    pass


def _kuiper_statistic(sequence: list[int], states: int) -> float:
    counts = [0] * states
    for value in sequence:
        counts[value] += 1
    cumulative = 0
    maximum_plus = maximum_minus = 0.0
    for index, count in enumerate(counts):
        cumulative += count
        observed = cumulative / len(sequence)
        expected = (index + 1) / states
        maximum_plus = max(maximum_plus, observed - expected)
        maximum_minus = max(maximum_minus, expected - observed)
    return (maximum_plus + maximum_minus) * len(sequence) ** 0.5


def generate_simulator_sequence(
    figure_count: int, length: int, rng: random.Random, max_attempts: int = 500, kuiper_limit: float = 1.75
) -> tuple[int, ...]:
    """Generate the legacy FIG_NUM + 2 state stream and map its last two states to 8 and 9."""
    if figure_count not in (3, 4, 5, 6, 7, 8) or length <= 0 or max_attempts <= 0:
        raise ValueError("figure_count, length and max_attempts are invalid")
    states = figure_count + 2
    for _ in range(max_attempts):
        candidate = [rng.randrange(states) for _ in range(length)]
        if _kuiper_statistic(candidate, states) <= kuiper_limit:
            return tuple(value if value < figure_count else value + 8 - figure_count for value in candidate)
    raise SequenceGenerationError(f"No Kuiper-acceptable sequence after {max_attempts} attempts")


def read_examine_sequence(path: Path, figure_count: int, length: int) -> tuple[int, ...]:
    if length <= 0:
        raise ValueError("length must be positive")
    try:
        values = [int(float(token)) for token in path.read_text(encoding="utf-8").split()]
    except OSError as error:
        raise SequenceGenerationError(f"Cannot read symbol table: {path}") from error
    allowed = set(range(figure_count)) | {8, 9}
    filtered = [value for value in values if value in allowed]
    if len(filtered) < length:
        raise SequenceGenerationError(
            f"Symbol table provides {len(filtered)} usable symbols; {length} are required"
        )
    return tuple(filtered[:length])
