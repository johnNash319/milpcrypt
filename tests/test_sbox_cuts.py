import json

import pytest

pytest.importorskip("numpy")
pytest.importorskip("scipy")
pytest.importorskip("gurobipy")

from gurobipy import GRB

from milpcrypt import SBox, get_preset
from milpcrypt.cli import main
from milpcrypt.spn import (
    SPN,
    SPNModel,
    build_sbox_cut_set,
    custom_sbox_cut_set,
    impossible_paths_in,
)

# The six logical-condition inequalities for the PRESENT S-box printed in
# the thesis (section 2.3.5.1).  They are valid but cut only part of the
# impossible paths.
THESIS_LOGICAL = """
-x0 + x1 + x2 - x3 - y3 + 2 >= 0
x0 + x1 + x2 - x3 + y3 >= 0
-x0 + x1 + x2 + x3 + y3 >= 0
x3 + y0 + y1 + y2 - y3 >= 0
x3 + y0 - y1 + y2 + y3 >= 0
-x3 + y0 - y1 + y2 - y3 + 2 >= 0
"""


def _assert_exact_single_sbox(sbox, **model_options):
    """One-S-box model: feasible exactly for the possible paths."""
    bits = sbox.bits
    spn = SPN(
        name="one-sbox", sbox=sbox, permutation=tuple(range(bits)), rounds=1
    )
    model = SPNModel(spn, **model_options)
    model.model.Params.OutputFlag = 0
    for delta_in in range(1, sbox.size):
        for delta_out in range(sbox.size):
            for bit_index in range(bits):
                variable = model.state[0][bit_index]
                variable.LB = variable.UB = (delta_in >> bit_index) & 1
                variable = model.sbox_out[0][bit_index]
                variable.LB = variable.UB = (delta_out >> bit_index) & 1
            model.model.optimize()
            feasible = model.model.Status == GRB.OPTIMAL
            assert feasible == sbox.is_possible(delta_in, delta_out), (
                delta_in,
                delta_out,
            )


@pytest.mark.parametrize(
    ("key", "zero_io", "low_weight", "other", "cutting", "selected"),
    [
        ("present", 30, 16, 113, 297, 18),
        ("prince", 30, 0, 120, 276, 22),
        ("prince-inverse", 30, 0, 120, 276, 22),
        ("klein", 30, 0, 120, 287, 20),
    ],
)
def test_thesis_filtered_cut_counts(
    key, zero_io, low_weight, other, cutting, selected
):
    cut_set = build_sbox_cut_set(
        get_preset(key), selection="milp", targets="other"
    )
    assert cut_set.targets == "other"
    assert cut_set.num_zero_io_impossibles == zero_io
    assert cut_set.num_low_weight_impossibles == low_weight
    assert cut_set.num_other_impossibles == other
    assert cut_set.num_target_impossibles == other
    assert cut_set.total_cutting_facets == cutting
    assert cut_set.num_selected == selected
    assert cut_set.is_exact

    everything = build_sbox_cut_set(
        get_preset(key), selection="milp", targets="all"
    )
    assert cut_set.num_selected <= everything.num_selected


@pytest.mark.parametrize("key", ["present", "klein"])
@pytest.mark.parametrize("selection", ["milp", "greedy"])
def test_thesis_filtered_model_is_exact(key, selection):
    _assert_exact_single_sbox(
        get_preset(key), sbox_inequalities=selection, sbox_targets="other"
    )


def test_thesis_filtered_present_10_rounds():
    model = SPNModel(SPN.present(10), sbox_targets="other", window_size=5)
    summary = model.summary()
    assert summary.sbox_targets == "other"
    assert summary.sbox_selected_facets == 18
    assert summary.sbox_uncovered_impossibles == 0
    assert "thesis targets: 113 of 159" in summary.format_text()
    solution = model.solve(time_limit=60)
    assert solution.is_optimal
    assert solution.num_active_sboxes == 20
    assert impossible_paths_in(solution, model.spn.sbox) == ()


def test_custom_cut_set_round_trip(tmp_path):
    sbox = get_preset("present")
    reduced = build_sbox_cut_set(sbox, selection="milp", targets="other")
    path = reduced.write(tmp_path / "cuts.txt")

    custom = custom_sbox_cut_set(sbox, str(path))
    assert custom.targets == "custom"
    assert custom.selection == "custom"
    assert [
        (item.coefficients, item.constant) for item in custom.inequalities
    ] == [(item.coefficients, item.constant) for item in reduced.inequalities]
    assert custom.is_exact
    _assert_exact_single_sbox(sbox, sbox_inequalities=custom)

    payload = custom.to_dict()
    assert payload["num_selected"] == 18
    assert payload["uncovered"] == []
    assert len(payload["inequalities"]) == 18


def test_custom_cut_set_reports_uncovered_paths():
    sbox = get_preset("present")
    custom = custom_sbox_cut_set(sbox, THESIS_LOGICAL)
    assert custom.num_selected == 6
    assert not custom.is_exact
    assert len(custom.uncovered) == 82
    assert all(not sbox.is_possible(*path) for path in custom.uncovered)
    assert "82 impossible paths NOT cut" in custom.describe()

    # The relaxed model still solves; any impossible transition it uses is
    # reported.
    model = SPNModel(SPN.present(2), sbox_inequalities=custom)
    assert model.summary().sbox_uncovered_impossibles == 82
    assert "WARNING" in model.summary().format_text()
    solution = model.solve(time_limit=30)
    assert solution.num_active_sboxes <= 2
    for round_number, sbox_index, delta_in, delta_out in impossible_paths_in(
        solution, sbox
    ):
        assert not sbox.is_possible(delta_in, delta_out)


def test_custom_cut_set_rejects_invalid_inequalities():
    sbox = get_preset("present")
    with pytest.raises(ValueError, match="removes the possible path"):
        custom_sbox_cut_set(sbox, "x0 + x1 >= 1")
    with pytest.raises(ValueError, match="coefficients"):
        custom_sbox_cut_set(sbox, [((1, 0, 0), 0)])


def test_model_rejects_cut_set_of_another_sbox():
    # A cut set belongs to one S-box: neither another width nor another
    # S-box of the same width may use it.
    three_bit = custom_sbox_cut_set(
        SBox([0, 1, 3, 6, 7, 4, 5, 2]), "x0 + x1 + x2 + y0 + y1 + y2 >= 0"
    )
    with pytest.raises(ValueError, match="3-bit"):
        SPNModel(SPN.present(1), sbox_inequalities=three_bit)
    klein = build_sbox_cut_set(get_preset("klein"), selection="greedy")
    with pytest.raises(ValueError, match="KLEIN"):
        SPNModel(SPN.present(1), sbox_inequalities=klein)


def test_cli_sbox_cuts(tmp_path, capsys):
    text_path = tmp_path / "cuts.txt"
    json_path = tmp_path / "cuts.json"
    code = main(
        [
            "sbox-cuts",
            "present",
            "--output",
            str(text_path),
            "--json",
            str(json_path),
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "Selected inequalities     : 18" in output
    assert "other                   : 113" in output
    assert json.loads(json_path.read_text(encoding="utf-8"))["targets"] == "other"

    code = main(["sbox-cuts", "present", "--file", str(text_path)])
    assert code == 0
    output = capsys.readouterr().out
    assert "Inequalities supplied     : 18" in output
    assert "Impossible paths NOT cut  : 0" in output

    code = main(["sbox-cuts", "present", "--targets", "all"])
    assert code == 0
    assert "Selected inequalities     : 21" in capsys.readouterr().out


def test_cli_active_sboxes_with_thesis_targets_and_file(tmp_path, capsys):
    cuts_path = tmp_path / "used.txt"
    code = main(
        [
            "active-sboxes",
            "--preset",
            "present",
            "--rounds",
            "3",
            "--sbox-targets",
            "other",
            "--sbox-cuts-out",
            str(cuts_path),
            "--time-limit",
            "30",
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "thesis targets: 113 of 159" in output
    assert "Minimum/best active S-boxes: 4" in output
    assert cuts_path.exists()

    code = main(
        [
            "active-sboxes",
            "--preset",
            "present",
            "--rounds",
            "3",
            "--sbox-inequality-file",
            str(cuts_path),
            "--time-limit",
            "30",
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "custom (18 inequalities)" in output
    assert "Minimum/best active S-boxes: 4" in output


# Boura and Coggia's extended reduction.  With all impossible paths as
# targets the counts are those of the thesis's Table 2.5 (17 / 19 / 19 / 19);
# combined with the thesis filter they are the thesis's own 15 / 18 / 18 / 18.
@pytest.mark.parametrize(
    ("key", "targets", "extension_k", "selected"),
    [
        ("present", "all", 2, 17),
        ("present", "other", 2, 15),
        ("prince", "all", 2, 19),
        ("prince", "other", 2, 18),
        ("prince-inverse", "all", 2, 19),
        ("prince-inverse", "other", 2, 18),
        ("klein", "all", 2, 19),
        ("klein", "other", 2, 18),
        ("prince", "all", 3, 18),
    ],
)
def test_extended_reduction_counts(key, targets, extension_k, selected):
    sbox = get_preset(key)
    cut_set = build_sbox_cut_set(
        sbox, selection="extended", targets=targets, extension_k=extension_k
    )
    assert cut_set.selection == "extended"
    assert cut_set.extension_k == extension_k
    assert cut_set.num_selected == selected
    assert cut_set.num_extension_sets > 0
    assert cut_set.num_candidates >= selected
    assert cut_set.is_exact
    assert f"extended k={extension_k}" in cut_set.describe()

    # Never worse than the plain set cover of the hull facets.
    plain = build_sbox_cut_set(sbox, selection="milp", targets=targets)
    assert cut_set.num_selected <= plain.num_selected

    # Every inequality holds for all possible paths.
    for inequality in cut_set.inequalities:
        for item in sbox.possible_differentials():
            vector = [int(bit) for bit in item.delta_in_bin + item.delta_out_bin]
            assert inequality.evaluate(vector) >= 0


@pytest.mark.parametrize("targets", ["all", "other"])
def test_extended_reduction_model_is_exact(targets):
    _assert_exact_single_sbox(
        get_preset("present"),
        sbox_inequalities="extended",
        sbox_targets=targets,
    )


def test_extended_reduction_present_10_rounds():
    model = SPNModel(
        SPN.present(10),
        sbox_inequalities="extended",
        sbox_targets="other",
        window_size=5,
    )
    summary = model.summary()
    assert summary.sbox_selected_facets == 15
    assert summary.sbox_uncovered_impossibles == 0
    solution = model.solve(time_limit=60)
    assert solution.is_optimal
    assert solution.num_active_sboxes == 20
    assert impossible_paths_in(solution, model.spn.sbox) == ()


def test_extended_reduction_rejects_bad_k():
    with pytest.raises(ValueError, match="extension_k"):
        build_sbox_cut_set(
            get_preset("present"), selection="extended", extension_k=4
        )


def test_cli_extended_reduction(capsys):
    assert main(["sbox-cuts", "present", "--selection", "extended"]) == 0
    output = capsys.readouterr().out
    assert "Extension (Boura-Coggia)" in output
    assert "Selected inequalities     : 15" in output

    code = main(
        [
            "active-sboxes",
            "--preset",
            "present",
            "--rounds",
            "3",
            "--sbox-inequalities",
            "extended",
            "--sbox-targets",
            "other",
            "--time-limit",
            "30",
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "extended k=2 (15 selected" in output
    assert "Minimum/best active S-boxes: 4" in output
