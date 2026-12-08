import pytest

pytest.importorskip("plotly")

from milpcrypt.spn import RoundCharacteristic, SPNSolution
from milpcrypt.three_d import build_characteristic_figure


def _toy_solution():
    permutation = (4, 5, 6, 7, 0, 1, 2, 3)
    round_one = RoundCharacteristic(
        round=1,
        state_in=(1, 0, 0, 0, 0, 0, 0, 0),
        state_out=(1, 0, 0, 0, 0, 0, 0, 0),
        next_state=(0, 0, 0, 0, 1, 0, 0, 0),
        active_sboxes=(0,),
        sbox_paths=((1, 1), (0, 0)),
        active_count=1,
    )
    round_two = RoundCharacteristic(
        round=2,
        state_in=(0, 0, 0, 0, 1, 0, 0, 0),
        state_out=(0, 0, 0, 0, 1, 0, 0, 0),
        next_state=(1, 0, 0, 0, 0, 0, 0, 0),
        active_sboxes=(1,),
        sbox_paths=((0, 0), (1, 1)),
        active_count=1,
    )
    return SPNSolution(
        spn_name="toy-spn",
        rounds=2,
        bits=4,
        block_bits=8,
        num_sboxes=2,
        permutation=permutation,
        num_active_sboxes=2,
        active_per_round=(1, 1),
        plaintext_difference=round_one.state_in,
        ciphertext_difference=round_two.next_state,
        round_data=(round_one, round_two),
        status="OPTIMAL",
        is_optimal=True,
        mip_gap=0.0,
        best_bound=2.0,
        solve_time=0.0,
    )


def test_3d_wiring_figure():
    solution = _toy_solution()
    figure = build_characteristic_figure(
        solution,
        show_all_wires=True,
        show_inactive=True,
        show_labels=True,
    )
    assert figure.layout.height == 850
    assert len(figure.data) >= 5
    assert "toy-spn" in figure.layout.title.text
    assert figure.layout.scene.zaxis.ticktext == ("R1", "R2", "Ciphertext")
    assert figure.layout.scene.aspectmode == "data"
    names = {trace.name for trace in figure.data}
    assert "active difference wires" in names
    assert "active S-box" in names
    assert "Ciphertext" in names
    cube = next(trace for trace in figure.data if trace.name == "active S-box")
    assert cube.opacity == 1.0
    assert cube.lighting.specular == 0.0
    assert cube.lighting.fresnel == 0.0
    assert cube.flatshading is True

    active_only = build_characteristic_figure(
        solution,
        show_all_wires=False,
        show_inactive=False,
        show_labels=False,
    )
    names = {trace.name for trace in active_only.data}
    assert "all permutation wires" not in names
    assert "active difference wires" in names

    all_wires = build_characteristic_figure(
        solution,
        show_all_wires=True,
    )
    names = {trace.name for trace in all_wires.data}
    assert "all permutation wires" in names


def test_3d_sbox_zero_is_rightmost():
    figure = build_characteristic_figure(_toy_solution())
    positions = {}
    for trace in figure.data:
        if trace.name in ("active S-box labels", "passive S-box labels"):
            for label, x in zip(trace.text, trace.x):
                positions[label] = x
    # Drawn like the printed hex state: S0 (least significant) on the right.
    assert positions["S0"] > positions["S1"]
