import json

import pytest

pytest.importorskip("numpy")
pytest.importorskip("scipy")
pytest.importorskip("gurobipy")

from milpcrypt import get_preset
from milpcrypt.cli import main
from milpcrypt.spn import (
    SPN,
    SPNModel,
    build_sbox_cut_set,
    parse_permutation,
)


def test_parse_permutation():
    assert parse_permutation("1,2,0,3") == (1, 2, 0, 3)
    assert parse_permutation("1 2 0 3", convention="source") == (2, 0, 1, 3)


def test_spn_validation():
    with pytest.raises(ValueError, match="rounds"):
        SPN.present(0)
    with pytest.raises(ValueError, match="bijection"):
        SPN(
            name="bad",
            sbox=SPN.present(1).sbox,
            permutation=(0, 0) + tuple(range(2, 64)),
            rounds=1,
        )
    with pytest.raises(ValueError, match="only PRESENT"):
        SPN.from_preset("prince", 1)


@pytest.mark.parametrize(
    ("key", "cutting", "selected"),
    [
        ("present", 311, 21),
        ("prince", 284, 22),
        ("prince-inverse", 284, 22),
        ("klein", 295, 21),
    ],
)
def test_sasaki_cut_counts(key, cutting, selected):
    cut_set = build_sbox_cut_set(
        get_preset(key), selection="milp"
    )
    assert cut_set.total_cutting_facets == cutting
    assert cut_set.num_selected == selected


def test_one_round_model_and_characteristic(tmp_path):
    spn = SPN.present(1)
    model = SPNModel(spn)
    summary = model.summary()
    assert summary.rounds == 1
    assert summary.block_bits == 64
    assert summary.num_sboxes == 16
    assert summary.sbox_cutting_facets == 311
    assert summary.sbox_selected_facets == 21

    lp_path = model.to_lp(tmp_path / "present_r1.lp")
    assert lp_path.exists()
    assert "Minimize" in lp_path.read_text(encoding="utf-8")

    solution = model.solve(time_limit=30)
    assert solution.is_optimal
    assert solution.num_active_sboxes == 1
    assert solution.active_per_round == (1,)
    assert any(solution.plaintext_difference)
    assert any(solution.ciphertext_difference)

    round_one = solution.round_data[0]
    assert round_one.active_count == 1
    assert len(round_one.active_sboxes) == 1
    for index, (delta_in, delta_out) in enumerate(round_one.sbox_paths):
        assert spn.sbox.is_possible(delta_in, delta_out)
        if index in round_one.active_sboxes:
            assert delta_in != 0
            assert delta_out != 0
        else:
            assert (delta_in, delta_out) == (0, 0)

    for index in range(64):
        assert (
            round_one.next_state[spn.permutation[index]]
            == round_one.state_out[index]
        )

    text = solution.format_text()
    assert "Minimum/best active S-boxes: 1" in text
    assert "Round 1" in text

    json_path = solution.write_json(tmp_path / "present_r1.json")
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["num_active_sboxes"] == 1
    assert payload["round_data"][0]["active_count"] == 1


def test_custom_spn_model():
    sbox = get_preset("present")
    spn = SPN(
        name="custom-16bit",
        sbox=sbox,
        permutation=tuple(range(16)),
        rounds=1,
    )
    solution = SPNModel(spn).solve(time_limit=30)
    assert solution.spn_name == "custom-16bit"
    assert solution.block_bits == 16
    assert solution.num_sboxes == 4
    assert solution.num_active_sboxes == 1


def test_present_10_round_window_proof():
    spn = SPN.present(10)
    model = SPNModel(spn, window_size=5)
    summary = model.summary()
    assert summary.window_size == 5
    assert summary.window_lower_bound == 10
    assert summary.window_constraints == 6

    solution = model.solve(time_limit=60)
    assert solution.is_optimal
    assert solution.num_active_sboxes == 20
    assert sum(solution.active_per_round) == 20
    assert all(count >= 1 for count in solution.active_per_round)


def test_cli_active_sboxes(tmp_path, capsys):
    lp_path = tmp_path / "present_r1.lp"
    json_path = tmp_path / "present_r1.json"
    code = main(
        [
            "active-sboxes",
            "--preset",
            "present",
            "--rounds",
            "1",
            "--lp",
            str(lp_path),
            "--json",
            str(json_path),
            "--time-limit",
            "30",
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "Minimum/best active S-boxes: 1" in output
    assert "OPTIMAL" in output
    assert lp_path.exists()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["solution"]["num_active_sboxes"] == 1


def test_cli_active_sboxes_build_only(tmp_path, capsys):
    lp_path = tmp_path / "present_r2.lp"
    code = main(
        [
            "active-sboxes",
            "--preset",
            "present",
            "--rounds",
            "2",
            "--build-only",
            "--lp",
            str(lp_path),
        ]
    )
    assert code == 0
    assert "SPN model summary" in capsys.readouterr().out
    assert lp_path.exists()
