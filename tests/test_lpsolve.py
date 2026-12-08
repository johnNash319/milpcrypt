import json

import pytest

pytest.importorskip("numpy")
pytest.importorskip("scipy")
pytest.importorskip("gurobipy")

from milpcrypt.cli import main
from milpcrypt.lpsolve import solve_lp_bytes, solve_lp_file
from milpcrypt.spn import SPN, SPNModel


def test_solve_exported_model(tmp_path):
    model = SPNModel(SPN.present(3), sbox_targets="other")
    lp_path = model.to_lp(tmp_path / "present_r3.lp")
    text = lp_path.read_text(encoding="utf-8")
    # The structural S-box constraints are named in the LP file.
    assert "zeroio_in_0_0:" in text
    assert "dbn_0_0:" in text
    assert "cut_0_0_0:" in text

    expected = model.solve(time_limit=30)
    result = solve_lp_file(lp_path, time_limit=30)
    assert result.is_optimal and result.has_solution
    assert result.sense == "minimize"
    assert result.objective == pytest.approx(expected.num_active_sboxes)
    assert result.num_vars == model.summary().num_vars
    assert result.num_constrs == model.summary().num_constrs

    # milpcrypt variable names are recognised as a characteristic.
    assert len(result.rounds) == 3
    assert result.sbox_bits == 4
    assert sum(len(item.active_sboxes) for item in result.rounds) == 4
    sbox = model.spn.sbox
    for item in result.rounds:
        assert len(item.state_in_hex) == 16
        for index, delta_in, delta_out in item.sbox_paths:
            assert index in item.active_sboxes
            assert sbox.is_possible(delta_in, delta_out)

    text = result.format_text()
    assert "Objective   : 4" in text
    assert "Round 3:" in text
    payload = json.loads(
        result.write_json(tmp_path / "solution.json").read_text(
            encoding="utf-8"
        )
    )
    assert payload["status"] == "OPTIMAL"
    assert len(payload["rounds"]) == 3
    sol = result.write_sol(tmp_path / "solution.sol").read_text(
        encoding="utf-8"
    )
    assert sol.startswith("# Objective value = 4")


def test_solve_plain_model_from_bytes():
    model = (
        "Maximize\n obj: 3 p + 2 q\nSubject To\n"
        " c1: p + q <= 4\n c2: p - q <= 1\n"
        "Bounds\n p <= 10\n q <= 10\nGenerals\n p q\nEnd\n"
    )
    result = solve_lp_bytes(model.encode("utf-8"), "toy.lp")
    assert result.source == "toy.lp"
    assert result.is_optimal
    assert result.sense == "maximize"
    assert result.objective == pytest.approx(10.0)
    assert dict(result.variables) == {"p": 2.0, "q": 2.0}
    assert result.rounds == ()


def test_infeasible_and_invalid_models(tmp_path):
    infeasible = (
        "Minimize\n obj: p\nSubject To\n c1: p >= 2\n c2: p <= 1\nEnd\n"
    )
    result = solve_lp_bytes(infeasible.encode("utf-8"), "bad.lp")
    assert not result.has_solution
    assert not result.is_optimal
    assert result.objective is None
    assert "No feasible solution" in result.format_text()

    with pytest.raises(ValueError, match="unsupported model file"):
        solve_lp_bytes(b"whatever", "model.txt")
    with pytest.raises(ValueError, match="not found"):
        solve_lp_file(tmp_path / "missing.lp")
    broken = tmp_path / "broken.lp"
    broken.write_text("this is not an LP file\n", encoding="utf-8")
    with pytest.raises(ValueError, match="could not read"):
        solve_lp_file(broken)


def test_cli_solve_lp(tmp_path, capsys):
    lp_path = SPNModel(SPN.present(2)).to_lp(tmp_path / "present_r2.lp")
    json_path = tmp_path / "solution.json"
    sol_path = tmp_path / "solution.sol"
    code = main(
        [
            "solve-lp",
            str(lp_path),
            "--json",
            str(json_path),
            "--sol",
            str(sol_path),
            "--limit",
            "5",
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "Status      : OPTIMAL" in output
    assert "Objective   : 2" in output
    assert json_path.exists() and sol_path.exists()

    infeasible = tmp_path / "bad.lp"
    infeasible.write_text(
        "Minimize\n obj: p\nSubject To\n c1: p >= 2\n c2: p <= 1\nEnd\n",
        encoding="utf-8",
    )
    assert main(["solve-lp", str(infeasible)]) == 1
