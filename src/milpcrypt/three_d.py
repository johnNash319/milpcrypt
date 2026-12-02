"""Interactive 3D visualization of an SPN differential characteristic.

The figure places each round on a horizontal layer.  S-boxes are nodes in a
grid on that layer; active S-boxes are highlighted and permutation links are
drawn between consecutive layers.  The function accepts the ``SPNSolution``
returned by :mod:`milpcrypt.spn`.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Iterable, Sequence

import plotly.graph_objects as go

if TYPE_CHECKING:
    from .spn import SPNSolution


def _hex(value: int, bits: int) -> str:
    width = max(1, (bits + 3) // 4)
    return f"0x{value:0{width}X}"


def _layout(num_sboxes: int) -> tuple[int, int]:
    columns = max(1, math.ceil(math.sqrt(num_sboxes)))
    rows = math.ceil(num_sboxes / columns)
    return columns, rows


def _line_trace(
    name: str,
    segments: Sequence[tuple[int, int, int, int]],
    positions: dict[tuple[int, int], tuple[float, float, float]],
    color: str,
    width: float = 2.0,
    opacity: float = 1.0,
    showlegend: bool = True,
) -> go.Scatter3d:
    xs: list[float | None] = []
    ys: list[float | None] = []
    zs: list[float | None] = []
    for source_round, source_sbox, target_round, target_sbox in segments:
        x1, y1, z1 = positions[(source_round, source_sbox)]
        x2, y2, z2 = positions[(target_round, target_sbox)]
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


def _grid_trace(
    rounds_shown: int,
    columns: int,
    rows: int,
    z_step: float,
) -> go.Scatter3d:
    xs: list[float | None] = []
    ys: list[float | None] = []
    zs: list[float | None] = []
    x_min = -(columns - 1) / 2
    x_max = (columns - 1) / 2
    y_min = -(rows - 1) / 2
    y_max = (rows - 1) / 2

    for round_index in range(rounds_shown):
        z = round_index * z_step
        for row in range(rows):
            y = row - (rows - 1) / 2
            xs.extend([x_min, x_max, None])
            ys.extend([y, y, None])
            zs.extend([z, z, None])
        for column in range(columns):
            x = column - (columns - 1) / 2
            xs.extend([x, x, None])
            ys.extend([y_min, y_max, None])
            zs.extend([z, z, None])

    return go.Scatter3d(
        x=xs,
        y=ys,
        z=zs,
        mode="lines",
        line=dict(color="rgba(120, 140, 170, 0.18)", width=1),
        hoverinfo="skip",
        showlegend=False,
        name="round grid",
    )


def build_characteristic_figure(
    solution: "SPNSolution",
    *,
    connection_mode: str = "bits",
    max_round: int | None = None,
    show_inactive: bool = True,
    show_labels: bool = True,
) -> go.Figure:
    """Build a Plotly 3D figure for a differential characteristic.

    ``connection_mode`` is one of:

    * ``bits`` — draw the actual active output-bit paths
    * ``sboxes`` — aggregate active bit paths to S-box-to-S-box links
    * ``all`` — draw every structural permutation link faintly
    """
    if connection_mode not in {"bits", "sboxes", "all"}:
        raise ValueError("connection_mode must be bits, sboxes, or all")

    bits = int(solution.bits)
    num_sboxes = int(solution.num_sboxes)
    rounds = int(solution.rounds)
    permutation = tuple(int(value) for value in solution.permutation)
    if len(permutation) != bits * num_sboxes:
        raise ValueError("solution permutation length does not match the block")

    rounds_shown = rounds if max_round is None else max(1, min(rounds, int(max_round)))
    round_data = solution.round_data[:rounds_shown]
    active_sets = [set(item.active_sboxes) for item in round_data]

    columns, rows = _layout(num_sboxes)
    z_step = 2.2
    positions: dict[tuple[int, int], tuple[float, float, float]] = {}
    for round_number in range(1, rounds_shown + 1):
        for sbox_index in range(num_sboxes):
            column = sbox_index % columns
            row = sbox_index // columns
            positions[(round_number, sbox_index)] = (
                column - (columns - 1) / 2,
                row - (rows - 1) / 2,
                (round_number - 1) * z_step,
            )

    figure = go.Figure()
    figure.add_trace(
        _grid_trace(rounds_shown, columns, rows, z_step)
    )

    active_edges: list[tuple[int, int, int, int]] = []
    inactive_edges: list[tuple[int, int, int, int]] = []
    active_sbox_links: list[tuple[int, int, int, int]] = []
    other_sbox_links: list[tuple[int, int, int, int]] = []
    all_links: list[tuple[int, int, int, int]] = []

    for round_number in range(1, rounds_shown):
        source = round_data[round_number - 1]
        target_active = active_sets[round_number]
        for sbox_index in range(num_sboxes):
            output_offset = sbox_index * bits
            destination_sboxes: set[int] = set()
            structural_destinations: set[int] = set()
            any_output = False
            for bit_index in range(bits):
                output_bit = source.state_out[output_offset + bit_index]
                destination_bit = permutation[output_offset + bit_index]
                destination_sbox = destination_bit // bits
                if output_bit:
                    any_output = True
                    destination_sboxes.add(destination_sbox)
                    edge = (
                        round_number,
                        sbox_index,
                        round_number + 1,
                        destination_sbox,
                    )
                    if destination_sbox in target_active:
                        active_edges.append(edge)
                    else:
                        inactive_edges.append(edge)
                if connection_mode == "all":
                    structural_destinations.add(destination_sbox)

            if connection_mode == "all":
                for destination_sbox in structural_destinations:
                    all_links.append(
                        (
                            round_number,
                            sbox_index,
                            round_number + 1,
                            destination_sbox,
                        )
                    )

            if connection_mode == "sboxes" and any_output:
                for destination_sbox in destination_sboxes:
                    edge = (
                        round_number,
                        sbox_index,
                        round_number + 1,
                        destination_sbox,
                    )
                    if destination_sbox in target_active:
                        active_sbox_links.append(edge)
                    else:
                        other_sbox_links.append(edge)

    if connection_mode == "bits":
        if active_edges:
            figure.add_trace(
                _line_trace(
                    "active bit path",
                    active_edges,
                    positions,
                    "#ffd166",
                    3.0,
                    1.0,
                )
            )
        if inactive_edges:
            figure.add_trace(
                _line_trace(
                    "active source → passive target",
                    inactive_edges,
                    positions,
                    "#fb8500",
                    1.6,
                    0.45,
                )
            )
    elif connection_mode == "sboxes":
        if active_sbox_links:
            figure.add_trace(
                _line_trace(
                    "active S-box link",
                    active_sbox_links,
                    positions,
                    "#ffd166",
                    2.8,
                    1.0,
                )
            )
        if other_sbox_links:
            figure.add_trace(
                _line_trace(
                    "active → passive link",
                    other_sbox_links,
                    positions,
                    "#fb8500",
                    1.6,
                    0.4,
                )
            )
    else:
        if all_links:
            figure.add_trace(
                _line_trace(
                    "structural permutation link",
                    all_links,
                    positions,
                    "#6c757d",
                    1.0,
                    0.22,
                )
            )

    # Active and inactive S-box nodes
    active_x: list[float] = []
    active_y: list[float] = []
    active_z: list[float] = []
    active_text: list[str] = []
    active_hover: list[str] = []
    inactive_x: list[float] = []
    inactive_y: list[float] = []
    inactive_z: list[float] = []
    inactive_hover: list[str] = []

    for round_number, item in enumerate(round_data, 1):
        for sbox_index in range(num_sboxes):
            x, y, z = positions[(round_number, sbox_index)]
            delta_in, delta_out = item.sbox_paths[sbox_index]
            hover = (
                f"Round {round_number}<br>"
                f"S-box {sbox_index}<br>"
                f"Δin = {_hex(delta_in, bits)}<br>"
                f"Δout = {_hex(delta_out, bits)}"
            )
            if sbox_index in active_sets[round_number - 1]:
                active_x.append(x)
                active_y.append(y)
                active_z.append(z)
                active_text.append(f"S{sbox_index}" if show_labels else "")
                active_hover.append(hover + "<br><b>active</b>")
            else:
                inactive_x.append(x)
                inactive_y.append(y)
                inactive_z.append(z)
                inactive_hover.append(hover + "<br>inactive")

    if show_inactive and inactive_x:
        figure.add_trace(
            go.Scatter3d(
                x=inactive_x,
                y=inactive_y,
                z=inactive_z,
                mode="markers",
                marker=dict(
                    size=3,
                    color="#6c757d",
                    opacity=0.35,
                    line=dict(color="#495057", width=0),
                ),
                text=inactive_hover,
                hoverinfo="text",
                name="passive S-box",
            )
        )

    figure.add_trace(
        go.Scatter3d(
            x=active_x,
            y=active_y,
            z=active_z,
            mode="markers+text" if show_labels else "markers",
            marker=dict(
                size=8,
                color="#ffb703",
                line=dict(color="#fff3b0", width=1.5),
            ),
            text=active_text,
            textposition="top center",
            textfont=dict(color="#ffd166", size=10),
            hovertext=active_hover,
            hoverinfo="text",
            name="active S-box",
        )
    )

    z_ticks = [
        (round_number - 1) * z_step
        for round_number in range(1, rounds_shown + 1)
    ]
    z_labels = [f"R{round_number}" for round_number in range(1, rounds_shown + 1)]

    figure.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        height=760,
        margin=dict(l=0, r=0, t=40, b=0),
        title=dict(
            text=(
                f"{solution.spn_name} · {solution.rounds} rounds · "
                f"{solution.num_active_sboxes} active S-boxes"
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
            camera=dict(eye=dict(x=1.8, y=1.7, z=1.1)),
            aspectmode="manual",
            aspectratio=dict(x=1.2, y=1.2, z=1.8),
        ),
    )
    return figure
