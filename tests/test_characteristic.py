from fractions import Fraction

import pytest

from milpcrypt import get_preset
from milpcrypt.characteristic import (
    characteristic_probability,
    format_probability,
    log2_probability,
    sbox_path_probability,
)


def test_sbox_path_probability():
    sbox = get_preset("present")
    assert sbox_path_probability(sbox, 0, 0) == Fraction(1, 1)
    assert sbox_path_probability(sbox, 1, 3) == Fraction(4, 16)
    assert sbox_path_probability(sbox, 1, 7) == Fraction(4, 16)

    with pytest.raises(ValueError, match="impossible"):
        sbox_path_probability(sbox, 1, 0)


def test_characteristic_probability_and_format():
    sbox = get_preset("present")
    probability = characteristic_probability(
        sbox,
        [(1, 3), (1, 7), (0, 0)],
    )
    assert probability == Fraction(1, 16)
    assert log2_probability(probability) == pytest.approx(-4.0)
    text = format_probability(probability)
    assert "1/16" in text
    assert "2^-4.00" in text
    assert format_probability(Fraction(1, 1)) == "1"
