import pytest

from milpcrypt import get_preset
from milpcrypt.propagation import (
    OutputRule,
    choose_output_difference,
    propagate_input_difference,
)


def test_choose_output_difference():
    sbox = get_preset("present")
    assert choose_output_difference(sbox, 0, OutputRule.MAX_PROBABILITY) == 0
    assert choose_output_difference(sbox, 1, OutputRule.MAX_PROBABILITY) == 3
    assert choose_output_difference(sbox, 1, OutputRule.LOWEST_WEIGHT) == 3
    assert choose_output_difference(sbox, 1, OutputRule.FIRST) == 3


def test_present_propagation_from_one_active_sbox():
    sbox = get_preset("present")
    permutation = tuple((16 * i) % 63 for i in range(63)) + (63,)
    input_bits = (0, 0, 0, 1) + (0,) * 60
    result = propagate_input_difference(
        sbox,
        permutation,
        input_difference=input_bits,
        rounds=4,
        rule=OutputRule.MAX_PROBABILITY,
        name="PRESENT",
    )
    assert result.rounds == 4
    assert result.round_data[0].active_sboxes == (0,)
    assert result.total_active_sboxes == sum(result.active_per_round)
    assert result.total_active_sboxes >= 1

    for index, item in enumerate(result.round_data):
        assert len(item.sbox_paths) == 16
        for delta_in, delta_out in item.sbox_paths:
            assert sbox.is_possible(delta_in, delta_out)
        if index + 1 < len(result.round_data):
            expected_next = [0] * 64
            for source, bit in enumerate(item.state_out):
                expected_next[permutation[source]] = bit
            assert result.round_data[index + 1].state_in == tuple(expected_next)

    expected_ciphertext = [0] * 64
    for source, bit in enumerate(result.round_data[-1].state_out):
        expected_ciphertext[permutation[source]] = bit
    assert result.ciphertext_difference == tuple(expected_ciphertext)
