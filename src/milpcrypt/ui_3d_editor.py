"""Manual S-box-output-driven 3D differential characteristic editor."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from fractions import Fraction

import pandas as pd
import streamlit as st

from milpcrypt import SBox, get_preset
from milpcrypt.characteristic import (
    characteristic_probability,
    format_probability,
    log2_probability,
)
from milpcrypt.three_d import build_wiring_figure

_PRESENT_PERMUTATION = tuple((16 * index) % 63 for index in range(63)) + (63,)


@dataclass(frozen=True)
class _Structure:
    name: str
    bits: int
    num_sboxes: int
    permutation: tuple[int, ...]
    rounds: int
    sbox: SBox

    @property
    def block_bits(self) -> int:
        return self.bits * self.num_sboxes


@dataclass(frozen=True)
class _CompletedRound:
    round: int
    state_in: tuple[int, ...]
    state_out: tuple[int, ...]
    active_sboxes: tuple[int, ...]
    paths: tuple[tuple[int, int], ...]
    probability: Fraction


def _hex_width(bits: int) -> int:
    return max(1, (bits + 3) // 4)


# State vectors are indexed LSB first: ``state[i]`` is bit ``i`` and S-box
# ``j`` covers bits ``j*n .. j*n + n - 1`` (the PRESENT numbering).  Tables
# and hex strings are shown most significant S-box first, so S-box 0 is the
# rightmost column, exactly like the printed hex state.
def _bits_to_int(bits) -> int:
    value = 0
    for index, bit in enumerate(bits):
        if bit:
            value |= 1 << index
    return value


def _value_hex(value: int, bits: int) -> str:
    return f"0x{value:0{_hex_width(bits)}X}"


def _bits_to_hex(bits) -> str:
    width = max(1, (len(bits) + 3) // 4)
    return f"{_bits_to_int(bits):0{width}X}"


def _display_order(structure: _Structure) -> range:
    """S-box indices in display order (most significant first)."""
    return range(structure.num_sboxes - 1, -1, -1)


def _sbox_value(bits, sbox_index: int, structure: _Structure) -> int:
    offset = sbox_index * structure.bits
    return _bits_to_int(bits[offset : offset + structure.bits])


def _bits_to_nibbles(bits, structure: _Structure) -> list[str]:
    """One hex cell per S-box, in display order."""
    width = _hex_width(structure.bits)
    return [
        f"{_sbox_value(bits, sbox_index, structure):0{width}X}"
        for sbox_index in _display_order(structure)
    ]


def _parse_cell(cell, bits: int) -> int:
    if cell is None:
        return 0
    text = str(cell).strip()
    if not text or text.lower() in ("nan", "none"):
        return 0
    if text.lower().startswith("0x"):
        text = text[2:]
    try:
        value = int(text, 16)
    except ValueError as exc:
        raise ValueError(f"geçersiz hex değeri: {cell!r}") from exc
    if not 0 <= value < (1 << bits):
        raise ValueError(
            f"değer {cell!r} {bits}-bit aralığında değil"
        )
    return value


def _row_to_bits(row, structure: _Structure) -> tuple[int, ...]:
    """Parse a display-order row of hex cells into an LSB-first state."""
    cells = row.tolist()
    if len(cells) != structure.num_sboxes:
        raise ValueError("girdi satırı blok boyutuyla uyuşmuyor")
    bits = [0] * structure.block_bits
    for cell, sbox_index in zip(cells, _display_order(structure)):
        value = _parse_cell(cell, structure.bits)
        offset = sbox_index * structure.bits
        for bit_index in range(structure.bits):
            bits[offset + bit_index] = (value >> bit_index) & 1
    return tuple(bits)


def _output_from_selection(
    state_in: tuple[int, ...],
    choices: dict[int, int],
    structure: _Structure,
) -> tuple[int, ...]:
    output = [0] * structure.block_bits
    for sbox_index, delta_out in choices.items():
        offset = sbox_index * structure.bits
        for bit_index in range(structure.bits):
            output[offset + bit_index] = (delta_out >> bit_index) & 1
    return tuple(output)


def _next_state(output: tuple[int, ...], permutation) -> tuple[int, ...]:
    state = [0] * len(output)
    for source in range(len(output)):
        state[permutation[source]] = output[source]
    return tuple(state)


def _ciphertext_hex(bits, structure: _Structure) -> str:
    return "".join(_bits_to_nibbles(bits, structure))


def _download(label: str, data: bytes, name: str, mime: str, key: str) -> None:
    st.download_button(
        label,
        data=data,
        file_name=name,
        mime=mime,
        key=key,
        use_container_width=True,
    )


def _present_structure(rounds: int) -> _Structure:
    return _Structure(
        name="PRESENT",
        bits=4,
        num_sboxes=16,
        permutation=_PRESENT_PERMUTATION,
        rounds=int(rounds),
        sbox=get_preset("present"),
    )


def _sbox_for_solution(solution, sidebar_sbox):
    model = st.session_state.get("spn_model")
    if model is not None:
        spn = getattr(model, "spn", None)
        if (
            spn is not None
            and spn.bits == solution.bits
            and spn.num_sboxes == solution.num_sboxes
            and tuple(spn.permutation) == tuple(solution.permutation)
        ):
            return spn.sbox
    if (
        sidebar_sbox is not None
        and sidebar_sbox.bits == solution.bits
        and solution.block_bits % sidebar_sbox.bits == 0
    ):
        return sidebar_sbox
    if solution.spn_name.upper().startswith("PRESENT"):
        return get_preset("present")
    return None


def render_3d_editor_tab(sidebar_sbox=None) -> None:
    st.subheader("Manual 3D differential characteristic")
    st.caption(
        "Only the round-1 input difference is editable. S-boxes are numbered "
        "as in the PRESENT paper: S0 is the least significant (rightmost) "
        "nibble. Each active S-box "
        "offers its possible DDT output differences in a combobox. Select them "
        "round by round; the next round is generated from your selections and "
        "the total characteristic probability is the product of the chosen "
        "S-box path probabilities."
    )

    solution = st.session_state.get("spn_solution")
    has_solution = bool(
        solution is not None and getattr(solution, "permutation", None)
    )

    options = ["PRESENT preset"]
    if has_solution:
        options = ["Solved model", "PRESENT preset"]
    if (
        "three_d_structure" not in st.session_state
        or st.session_state["three_d_structure"] not in options
    ):
        st.session_state["three_d_structure"] = options[0]

    columns = st.columns(2)
    structure_choice = columns[0].radio(
        "Structure",
        options,
        horizontal=True,
        key="three_d_structure",
    )

    if structure_choice == "Solved model":
        sbox = _sbox_for_solution(solution, sidebar_sbox)
        if sbox is None:
            st.error(
                "This solved structure is missing its S-box. Solve it again "
                "in the Active S-boxes (Gurobi) tab."
            )
            return
        structure = _Structure(
            name=solution.spn_name,
            bits=solution.bits,
            num_sboxes=solution.num_sboxes,
            permutation=tuple(solution.permutation),
            rounds=solution.rounds,
            sbox=sbox,
        )
        solved_input = tuple(solution.round_data[0].state_in)
    else:
        rounds_input = columns[1].number_input(
            "Rounds",
            min_value=1,
            max_value=32,
            value=10,
            key="three_d_rounds",
        )
        structure = _present_structure(int(rounds_input))
        solved_input = None
        if has_solution:
            same_structure = (
                solution.bits == structure.bits
                and solution.num_sboxes == structure.num_sboxes
                and solution.rounds == structure.rounds
                and tuple(solution.permutation) == structure.permutation
            )
            if same_structure:
                solved_input = tuple(solution.round_data[0].state_in)

    solution_token = "none"
    if solved_input is not None:
        solution_token = hashlib.sha1(
            json.dumps(list(solved_input)).encode("utf-8")
        ).hexdigest()

    structure_sig = hashlib.sha1(
        json.dumps(
            {
                "choice": structure_choice,
                "name": structure.name,
                "rounds": structure.rounds,
                "bits": structure.bits,
                "num_sboxes": structure.num_sboxes,
                "permutation": list(structure.permutation),
                "sbox": structure.sbox.to_hex,
                "solution": solution_token,
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    if st.session_state.get("three_d_input_sig") != structure_sig:
        st.session_state["three_d_input_sig"] = structure_sig
        st.session_state["three_d_input_mode"] = (
            "solved" if solved_input is not None else "blank"
        )
        st.session_state["three_d_input_version"] = (
            st.session_state.get("three_d_input_version", 0) + 1
        )

    width = _hex_width(structure.bits)
    column_labels = [f"S{i}" for i in _display_order(structure)]
    row_labels = [f"R{i}" for i in range(1, structure.rounds + 1)]
    denominator = 1 << structure.bits

    def input_frame(values) -> pd.DataFrame:
        return pd.DataFrame(
            [_bits_to_nibbles(values, structure)],
            index=["Input"],
            columns=column_labels,
        )

    button_columns = st.columns(3)
    use_solved = button_columns[0].button(
        "Use solved input",
        disabled=solved_input is None,
        key="three_d_use_input",
        use_container_width=True,
    )
    clear_input = button_columns[1].button(
        "Clear input",
        key="three_d_clear_input",
        use_container_width=True,
    )
    example_input = button_columns[2].button(
        "Example: activate S0",
        key="three_d_example_input",
        use_container_width=True,
    )
    if use_solved:
        st.session_state["three_d_input_mode"] = "solved"
        st.session_state["three_d_input_version"] = (
            st.session_state.get("three_d_input_version", 0) + 1
        )
    if clear_input:
        st.session_state["three_d_input_mode"] = "blank"
        st.session_state["three_d_input_version"] = (
            st.session_state.get("three_d_input_version", 0) + 1
        )
    if example_input:
        st.session_state["three_d_input_mode"] = "example"
        st.session_state["three_d_input_version"] = (
            st.session_state.get("three_d_input_version", 0) + 1
        )

    mode = st.session_state.get("three_d_input_mode", "blank")
    if mode == "solved" and solved_input is not None:
        input_bits = solved_input
    elif mode == "example":
        example_bits = [0] * structure.block_bits
        example_bits[0] = 1
        input_bits = tuple(example_bits)
    else:
        input_bits = tuple(0 for _ in range(structure.block_bits))

    input_key = (
        f"three_d_input_{structure_sig[:12]}_"
        f"{st.session_state.get('three_d_input_version', 0)}"
    )
    st.markdown("**Round-1 input difference — only editable difference**")
    edited = st.data_editor(
        input_frame(input_bits),
        key=input_key,
        num_rows="fixed",
        use_container_width=True,
        column_config={
            column: st.column_config.TextColumn(column, max_chars=width)
            for column in column_labels
        },
    )
    try:
        input_bits = _row_to_bits(edited.iloc[0], structure)
    except ValueError as exc:
        st.error(str(exc))
        return

    show_controls = st.columns(3)
    show_all_wires = show_controls[0].checkbox(
        "Show all permutation wires (thin grey)",
        value=True,
        key="three_d_show_all",
    )
    show_inactive = show_controls[1].checkbox(
        "Show passive S-boxes",
        value=True,
        key="three_d_show_inactive",
    )
    show_labels = show_controls[2].checkbox(
        "Show S-box/Δ labels",
        value=True,
        key="three_d_show_labels",
    )

    left, right = st.columns([1.0, 1.45])
    with right:
        metrics_area = st.empty()
        chart_area = st.empty()
    with left:
        st.markdown("### Δout selections")
        st.caption(
            "Her aktif S-box için DDT'deki olası çıktı farklarından birini seç. "
            "Bir turdaki tüm seçimler tamamlanınca sonraki tur üretilir."
        )

        state = input_bits
        completed: list[_CompletedRound] = []
        round_probabilities: list[Fraction] = []
        total_probability = Fraction(1, 1)
        pending_round = None
        pending_input = None
        pending_active = None
        complete = False

        for round_number in range(1, structure.rounds + 1):
            active = [
                sbox_index
                for sbox_index in range(structure.num_sboxes)
                if any(
                    state[
                        sbox_index * structure.bits :
                        (sbox_index + 1) * structure.bits
                    ]
                )
            ]

            if not active:
                complete = True
                break

            st.markdown(f"#### Round {round_number}")
            st.caption(f"{len(active)} active S-box(es)")

            choices: dict[int, int | None] = {}
            # Two S-box cards per row keeps the comboboxes usable.
            for start in range(0, len(active), 2):
                row_active = active[start : start + 2]
                card_columns = st.columns(len(row_active))
                for column, sbox_index in zip(card_columns, row_active):
                    delta_in = _sbox_value(state, sbox_index, structure)
                    candidates = [
                        (delta_out, count)
                        for delta_out, count in enumerate(
                            structure.sbox.ddt[delta_in]
                        )
                        if count > 0
                    ]
                    candidates.sort(key=lambda item: (-item[1], item[0]))
                    counts = {
                        delta_out: count for delta_out, count in candidates
                    }
                    option_values = [delta_out for delta_out, _ in candidates]
                    key = (
                        f"dout_{structure_sig[:12]}_{round_number}_"
                        f"{sbox_index}_{delta_in}"
                    )

                    def format_option(
                        value,
                        *,
                        counts=counts,
                        width=width,
                        denominator=denominator,
                    ):
                        count = counts.get(value, 0)
                        return (
                            f"{_value_hex(value, structure.bits)}  "
                            f"count={count}  p={count}/{denominator}"
                        )

                    with column:
                        st.markdown(f"**S{sbox_index}**")
                        st.caption(
                            f"Δin = {_value_hex(delta_in, structure.bits)}"
                        )
                        choices[sbox_index] = st.selectbox(
                            "Output difference",
                            option_values,
                            index=None,
                            format_func=format_option,
                            placeholder="Select output Δ",
                            key=key,
                            label_visibility="collapsed",
                        )

            if any(value is None for value in choices.values()):
                pending_round = round_number
                pending_input = state
                pending_active = tuple(active)
                st.warning(
                    f"Round {round_number}: select an output difference for "
                    "every active S-box to continue."
                )
                break

            selected = {
                sbox_index: int(value)
                for sbox_index, value in choices.items()
                if value is not None
            }
            output = _output_from_selection(state, selected, structure)
            next_state = _next_state(output, structure.permutation)
            paths = tuple(
                (
                    _sbox_value(state, sbox_index, structure),
                    selected[sbox_index],
                )
                for sbox_index in active
            )
            round_probability = characteristic_probability(
                structure.sbox, paths
            )
            round_probabilities.append(round_probability)
            total_probability *= round_probability

            completed.append(
                _CompletedRound(
                    round=round_number,
                    state_in=tuple(state),
                    state_out=output,
                    active_sboxes=tuple(active),
                    paths=paths,
                    probability=round_probability,
                )
            )
            state = next_state

            if round_number == structure.rounds:
                complete = True

        if not completed and pending_round is None:
            st.info(
                "The input difference is zero, so there are no active S-boxes."
            )

    # Build the 3D figure from completed rounds plus the current pending round.
    display_inputs = [item.state_in for item in completed]
    display_outputs = [item.state_out for item in completed]
    display_active = [item.active_sboxes for item in completed]
    if pending_input is not None:
        display_inputs.append(pending_input)
        display_outputs.append(None)
        display_active.append(pending_active)

    final_difference = state if complete and completed else None
    active_decided = sum(len(item.active_sboxes) for item in completed)
    if pending_active is not None:
        active_display = active_decided + len(pending_active)
    else:
        active_display = active_decided

    if display_inputs:
        try:
            figure = build_wiring_figure(
                name=structure.name,
                bits=structure.bits,
                num_sboxes=structure.num_sboxes,
                permutation=structure.permutation,
                round_inputs=display_inputs,
                round_outputs=display_outputs,
                round_active=display_active,
                final_difference=final_difference,
                final_label="Ciphertext" if final_difference is not None else None,
                show_all_wires=show_all_wires,
                show_inactive=show_inactive,
                show_labels=show_labels,
            )
        except Exception as exc:
            with chart_area.container():
                st.error(str(exc))
            figure = None
        if figure is not None:
            with chart_area.container():
                st.plotly_chart(
                    figure, use_container_width=True, key="three_d_chart"
                )
    else:
        with chart_area.container():
            st.info("Enter a non-zero input difference to see the cubes.")

    with metrics_area.container():
        metrics = st.columns(3)
        metrics[0].metric("Active S-boxes", active_display)
        metrics[1].metric(
            "Rounds completed", f"{len(completed)}/{structure.rounds}"
        )
        if complete:
            metrics[2].metric(
                "Ciphertext Δ",
                f"0x{_ciphertext_hex(state, structure)}",
            )
        else:
            metrics[2].metric("Ciphertext Δ", "pending")
        if complete:
            st.metric(
                "Total characteristic probability",
                f"{float(total_probability):.3e}",
            )
            st.caption(
                f"Exact: {total_probability.numerator}/"
                f"{total_probability.denominator} · "
                f"2^{log2_probability(total_probability):.2f}"
            )
        else:
            st.metric(
                "Partial probability (completed rounds)",
                f"{float(total_probability):.3e}",
            )
            st.caption(
                f"Exact: {total_probability.numerator}/"
                f"{total_probability.denominator} · "
                "complete the pending round to obtain the total."
            )

    # Per-round read-only values and probabilities.
    if completed:
        st.subheader("Computed round values")
        input_rows = [
            _bits_to_nibbles(item.state_in, structure) for item in completed
        ]
        st.dataframe(
            pd.DataFrame(
                input_rows,
                index=[f"R{item.round}" for item in completed],
                columns=column_labels,
            ),
            use_container_width=True,
        )
        with st.expander("Round output differences (read-only)"):
            output_rows = [
                _bits_to_nibbles(item.state_out, structure)
                for item in completed
            ]
            st.dataframe(
                pd.DataFrame(
                    output_rows,
                    index=[f"R{item.round}" for item in completed],
                    columns=column_labels,
                ),
                use_container_width=True,
            )

        st.subheader("Chosen S-box paths and per-round probability")
        rows = []
        for item in completed:
            path_text = "; ".join(
                f"S{index}: {_value_hex(delta_in, structure.bits)}→"
                f"{_value_hex(delta_out, structure.bits)}"
                for index, (delta_in, delta_out) in zip(
                    item.active_sboxes, item.paths
                )
            )
            rows.append(
                {
                    "round": item.round,
                    "active": len(item.active_sboxes),
                    "paths": path_text,
                    "probability": format_probability(item.probability),
                    "log2": round(
                        log2_probability(item.probability), 3
                    ),
                }
            )
        st.dataframe(
            pd.DataFrame(rows),
            use_container_width=True,
            hide_index=True,
        )

        payload = {
            "structure": {
                "name": structure.name,
                "bits": structure.bits,
                "num_sboxes": structure.num_sboxes,
                "permutation": list(structure.permutation),
                "rounds": structure.rounds,
                "sbox": structure.sbox.to_hex,
            },
            "input_difference": list(input_bits),
            "input_difference_hex": _bits_to_hex(input_bits),
            "complete": complete,
            "active_sboxes": active_display,
            "total_probability": {
                "numerator": total_probability.numerator,
                "denominator": total_probability.denominator,
                "log2": (
                    log2_probability(total_probability)
                    if total_probability > 0
                    else None
                ),
            },
            "ciphertext_difference": (
                list(state) if complete else None
            ),
            "ciphertext_hex": (
                _ciphertext_hex(state, structure) if complete else None
            ),
            "pending_round": pending_round,
            "rounds": [
                {
                    "round": item.round,
                    "state_in": list(item.state_in),
                    "state_out": list(item.state_out),
                    "active_sboxes": list(item.active_sboxes),
                    "paths": [list(path) for path in item.paths],
                    "probability_numerator": item.probability.numerator,
                    "probability_denominator": item.probability.denominator,
                }
                for item in completed
            ],
        }
        downloads = st.columns(2)
        if figure is not None:
            html = figure.to_html(
                include_plotlyjs="cdn", full_html=True
            ).encode("utf-8")
            with downloads[0]:
                _download(
                    "Download interactive 3D HTML",
                    html,
                    "spn_characteristic_3d.html",
                    "text/html",
                    "three_d_editor_html",
                )
        with downloads[1]:
            _download(
                "Download characteristic JSON",
                json.dumps(payload, indent=2).encode("utf-8"),
                "spn_characteristic.json",
                "application/json",
                "three_d_editor_json",
            )

    with st.expander("Nasıl okunur?"):
        st.markdown(
            """
            - Tek düzenlenebilir fark **R1 giriş farkıdır**.
            - Numaralandırma PRESENT makalesindeki gibidir: **S0 en sağdaki
              (en anlamsız) nibble**, S15 en soldakidir; bit 0 durumun en
              anlamsız bitidir. Tablolar ve 3D model hex yazımıyla aynı
              sırada (solda en anlamlı S-box) çizilir.
            - Her aktif S-box için DDT'deki olası output farkları combobox'ta
              listelenir; `count` o farkı veren x sayısıdır ve
              `p = count / 2^n` S-box yol olasılığıdır.
            - Bir turdaki **tüm** output farklarını seçince sonraki tur
              aktifleri oluşur; seçimler tamamlanmadan sonraki tura
              geçilmez.
            - 3D modelde aktif küpün **üstünde Δin**, **altında seçilen Δout**
              yazar; seçim yapılmamışsa `Δout=?` görünür. Aynı S-box'ın
              combobox'ı yan paneldedir.
            - Toplam karakteristik olasılığı, seçilen tüm S-box yollarının
              olasılıklarının çarpımıdır. Seçimler tamamlanmadan bu değer
              "partial" olarak gösterilir.
            """
        )
