"""3D row-layer wiring diagram with real cube S-boxes.

Rounds are stacked from top (R1) to bottom (ciphertext), using one row of
S-box cubes per round.  Active S-boxes and their outgoing bit-permutation
wires are red; inactive cubes and the optional full wiring are light grey.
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


_CUBE_FACES = (
    (0, 1, 2), (0, 2, 3),
    (4, 6, 5), (4, 7, 6),
    (0, 4, 5), (0, 5, 1),
    (1, 5, 6), (1, 6, 2),
    (2, 6, 7), (2, 7, 3),
    (3, 7, 4), (3, 4, 0),
)

_CUBE_EDGES = (
    (0, 1), (1, 2), (2, 3), (3, 0),
    (4, 5), (5, 6), (6, 7), (7, 4),
    (0, 4), (1, 5), (2, 6), (3, 7),
)


def _cube_vertex_offsets(size: float) -> list[tuple[float, float, float]]:
    half = size / 2
    return [
        (-half, -half, -half),
        (half, -half, -half),
        (half, half, -half),
        (-half, half, -half),
        (-half, -half, half),
        (half, -half, half),
        (half, half, half),
        (-half, half, half),
    ]


def _cube_mesh(
    centers: Sequence[tuple[float, float, float]],
    size: float,
    color: str,
    name: str,
) -> go.Mesh3d | None:
    if not centers:
        return None
    offsets = _cube_vertex_offsets(size)
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    i: list[int] = []
    j: list[int] = []
    k: list[int] = []
    for center_x, center_y, center_z in centers:
        base = len(xs)
        for dx, dy, dz in offsets:
            xs.append(center_x + dx)
            ys.append(center_y + dy)
            zs.append(center_z + dz)
        for a, b, c in _CUBE_FACES:
            i.append(base + a)
            j.append(base + b)
            k.append(base + c)
    return go.Mesh3d(
        x=xs,
        y=ys,
        z=zs,
        i=i,
        j=j,
        k=k,
        color=color,
        opacity=1.0,
        flatshading=True,
        lighting=dict(
            ambient=0.78,
            diffuse=0.55,
            specular=0.0,
            roughness=1.0,
            fresnel=0.0,
        ),
        hoverinfo="skip",
        name=name,
        showlegend=True,
    )


def _cube_edges(
    centers: Sequence[tuple[float, float, float]],
    size: float,
    color: str,
    name: str,
) -> go.Scatter3d | None:
    if not centers:
        return None
    offsets = _cube_vertex_offsets(size)
    xs: list[float | None] = []
    ys: list[float | None] = []
    zs: list[float | None] = []
    for center_x, center_y, center_z in centers:
        vertices = [
            (center_x + dx, center_y + dy, center_z + dz)
            for dx, dy, dz in offsets
        ]
        for a, b in _CUBE_EDGES:
            x1, y1, z1 = vertices[a]
            x2, y2, z2 = vertices[b]
            xs.extend([x1, x2, None])
            ys.extend([y1, y2, None])
            zs.extend([z1, z2, None])
    return go.Scatter3d(
        x=xs,
        y=ys,
        z=zs,
        mode="lines",
        line=dict(color=color, width=1.2),
        hoverinfo="skip",
        showlegend=False,
        name=name,
    )


def build_wiring_figure(
    *,
    name: str,
    bits: int,
    num_sboxes: int,
    permutation: Sequence[int],
    round_outputs: Sequence[Sequence[int]],
    round_inputs: Sequence[Sequence[int]] | None = None,
    show_all_wires: bool = True,
    show_inactive: bool = True,
    show_labels: bool = True,
) -> go.Figure:
    """Build a top-to-bottom 3D wiring diagram with cube S-boxes."""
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

    if round_inputs is not None:
        inputs = [tuple(int(bit) for bit in row) for row in round_inputs]
        if len(inputs) != rounds:
            raise ValueError("round_inputs must have one row per round")
        for row in inputs:
            if len(row) != block_size:
                raise ValueError("each round input must match the block size")
    else:
        inputs = [None] * rounds

    ciphertext = [0] * block_size
    for source in range(block_size):
        ciphertext[permutation[source]] = outputs[-1][source]

    z_step = 2.35
    cube_size = 0.74
    bit_spacing = 0.16

    def x_center(sbox_index: int) -> float:
        return sbox_index - (num_sboxes - 1) / 2

    def row_z(round_number: int) -> float:
        # R1 is at the top; later rounds and ciphertext go downward.
        return (rounds - round_number + 1) * z_step

    cipher_z = 0.0

    def bit_offset(bit_index: int) -> float:
        return (bit_index - (bits - 1) / 2) * bit_spacing

    def source_port(round_number: int, sbox_index: int, bit_index: int):
        return (
            x_center(sbox_index) + bit_offset(bit_index),
            -0.02,
            row_z(round_number) - cube_size / 2 - 0.01,
        )

    def destination_port(
        round_number: int, sbox_index: int, bit_index: int
    ):
        return (
            x_center(sbox_index) + bit_offset(bit_index),
            -0.02,
            row_z(round_number) + cube_size / 2 + 0.01,
        )

    def cipher_port(bit_index: int):
        return (
            x_center(bit_index // bits) + bit_offset(bit_index % bits),
            -0.02,
            cipher_z + 0.03,
        )

    figure = go.Figure()
    x_min = x_center(0) - 0.48
    x_max = x_center(num_sboxes - 1) + 0.48

    # Round guide lines.
    guide_x: list[float | None] = []
    guide_y: list[float | None] = []
    guide_z: list[float | None] = []
    for round_number in range(1, rounds + 1):
        z = row_z(round_number)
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
            line=dict(color="rgba(90, 100, 115, 0.30)", width=1),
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
    all_ports: list[tuple[float, float, float]] = []
    active_ports: list[tuple[float, float, float]] = []

    for round_number, output in enumerate(outputs, 1):
        for source_bit in range(block_size):
            source_sbox = source_bit // bits
            source_bit_in_sbox = source_bit % bits
            destination_bit = permutation[source_bit]
            destination_sbox = destination_bit // bits
            destination_bit_in_sbox = destination_bit % bits
            start = source_port(
                round_number, source_sbox, source_bit_in_sbox
            )
            if round_number < rounds:
                end = destination_port(
                    round_number + 1,
                    destination_sbox,
                    destination_bit_in_sbox,
                )
            else:
                end = cipher_port(destination_bit)

            segment = (*start, *end)
            if show_all_wires:
                all_wires.append(segment)
                all_ports.append(start)
            if output[source_bit]:
                active_wires.append(segment)
                active_ports.append(start)

    if all_wires:
        figure.add_trace(
            _wire_trace(
                "all permutation wires",
                all_wires,
                "rgba(73, 80, 87, 0.55)",
                0.65,
                0.55,
            )
        )
        figure.add_trace(
            go.Scatter3d(
                x=[point[0] for point in all_ports],
                y=[point[1] for point in all_ports],
                z=[point[2] for point in all_ports],
                mode="markers",
                marker=dict(
                    color="#6c757d", size=1.8, symbol="circle", opacity=0.7
                ),
                hoverinfo="skip",
                showlegend=False,
                name="all bit ports",
            )
        )
    if active_wires:
        figure.add_trace(
            _wire_trace(
                "active difference wires",
                active_wires,
                "#d90429",
                3.2,
                1.0,
            )
        )
    if active_ports:
        figure.add_trace(
            go.Scatter3d(
                x=[point[0] for point in active_ports],
                y=[point[1] for point in active_ports],
                z=[point[2] for point in active_ports],
                mode="markers",
                marker=dict(color="#a8071a", size=3.2, symbol="circle"),
                hoverinfo="skip",
                showlegend=False,
                name="active bit ports",
            )
        )

    active_centers: list[tuple[float, float, float]] = []
    inactive_centers: list[tuple[float, float, float]] = []
    active_labels: list[str] = []
    inactive_labels: list[str] = []
    active_hover: list[str] = []
    inactive_hover: list[str] = []
    active_label_positions: list[tuple[float, float, float]] = []
    inactive_label_positions: list[tuple[float, float, float]] = []

    for round_number, output in enumerate(outputs, 1):
        input_row = inputs[round_number - 1]
        for sbox_index in range(num_sboxes):
            offset = sbox_index * bits
            delta_out = _bits_to_int(output[offset : offset + bits])
            delta_in = (
                _bits_to_int(input_row[offset : offset + bits])
                if input_row is not None
                else None
            )
            active = delta_out != 0
            center = (x_center(sbox_index), 0.0, row_z(round_number))
            label_position = (
                x_center(sbox_index),
                -0.62,
                row_z(round_number) + cube_size / 2 + 0.22,
            )
            label = f"S{sbox_index}"
            hover_lines = [
                f"Round {round_number}",
                f"S-box {sbox_index}",
            ]
            if delta_in is not None:
                hover_lines.append(f"Δin = {_hex(delta_in, bits)}")
            hover_lines.append(f"Δout = {_hex(delta_out, bits)}")
            hover_lines.append("active" if active else "passive")
            hover = "<br>".join(hover_lines)
            if active:
                active_centers.append(center)
                active_labels.append(label)
                active_hover.append(hover)
                active_label_positions.append(label_position)
            else:
                inactive_centers.append(center)
                inactive_labels.append(label)
                inactive_hover.append(hover)
                inactive_label_positions.append(label_position)

    active_mesh = _cube_mesh(
        active_centers, cube_size, "#d90429", "active S-box"
    )
    if active_mesh is not None:
        figure.add_trace(active_mesh)
        figure.add_trace(
            _cube_edges(
                active_centers, cube_size, "#7f0017", "active cube edges"
            )
        )
    if show_inactive:
        inactive_mesh = _cube_mesh(
            inactive_centers, cube_size, "#dee2e6", "passive S-box"
        )
        if inactive_mesh is not None:
            figure.add_trace(inactive_mesh)
            figure.add_trace(
                _cube_edges(
                    inactive_centers,
                    cube_size,
                    "#6c757d",
                    "passive cube edges",
                )
            )

    if show_labels:
        if active_label_positions:
            figure.add_trace(
                go.Scatter3d(
                    x=[point[0] for point in active_label_positions],
                    y=[point[1] for point in active_label_positions],
                    z=[point[2] for point in active_label_positions],
                    mode="text",
                    text=active_labels,
                    textfont=dict(color="#a8071a", size=10),
                    hovertext=active_hover,
                    hoverinfo="text",
                    name="active S-box labels",
                    showlegend=False,
                )
            )
        if show_inactive and inactive_label_positions:
            figure.add_trace(
                go.Scatter3d(
                    x=[point[0] for point in inactive_label_positions],
                    y=[point[1] for point in inactive_label_positions],
                    z=[point[2] for point in inactive_label_positions],
                    mode="text",
                    text=inactive_labels,
                    textfont=dict(color="#495057", size=9),
                    hovertext=inactive_hover,
                    hoverinfo="text",
                    name="passive S-box labels",
                    showlegend=False,
                )
            )
    else:
        # Invisible hit points so the cubes can still be inspected.
        if active_centers:
            figure.add_trace(
                go.Scatter3d(
                    x=[point[0] for point in active_centers],
                    y=[point[1] for point in active_centers],
                    z=[point[2] for point in active_centers],
                    mode="markers",
                    marker=dict(color="#d90429", size=1, opacity=0.01),
                    hovertext=active_hover,
                    hoverinfo="text",
                    showlegend=False,
                )
            )

    # Ciphertext bit row.
    cipher_x: list[float] = []
    cipher_y: list[float] = []
    cipher_zs: list[float] = []
    cipher_colors: list[str] = []
    cipher_sizes: list[int] = []
    cipher_hover: list[str] = []
    for bit_index in range(block_size):
        x, y, z = cipher_port(bit_index)
        active = ciphertext[bit_index] == 1
        cipher_x.append(x)
        cipher_y.append(y)
        cipher_zs.append(z)
        cipher_colors.append("#d90429" if active else "#adb5bd")
        cipher_sizes.append(5 if active else 2.5)
        cipher_hover.append(
            f"Ciphertext bit {bit_index}<br>Δ = {int(active)}"
        )
    figure.add_trace(
        go.Scatter3d(
            x=cipher_x,
            y=cipher_y,
            z=cipher_zs,
            mode="markers",
            marker=dict(
                color=cipher_colors,
                size=cipher_sizes,
                symbol="circle",
            ),
            hovertext=cipher_hover,
            hoverinfo="text",
            name="ciphertext bits",
        )
    )
    figure.add_trace(
        go.Scatter3d(
            x=[x_min - 1.15],
            y=[0.0],
            z=[cipher_z],
            mode="text",
            text=["Ciphertext"],
            textfont=dict(color="#495057", size=11),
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
        row_z(round_number) for round_number in range(1, rounds + 1)
    ] + [cipher_z]
    z_labels = [f"R{round_number}" for round_number in range(1, rounds + 1)]
    z_labels.append("Ciphertext")

    figure.update_layout(
        template="plotly_white",
        paper_bgcolor="white",
        plot_bgcolor="white",
        height=850,
        margin=dict(l=0, r=0, t=42, b=0),
        font=dict(color="#212529"),
        title=dict(
            text=(
                f"{name} · {rounds} rounds · "
                f"{active_total} active S-boxes"
            ),
            x=0.5,
            font=dict(size=16, color="#212529"),
        ),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.0,
            xanchor="center",
            x=0.5,
            bgcolor="rgba(255,255,255,0.85)",
            font=dict(size=10, color="#212529"),
        ),
        scene=dict(
            bgcolor="white",
            xaxis=dict(
                showticklabels=False,
                showgrid=False,
                zeroline=False,
                title="",
                showbackground=False,
            ),
            yaxis=dict(
                showticklabels=False,
                showgrid=False,
                zeroline=False,
                title="",
                showbackground=False,
            ),
            zaxis=dict(
                title="Round",
                tickvals=z_ticks,
                ticktext=z_labels,
                gridcolor="rgba(80, 90, 100, 0.18)",
                zeroline=False,
                showbackground=False,
            ),
            camera=dict(eye=dict(x=2.8, y=-4.2, z=1.8)),
            aspectmode="data",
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
    """Build the cube wiring figure from a solved characteristic."""
    return build_wiring_figure(
        name=solution.spn_name,
        bits=solution.bits,
        num_sboxes=solution.num_sboxes,
        permutation=solution.permutation,
        round_outputs=[item.state_out for item in solution.round_data],
        round_inputs=[item.state_in for item in solution.round_data],
        show_all_wires=show_all_wires,
        show_inactive=show_inactive,
        show_labels=show_labels,
    )
