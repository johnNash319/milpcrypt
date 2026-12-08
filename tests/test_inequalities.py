import json

import pytest

from milpcrypt.inequalities import (
    format_sbox_inequality,
    parse_sbox_inequalities,
)


def test_parse_expressions():
    text = """
    # thesis-style, constant on the left
    -x0 + x1 + x2 - x3 - y3 + 2 >= 0
    c7: 2 x0 - y1 <= 3      // LP-style label and <=
    Subject To
    \\ an LP comment
    3*x_1 + x7 >= 1
    """
    assert parse_sbox_inequalities(text, 4) == (
        ((-1, 1, 1, -1, 0, 0, 0, -1), 2),
        ((-2, 0, 0, 0, 0, 1, 0, 0), 3),
        ((0, 3, 0, 0, 0, 0, 0, 1), -1),
    )


def test_parse_numeric_rows_and_json():
    rows = ((1, 0, 0, 0, 0, 0, 0, -1), 2), ((0, 1, 1, 0, 0, 0, 0, 0), 0)
    assert parse_sbox_inequalities("1 0 0 0 0 0 0 -1 2\n0,1,1,0,0,0,0,0,0", 4) == rows
    as_lists = [list(coefficients) + [constant] for coefficients, constant in rows]
    assert parse_sbox_inequalities(json.dumps(as_lists), 4) == rows
    hull_json = {
        "inequalities": [
            {"coefficients": list(coefficients), "constant": constant}
            for coefficients, constant in rows
        ]
    }
    assert parse_sbox_inequalities(json.dumps(hull_json), 4) == rows
    hull_csv = (
        "facet_id,a0,a1,a2,a3,a4,a5,a6,a7,constant,num_cuts,cut_indices\n"
        "1,1,0,0,0,0,0,0,-1,2,3,1;2;3\n"
        "2,0,1,1,0,0,0,0,0,0,0,\n"
    )
    assert parse_sbox_inequalities(hull_csv, 4) == rows


def test_parse_file(tmp_path):
    path = tmp_path / "cuts.txt"
    path.write_text("x0 + y0 >= 0\n", encoding="utf-8")
    assert parse_sbox_inequalities(str(path), 4) == (
        ((1, 0, 0, 0, 1, 0, 0, 0), 0),
    )


@pytest.mark.parametrize(
    "text",
    [
        "",
        "x0 + x1 = 1",
        "x0 + z1 >= 1",
        "x0 + y4 >= 1",
        "x9 >= 0",
        "1 2 3",
        "x0 x1 >= 0",
        "3 >= 1",
    ],
)
def test_parse_rejects_bad_input(text):
    with pytest.raises(ValueError):
        parse_sbox_inequalities(text, 4)


def test_format_round_trip():
    inequality = ((-2, 0, 1, 0, 0, 3, 0, -1), 5)
    text = format_sbox_inequality(*inequality, 4)
    assert text == "-2 x0 + x2 + 3 y1 - y3 >= -5"
    assert parse_sbox_inequalities(text, 4) == (inequality,)
