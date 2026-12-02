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


def test_3d_figure_modes():
    solution = _toy_solution()
    for mode in ("bits", "sboxes", "all"):
        figure = build_characteristic_figure(
            solution,
            connection_mode=mode,
            max_round=2,
            show_inactive=True,
            show_labels=True,
        )
        assert figure.layout.height == 760
        assert len(figure.data) >= 3
        assert "toy-spn" in figure.layout.title.text

    one_round = build_characteristic_figure(
        solution,
        connection_mode="bits",
        max_round=1,
    )
    assert len(one_round.data) >= 3
    assert one_round.layout.scene.zaxis.ticktext == ("R1",)
