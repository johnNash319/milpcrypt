"""Interactive 3D wiring diagram for an SPN differential characteristic.

Each round is a horizontal row of S-boxes, stacked along the z axis.  The
round rows contain the S-box *output* differences; the bit permutation wires
connect each round to the next, and the final permutation produces the
ciphertext difference row.  Active S-boxes and active wires are highlighted.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Sequence

import plotly.graph_objects as go

if TYPE_CHECKING:
    from .spn import SPNSolution


def _bits_to_int(bits: Sequence[int]) -> int:
    value = 0
    for bit in bits:
        value = (value << 1) | (1 if int(bit) else 0)
    return value


def _hex(value: int, bits: int) -> str:
    width = max(1, (bits + 3) // 4)
    return f"0x{value:0{width}X}"


def _wire_trace(
    name: str,
    segments: Sequence[
        tuple[float, float, float, float, float, float]
    ],
    color: str,
    width: float,
    opacity: float,
    showlegend: bool = True,
) -> go.Scatter3d:
    xs: list[float | None] = []
    ys: list[float | None] = []
    zs: list[float | None] = []
    for x1, y1, z1, x2, y2, z2 in segments:
        xs.extend([x1, x2, None])
        ys.extend([y1, y2, None])
        zs.extend([z1, z2, None])
    return go.Scatter3d(
        x=xs,
        y=ys,
        z=zs,
        mode="lines",
        line=dict(color=color, width=width),
        opacity=opacity,
        hoverinfo="skip",
        name=name,
        showlegend=showlegend,
    )


def build_wiring_figure(
    *,
    name: str,
    bits: int,
    num_sboxes: int,
    permutation: Sequence[int],
    round_outputs: Sequence[Sequence[int]],
    show_all_wires: bool = True,
    show_inactive: bool = True,
    show_labels: bool = True,
) -> go.Figure:
    """Build a row-layer 3D wiring diagram.

    ``round_outputs[r]`` is the block-wide S-box output difference of round
    ``r`` (16 values of 4 bits for PRESENT, represented as one bit tuple).
    The ciphertext difference is computed from the final output through the
    bit permutation.
    """
    bits = int(bits)
    num_sboxes = int(num_sboxes)
    permutation = tuple(int(value) for value in permutation)
    rounds = len(round_outputs)
    if rounds < 1:
        raise ValueError("at least one round is required")
    block_size = bits * num_sboxes
    if len(permutation) != block_size:
        raise ValueError("permutation length does not match the block size")
    if sorted(permutation) != list(range(block_size)):
        raise ValueError("permutation must be a bijection")

    outputs = [tuple(int(bit) for bit in row) for row in round_outputs]
    for row in outputs:
        if len(row) != block_size:
            raise ValueError("each round output must match the block size")
        if any(bit not in (0, 1) for bit in row):
            raise ValueError("round outputs must contain only 0 and 1")

    ciphertext = [0] * block_size
    for source in range(block_size):
        ciphertext[permutation[source]] = outputs[-1][source]

    z_step = 2.1
    bit_spacing = 0.16
    cipher_z = rounds * z_step

    def x_center(sbox_index: int) -> float:
        return sbox_index - (num_sboxes - 1) / 2

    def bit_offset(bit_index: int) -> float:
        return (bit_index - (bits - 1) / 2) * bit_spacing

    def node_position(round_number: int, sbox_index: int):
        return (
            x_center(sbox_index),
            0.0,
            (round_number - 1) * z_step,
        )

    def bit_position(round_number: int, sbox_index: int, bit_index: int):
        x, y, z = node_position(round_number, sbox_index)
        return x + bit_offset(bit_index), y, z

    def cipher_position(bit_index: int):
        sbox_index = bit_index // bits
        bit = bit_index % bits
        return x_center(sbox_index) + bit_offset(bit), 0.0, cipher_z

    figure = go.Figure()
    x_min = x_center(0) - 0.42
    x_max = x_center(num_sboxes - 1) + 0.42

    # Faint horizontal guide lines for every round and the ciphertext row.
    guide_x: list[float | None] = []
    guide_y: list[float | None] = []
    guide_z: list[float | None] = []
    for round_number in range(1, rounds + 1):
        z = (round_number - 1) * z_step
        guide_x.extend([x_min, x_max, None])
        guide_y.extend([0.0, 0.0, None])
        guide_z.extend([z, z, None])
    guide_x.extend([x_min, x_max, None])
    guide_y.extend([0.0, 0.0, None])
    guide_z.extend([cipher_z, cipher_z, None])
    figure.add_trace(
        go.Scatter3d(
            x=guide_x,
            y=guide_y,
            z=guide_z,
            mode="lines",
            line=dict(color="rgba(130, 140, 155, 0.25)", width=1),
            hoverinfo="skip",
            showlegend=False,
            name="round guide",
        )
    )

    all_wires: list[
        tuple[float, float, float, float, float, float]
    ] = []
    active_wires: list[
        tuple[float, float, float, float, float, float]
    ] = []

    for round_number, output in enumerate(outputs, 1):
        for source_bit in range(block_size):
            source_sbox = source_bit // bits
            source_bit_in_sbox = source_bit % bits
            destination_bit = permutation[source_bit]
            destination_sbox = destination_bit // bits
            destination_bit_in_sbox = destination_bit % bits
            start = bit_position(
                round_number, source_sbox, source_bit_in_sbox
            )
            if round_number < rounds:
                end = bit_position(
                    round_number + 1,
                    destination_sbox,
                    destination_bit_in_sbox,
                )
            else:
                end = cipher_position(destination_bit)

            segment = (*start, *end)
            if show_all_wires:
                all_wires.append(segment)
            if output[source_bit]:
                active_wires.append(segment)

    if all_wires:
        figure.add_trace(
            _wire_trace(
                "permutation wires",
                all_wires,
                "#8a93a6",
                0.8,
                0.22,
                showlegend=True,
            )
        )
    if active_wires:
        figure.add_trace(
            _wire_trace(
                "active difference path",
                active_wires,
                "#ff2d2d",
                2.4,
                0.95,
                showlegend=True,
            )
        )

    # S-box boxes (markers + S labels) with per-round output differences.
    node_x: list[float] = []
    node_y: list[float] = []
    node_z: list[float] = []
    node_color: list[str] = []
    node_size: list[int] = []
    node_text: list[str] = []
    node_hover: list[str] = []

    for round_number, output in enumerate(outputs, 1):
        for sbox_index in range(num_sboxes):
            offset = sbox_index * bits
            delta_out = _bits_to_int(output[offset : offset + bits])
            active = delta_out != 0
            if not active and not show_inactive:
                continue
            x, y, z = node_position(round_number, sbox_index)
            node_x.append(x)
            node_y.append(y)
            node_z.append(z)
            node_color.append("#ff4d4f" if active else "#6c757d")
            node_size.append(13 if active else 8)
            node_text.append("S" if show_labels else "")
            node_hover.append(
                f"Round {round_number}<br>"
                f"S-box {sbox_index}<br>"
                f"Δout = {_hex(delta_out, bits)}<br>"
                f"{'active' if active else 'passive'}"
            )

    figure.add_trace(
        go.Scatter3d(
            x=node_x,
            y=node_y,
            z=node_z,
            mode="markers+text" if show_labels else "markers",
            marker=dict(
                color=node_color,
                size=node_size,
                symbol="square",
                line=dict(color="#f8f9fa", width=0.6),
            ),
            text=node_text,
            textposition="middle center",
            textfont=dict(color="#f8f9fa", size=9),
            hovertext=node_hover,
            hoverinfo="text",
            name="S-box",
        )
    )

    # Ciphertext bit row.
    cipher_x: list[float] = []
    cipher_y: list[float] = []
    cipher_z_values: list[float] = []
    cipher_color: list[str] = []
    cipher_size: list[int] = []
    cipher_hover: list[str] = []
    for bit_index in range(block_size):
        x, y, z = cipher_position(bit_index)
        active = ciphertext[bit_index] == 1
        cipher_x.append(x)
        cipher_y.append(y)
        cipher_z_values.append(z)
        cipher_color.append("#ff4d4f" if active else "#6c757d")
        cipher_size.append(4 if active else 2)
        cipher_hover.append(
            f"Ciphertext bit {bit_index}<br>"
            f"Δ = {int(active)}"
        )
    figure.add_trace(
        go.Scatter3d(
            x=cipher_x,
            y=cipher_y,
            z=cipher_z_values,
            mode="markers",
            marker=dict(
                color=cipher_color,
                size=cipher_size,
                symbol="circle",
            ),
            hovertext=cipher_hover,
            hoverinfo="text",
            name="ciphertext bits",
        )
    )

    figure.add_trace(
        go.Scatter3d(
            x=[x_min - 1.1],
            y=[0.0],
            z=[cipher_z],
            mode="text",
            text=["Ciphertext"],
            textfont=dict(color="#adb5bd", size=11),
            hoverinfo="skip",
            showlegend=False,
        )
    )

    active_total = sum(
        1
        for output in outputs
        for sbox_index in range(num_sboxes)
        if any(output[sbox_index * bits : (sbox_index + 1) * bits])
    )

    z_ticks = [
        (round_number - 1) * z_step
        for round_number in range(1, rounds + 1)
    ] + [cipher_z]
    z_labels = [f"R{round_number}" for round_number in range(1, rounds + 1)]
    z_labels.append("Ciphertext")

    figure.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        height=850,
        margin=dict(l=0, r=0, t=40, b=0),
        title=dict(
            text=(
                f"{name} · {rounds} rounds · "
                f"{active_total} active S-boxes"
            ),
            x=0.5,
            font=dict(size=15),
        ),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.0,
            xanchor="center",
            x=0.5,
            bgcolor="rgba(0,0,0,0)",
            font=dict(size=10),
        ),
        scene=dict(
            bgcolor="rgba(10, 14, 24, 0.94)",
            xaxis=dict(
                showticklabels=False,
                showgrid=False,
                zeroline=False,
                title="",
            ),
            yaxis=dict(
                showticklabels=False,
                showgrid=False,
                zeroline=False,
                title="",
            ),
            zaxis=dict(
                title="Round",
                tickvals=z_ticks,
                ticktext=z_labels,
                gridcolor="rgba(120, 140, 170, 0.20)",
                zeroline=False,
            ),
            camera=dict(eye=dict(x=1.9, y=-2.9, z=1.25)),
            aspectmode="manual",
            aspectratio=dict(x=2.6, y=0.65, z=2.2),
        ),
    )
    return figure


def build_characteristic_figure(
    solution: "SPNSolution",
    *,
    show_all_wires: bool = True,
    show_inactive: bool = True,
    show_labels: bool = True,
) -> go.Figure:
    """Build the wiring figure from an ``SPNSolution``.

    The solution's per-round S-box output differences are used; for a valid
    characteristic these have the same active S-boxes as the inputs.
    """
    return build_wiring_figure(
        name=solution.spn_name,
        bits=solution.bits,
        num_sboxes=solution.num_sboxes,
        permutation=solution.permutation,
        round_outputs=[item.state_out for item in solution.round_data],
        show_all_wires=show_all_wires,
        show_inactive=show_inactive,
        show_labels=show_labels,
    )
