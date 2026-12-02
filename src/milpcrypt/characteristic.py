"""Exact differential-characteristic probability helpers."""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Iterable, Sequence

from .sbox import SBox


def sbox_path_probability(
    sbox: SBox, delta_in: int, delta_out: int
) -> Fraction:
    """Probability of a specific S-box input/output difference pair."""
    if not 0 <= delta_in < sbox.size or not 0 <= delta_out < sbox.size:
        raise ValueError("S-box differences are out of range")
    count = sbox.difference_count(delta_in, delta_out)
    if delta_in == 0 and delta_out == 0:
        return Fraction(1, 1)
    if count <= 0:
        raise ValueError(
            f"impossible S-box path {delta_in:#x} -> {delta_out:#x}"
        )
    return Fraction(count, 1 << sbox.bits)


def characteristic_probability(
    sbox: SBox, paths: Iterable[tuple[int, int]]
) -> Fraction:
    """Product of S-box path probabilities for one characteristic."""
    probability = Fraction(1, 1)
    for delta_in, delta_out in paths:
        probability *= sbox_path_probability(sbox, delta_in, delta_out)
    return probability


def log2_probability(probability: Fraction) -> float:
    """Return log2(probability) without underflowing for tiny probabilities."""
    if probability <= 0:
        raise ValueError("probability must be positive")
    return math.log2(probability.numerator) - math.log2(
        probability.denominator
    )


def format_probability(probability: Fraction) -> str:
    """Human-readable exact/decimal/log2 representation."""
    if probability == 1:
        return "1"
    log2_value = log2_probability(probability)
    return (
        f"{probability.numerator}/{probability.denominator} "
        f"≈ {float(probability):.3e} = 2^{log2_value:.2f}"
    )


def paths_from_rounds(
    round_paths: Sequence[Sequence[tuple[int, int]]],
) -> list[tuple[int, int]]:
    """Flatten selected S-box paths from several rounds."""
    return [
        path
        for round_items in round_paths
        for path in round_items
        if path[0] != 0 or path[1] != 0
    ]
