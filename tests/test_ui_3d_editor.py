import pytest

pytest.importorskip("streamlit")
pytest.importorskip("pandas")
pytest.importorskip("plotly")

import pandas as pd

from milpcrypt.ui_3d_editor import (
    _bits_to_nibbles,
    _ciphertext_hex,
    _next_state,
    _output_from_selection,
    _present_structure,
    _row_to_bits,
    _sbox_value,
)

# Wang, "Differential Cryptanalysis of Reduced-Round PRESENT" (2008),
# Table 5, in the paper's numbering (x_0 is the least significant nibble):
# (S-box input, chosen S-box output, state after the pLayer).
PRESENT_ITERATIVE_4R = (
    ({0: 0x4, 3: 0x4}, {0: 0x5, 3: 0x5}, {0: 0x9, 8: 0x9}),
    ({0: 0x9, 8: 0x9}, {0: 0x4, 8: 0x4}, {8: 0x1, 10: 0x1}),
    ({8: 0x1, 10: 0x1}, {8: 0x9, 10: 0x9}, {2: 0x5, 14: 0x5}),
    ({2: 0x5, 14: 0x5}, {2: 0x1, 14: 0x1}, {0: 0x4, 3: 0x4}),
)


def _nonzero(bits, structure):
    values = {
        index: _sbox_value(bits, index, structure)
        for index in range(structure.num_sboxes)
    }
    return {index: value for index, value in values.items() if value}


def test_input_row_uses_present_numbering():
    structure = _present_structure(4)
    # Columns are shown most significant S-box first: S15 ... S0.
    cells = ["0"] * 16
    cells[15] = "4"  # S0
    cells[12] = "4"  # S3
    bits = _row_to_bits(pd.Series(cells), structure)
    assert _nonzero(bits, structure) == {0: 0x4, 3: 0x4}
    assert bits[2] == 1 and bits[14] == 1 and sum(bits) == 2
    assert _bits_to_nibbles(bits, structure) == cells
    assert _ciphertext_hex(bits, structure) == "0000000000004004"


def test_editor_reproduces_published_present_characteristic():
    structure = _present_structure(4)
    cells = ["0"] * 16
    cells[15] = "4"
    cells[12] = "4"
    state = _row_to_bits(pd.Series(cells), structure)

    for delta_in, delta_out, after_p in PRESENT_ITERATIVE_4R:
        assert _nonzero(state, structure) == delta_in
        for index, value in delta_in.items():
            assert structure.sbox.is_possible(value, delta_out[index])
        output = _output_from_selection(state, delta_out, structure)
        assert _nonzero(output, structure) == delta_out
        state = _next_state(output, structure.permutation)
        assert _nonzero(state, structure) == after_p
