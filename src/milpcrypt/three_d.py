"""3D row-layer wiring diagram for manual SPN differential characteristics.

Rounds are stacked from R1 at the top to the ciphertext/next-state row at the
bottom.  S-boxes are opaque matte cubes; every 4-bit S-box has four bit
wires.  Active cubes show ``Δin`` above and ``Δout`` below (``?`` while the
user has not selected an output difference yet).

State vectors are indexed LSB first (``state[i]`` is bit ``i``; S-box ``j``
covers bits ``j*n .. j*n + n - 1``).  Each row is drawn like the printed hex
state: the most significant S-box is on the left and S-box 0 on the right.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Sequence

import plotly.graph_objects as go

if TYPE_CHECKING:
    from .spn import SPNSolution


def _bits_to_int(bits: Sequence[int]) -> int:
    """Integer value of an LSB-first bit vector."""
    value = 0
    for index, bit in enumerate(bits):
        if int(bit):
            value |= 1 << index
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
    round_inputs: Sequence[Sequence[int]],
    round_outputs: Sequence[Sequence[int] | None],
    round_active: Sequence[Sequence[int]] | None = None,
    final_difference: Sequence[int] | None = None,
    final_label: str | None = "Ciphertext",
    show_all_wires: bool = True,
    show_inactive: bool = True,
    show_labels: bool = True,
) -> go.Figure:
    """Build a top-to-bottom wiring diagram.

    ``round_outputs[r]`` may be ``None`` for the current, not-yet-decided
    round.  Such a round shows active cubes with ``Δout = ?`` and no outgoing
    wires.  ``final_difference`` is drawn as the bottom ciphertext/next-state
    row when available.
    """
    bits = int(bits)
    num_sboxes = int(num_sboxes)
    permutation = tuple(int(value) for value in permutation)
    block_size = bits * num_sboxes
    if len(permutation) != block_size:
        raise ValueError("permutation length does not match the block size")
    if sorted(permutation) != list(range(block_size)):
        raise ValueError("permutation must be a bijection")

    rounds = len(round_inputs)
    if rounds < 1:
        raise ValueError("at least one round is required")
    if len(round_outputs) != rounds:
        raise ValueError("round_outputs must have one entry per round")

    inputs = [tuple(int(bit) for bit in row) for row in round_inputs]
    for row in inputs:
        if len(row) != block_size:
            raise ValueError("each round input must match the block size")

    outputs: list[tuple[int, ...] | None] = []
    for row in round_outputs:
        if row is None:
            outputs.append(None)
        else:
            vector = tuple(int(bit) for bit in row)
            if len(vector) != block_size:
                raise ValueError(
                    "each known round output must match the block size"
                )
            outputs.append(vector)

    if round_active is not None:
        if len(round_active) != rounds:
            raise ValueError("round_active must have one entry per round")
        active_sets = [set(int(index) for index in row) for row in round_active]
    else:
        active_sets = []
        for index, output in enumerate(outputs):
            if output is None:
                active_sets.append(
                    {
                        sbox_index
                        for sbox_index in range(num_sboxes)
                        if any(
                            inputs[index][
                                sbox_index * bits : (sbox_index + 1) * bits
                            ]
                        )
                    }
                )
            else:
                active_sets.append(
                    {
                        sbox_index
                        for sbox_index in range(num_sboxes)
                        if any(
                            output[
                                sbox_index * bits : (sbox_index + 1) * bits
                            ]
                        )
                    }
                )

    if final_difference is not None:
        final_bits = tuple(int(bit) for bit in final_difference)
        if len(final_bits) != block_size:
            raise ValueError("final difference must match the block size")
    else:
        final_bits = None
    has_final = final_bits is not None and final_label is not None

    z_step = 2.35
    cube_size = 0.74
    bit_spacing = 0.16
    label_y = -0.62

    # Bit 0 / S-box 0 are the least significant ones and sit on the right,
    # so x decreases as the index grows.
    def x_center(sbox_index: int) -> float:
        return (num_sboxes - 1) / 2 - sbox_index

    def row_z(round_number: int) -> float:
        return (rounds - round_number + 1) * z_step

    final_z = 0.0

    def bit_offset(bit_index: int) -> float:
        return ((bits - 1) / 2 - bit_index) * bit_spacing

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

    def final_port(bit_index: int):
        return (
            x_center(bit_index // bits) + bit_offset(bit_index % bits),
            -0.02,
            final_z + 0.03,
        )

    figure = go.Figure()
    x_min = x_center(num_sboxes - 1) - 0.48
    x_max = x_center(0) + 0.48

    guide_x: list[float | None] = []
    guide_y: list[float | None] = []
    guide_z: list[float | None] = []
    for round_number in range(1, rounds + 1):
        z = row_z(round_number)
        guide_x.extend([x_min, x_max, None])
        guide_y.extend([0.0, 0.0, None])
        guide_z.extend([z, z, None])
    if has_final:
        guide_x.extend([x_min, x_max, None])
        guide_y.extend([0.0, 0.0, None])
        guide_z.extend([final_z, final_z, None])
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
        if output is None:
            continue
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
            elif has_final:
                end = final_port(destination_bit)
            else:
                continue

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
    active_sbox_labels: list[str] = []
    inactive_sbox_labels: list[str] = []
    active_sbox_positions: list[tuple[float, float, float]] = []
    inactive_sbox_positions: list[tuple[float, float, float]] = []
    delta_in_labels: list[str] = []
    delta_in_positions: list[tuple[float, float, float]] = []
    delta_out_labels: list[str] = []
    delta_out_positions: list[tuple[float, float, float]] = []
    active_hover: list[str] = []
    inactive_hover: list[str] = []

    for round_number, (input_row, output) in enumerate(
        zip(inputs, outputs), 1
    ):
        for sbox_index in range(num_sboxes):
            offset = sbox_index * bits
            delta_in = _bits_to_int(input_row[offset : offset + bits])
            active = sbox_index in active_sets[round_number - 1]
            center = (x_center(sbox_index), 0.0, row_z(round_number))
            front_label_position = (
                x_center(sbox_index),
                -cube_size / 2 - 0.06,
                row_z(round_number),
            )
            hover_lines = [
                f"Round {round_number}",
                f"S-box {sbox_index}",
                f"Δin = {_hex(delta_in, bits)}",
            ]
            if output is not None:
                delta_out = _bits_to_int(output[offset : offset + bits])
                hover_lines.append(f"Δout = {_hex(delta_out, bits)}")
            else:
                delta_out = None
                hover_lines.append("Δout = ?")
            hover_lines.append("active" if active else "passive")
            hover = "<br>".join(hover_lines)

            if active:
                active_centers.append(center)
                active_sbox_labels.append(f"S{sbox_index}")
                active_sbox_positions.append(front_label_position)
                active_hover.append(hover)
                delta_in_labels.append(f"Δin={_hex(delta_in, bits)}")
                delta_in_positions.append(
                    (
                        x_center(sbox_index),
                        label_y,
                        row_z(round_number) + cube_size / 2 + 0.22,
                    )
                )
                if delta_out is None:
                    out_text = "Δout=?"
                else:
                    out_text = f"Δout={_hex(delta_out, bits)}"
                delta_out_labels.append(out_text)
                delta_out_positions.append(
                    (
                        x_center(sbox_index),
                        label_y,
                        row_z(round_number) - cube_size / 2 - 0.22,
                    )
                )
            else:
                inactive_centers.append(center)
                inactive_sbox_labels.append(f"S{sbox_index}")
                inactive_sbox_positions.append(front_label_position)
                inactive_hover.append(hover)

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
        if active_sbox_positions:
            figure.add_trace(
                go.Scatter3d(
                    x=[point[0] for point in active_sbox_positions],
                    y=[point[1] for point in active_sbox_positions],
                    z=[point[2] for point in active_sbox_positions],
                    mode="text",
                    text=active_sbox_labels,
                    textfont=dict(color="#ffffff", size=9),
                    hovertext=active_hover,
                    hoverinfo="text",
                    name="active S-box labels",
                    showlegend=False,
                )
            )
        if show_inactive and inactive_sbox_positions:
            figure.add_trace(
                go.Scatter3d(
                    x=[point[0] for point in inactive_sbox_positions],
                    y=[point[1] for point in inactive_sbox_positions],
                    z=[point[2] for point in inactive_sbox_positions],
                    mode="text",
                    text=inactive_sbox_labels,
                    textfont=dict(color="#495057", size=9),
                    hovertext=inactive_hover,
                    hoverinfo="text",
                    name="passive S-box labels",
                    showlegend=False,
                )
            )
        if delta_in_positions:
            figure.add_trace(
                go.Scatter3d(
                    x=[point[0] for point in delta_in_positions],
                    y=[point[1] for point in delta_in_positions],
                    z=[point[2] for point in delta_in_positions],
                    mode="text",
                    text=delta_in_labels,
                    textfont=dict(color="#a8071a", size=9),
                    hoverinfo="skip",
                    name="Δin labels",
                    showlegend=False,
                )
            )
        if delta_out_positions:
            figure.add_trace(
                go.Scatter3d(
                    x=[point[0] for point in delta_out_positions],
                    y=[point[1] for point in delta_out_positions],
                    z=[point[2] for point in delta_out_positions],
                    mode="text",
                    text=delta_out_labels,
                    textfont=dict(color="#a8071a", size=9),
                    hoverinfo="skip",
                    name="Δout labels",
                    showlegend=False,
                )
            )

    if has_final:
        cipher_x: list[float] = []
        cipher_y: list[float] = []
        cipher_z: list[float] = []
        cipher_color: list[str] = []
        cipher_size: list[int] = []
        cipher_hover: list[str] = []
        for bit_index in range(block_size):
            x, y, z = final_port(bit_index)
            active = bool(final_bits[bit_index])
            cipher_x.append(x)
            cipher_y.append(y)
            cipher_z.append(z)
            cipher_color.append("#d90429" if active else "#adb5bd")
            cipher_size.append(5 if active else 2.5)
            cipher_hover.append(
                f"{final_label} bit {bit_index}<br>Δ = {int(active)}"
            )
        figure.add_trace(
            go.Scatter3d(
                x=cipher_x,
                y=cipher_y,
                z=cipher_z,
                mode="markers",
                marker=dict(
                    color=cipher_color,
                    size=cipher_size,
                    symbol="circle",
                ),
                hovertext=cipher_hover,
                hoverinfo="text",
                name=final_label,
            )
        )
        figure.add_trace(
            go.Scatter3d(
                x=[x_min - 1.15],
                y=[0.0],
                z=[final_z],
                mode="text",
                text=[final_label],
                textfont=dict(color="#495057", size=11),
                hoverinfo="skip",
                showlegend=False,
            )
        )

    active_total = sum(len(row) for row in active_sets)
    z_ticks = [
        row_z(round_number) for round_number in range(1, rounds + 1)
    ]
    z_labels = [f"R{round_number}" for round_number in range(1, rounds + 1)]
    if has_final:
        z_ticks.append(final_z)
        z_labels.append(final_label)

    figure.update_layout(
        template="plotly_white",
        paper_bgcolor="white",
        plot_bgcolor="white",
        height=850,
        margin=dict(l=0, r=0, t=42, b=0),
        font=dict(color="#212529"),
        title=dict(
            text=(
                f"{name} · {rounds} displayed round(s) · "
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
    active = [
        tuple(item.active_sboxes) for item in solution.round_data
    ]
    return build_wiring_figure(
        name=solution.spn_name,
        bits=solution.bits,
        num_sboxes=solution.num_sboxes,
        permutation=solution.permutation,
        round_inputs=[item.state_in for item in solution.round_data],
        round_outputs=[item.state_out for item in solution.round_data],
        round_active=active,
        final_difference=solution.ciphertext_difference,
        final_label="Ciphertext",
        show_all_wires=show_all_wires,
        show_inactive=show_inactive,
        show_labels=show_labels,
    )
