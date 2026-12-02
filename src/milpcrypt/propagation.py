"""Deterministic differential propagation from an input difference.

Given an input state difference and an S-box output-selection rule, this
module builds a complete differential characteristic for a bit-permutation
SPN.  This is intentionally interactive and deterministic: an S-box input
difference generally has several possible output differences, so the chosen
rule selects one possible S-box path at every active S-box.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Sequence

from .sbox import SBox


class OutputRule(str, Enum):
    MAX_PROBABILITY = "max_probability"
    LOWEST_WEIGHT = "lowest_weight"
    FIRST = "first"

    @property
    def label(self) -> str:
        return {
            OutputRule.MAX_PROBABILITY: "Most probable output",
            OutputRule.LOWEST_WEIGHT: "Lowest output weight",
            OutputRule.FIRST: "First possible output",
        }[self]


def _bits_to_int(bits: Sequence[int]) -> int:
    value = 0
    for bit in bits:
        value = (value << 1) | (1 if int(bit) else 0)
    return value


def choose_output_difference(
    sbox: SBox, delta_in: int, rule: OutputRule | str
) -> int:
    """Choose one possible S-box output difference for ``delta_in``."""
    if delta_in == 0:
        return 0
    rule = OutputRule(rule)
    candidates = [
        (delta_out, count)
        for delta_out, count in enumerate(sbox.ddt[delta_in])
        if count > 0
    ]
    if not candidates:
        raise ValueError(
            f"no possible output for S-box input difference {delta_in:#x}"
        )

    if rule is OutputRule.MAX_PROBABILITY:
        chosen, _ = max(
            candidates,
            key=lambda item: (item[1], -item[0].bit_count(), -item[0]),
        )
    elif rule is OutputRule.LOWEST_WEIGHT:
        chosen, _ = min(
            candidates,
            key=lambda item: (item[0].bit_count(), -item[1], item[0]),
        )
    else:
        chosen, _ = min(candidates, key=lambda item: item[0])
    return chosen


@dataclass(frozen=True)
class PropagationRound:
    round: int
    state_in: tuple[int, ...]
    state_out: tuple[int, ...]
    active_sboxes: tuple[int, ...]
    sbox_paths: tuple[tuple[int, int], ...]

    @property
    def active_count(self) -> int:
        return len(self.active_sboxes)


@dataclass(frozen=True)
class PropagationResult:
    name: str
    bits: int
    num_sboxes: int
    rounds: int
    permutation: tuple[int, ...]
    rule: OutputRule
    input_difference: tuple[int, ...]
    round_data: tuple[PropagationRound, ...]
    ciphertext_difference: tuple[int, ...]

    @property
    def block_bits(self) -> int:
        return self.bits * self.num_sboxes

    @property
    def total_active_sboxes(self) -> int:
        return sum(item.active_count for item in self.round_data)

    @property
    def active_per_round(self) -> tuple[int, ...]:
        return tuple(item.active_count for item in self.round_data)

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "bits": self.bits,
            "num_sboxes": self.num_sboxes,
            "rounds": self.rounds,
            "permutation": list(self.permutation),
            "rule": self.rule.value,
            "input_difference": list(self.input_difference),
            "ciphertext_difference": list(self.ciphertext_difference),
            "total_active_sboxes": self.total_active_sboxes,
            "active_per_round": list(self.active_per_round),
            "round_data": [
                {
                    "round": item.round,
                    "state_in": list(item.state_in),
                    "state_out": list(item.state_out),
                    "active_sboxes": list(item.active_sboxes),
                    "active_count": item.active_count,
                    "sbox_paths": [list(path) for path in item.sbox_paths],
                }
                for item in self.round_data
            ],
        }


def propagate_input_difference(
    sbox: SBox,
    permutation: Sequence[int],
    *,
    input_difference: Sequence[int],
    rounds: int,
    rule: OutputRule | str = OutputRule.MAX_PROBABILITY,
    name: str = "custom",
) -> PropagationResult:
    """Propagate an input difference deterministically through the SPN."""
    if not sbox.is_permutation:
        raise ValueError("propagation requires a permutation S-box")
    if rounds < 1:
        raise ValueError("rounds must be at least 1")
    rule = OutputRule(rule)
    bits = sbox.bits
    permutation = tuple(int(value) for value in permutation)
    if len(permutation) == 0 or len(permutation) % bits:
        raise ValueError("permutation length must be a non-zero multiple of bits")
    num_sboxes = len(permutation) // bits
    block_bits = bits * num_sboxes
    if sorted(permutation) != list(range(block_bits)):
        raise ValueError("permutation must be a bijection of the block bits")

    input_bits = tuple(int(bit) for bit in input_difference)
    if len(input_bits) != block_bits:
        raise ValueError(
            f"input difference must have {block_bits} bits, got "
            f"{len(input_bits)}"
        )
    if any(bit not in (0, 1) for bit in input_bits):
        raise ValueError("input difference must contain only 0 and 1")

    state = input_bits
    round_data: list[PropagationRound] = []

    for round_index in range(1, rounds + 1):
        state_out = [0] * block_bits
        active: list[int] = []
        paths: list[tuple[int, int]] = []

        for sbox_index in range(num_sboxes):
            offset = sbox_index * bits
            delta_in = _bits_to_int(state[offset : offset + bits])
            delta_out = choose_output_difference(sbox, delta_in, rule)
            paths.append((delta_in, delta_out))
            if delta_in:
                active.append(sbox_index)
            for bit_index in range(bits):
                state_out[offset + bit_index] = (
                    delta_out >> (bits - 1 - bit_index)
                ) & 1

        next_state = [0] * block_bits
        for source in range(block_bits):
            next_state[permutation[source]] = state_out[source]

        round_data.append(
            PropagationRound(
                round=round_index,
                state_in=tuple(state),
                state_out=tuple(state_out),
                active_sboxes=tuple(active),
                sbox_paths=tuple(paths),
            )
        )
        state = tuple(next_state)

    return PropagationResult(
        name=name,
        bits=bits,
        num_sboxes=num_sboxes,
        rounds=rounds,
        permutation=permutation,
        rule=rule,
        input_difference=input_bits,
        round_data=tuple(round_data),
        ciphertext_difference=tuple(state),
    )
