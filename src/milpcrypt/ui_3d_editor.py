"""Editable 3D characteristic editor page for the Streamlit UI."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

import pandas as pd
import streamlit as st


@dataclass(frozen=True)
class _Structure:
    name: str
    bits: int
    num_sboxes: int
    permutation: tuple[int, ...]
    rounds: int

    @property
    def block_bits(self) -> int:
        return self.bits * self.num_sboxes


def _hex_width(bits: int) -> int:
    return max(1, (bits + 3) // 4)


def _output_rows(
    structure: _Structure, outputs
) -> list[list[str]]:
    width = _hex_width(structure.bits)
    rows: list[list[str]] = []
    for output in outputs:
        row = []
        for sbox_index in range(structure.num_sboxes):
            offset = sbox_index * structure.bits
            value = 0
            for bit in output[offset : offset + structure.bits]:
                value = (value << 1) | (1 if bit else 0)
            row.append(f"{value:0{width}X}")
        rows.append(row)
    return rows


def _parse_cell(cell, bits: int) -> int:
    text = str(cell).strip()
    if not text or text.lower() == "nan":
        return 0
    if text.lower().startswith("0x"):
        text = text[2:]
    try:
        value = int(text, 16)
    except ValueError as exc:
        raise ValueError(f"geçersiz hex değeri: {cell!r}") from exc
    if not 0 <= value < (1 << bits):
        raise ValueError(
            f"hücre değeri {cell!r} {bits}-bit aralığında değil"
        )
    return value


def _bits_from_table(
    edited: pd.DataFrame, structure: _Structure
) -> list[tuple[int, ...]]:
    rows: list[tuple[int, ...]] = []
    for _, row in edited.iterrows():
        bits: list[int] = []
        for cell in row.tolist():
            value = _parse_cell(cell, structure.bits)
            bits.extend(
                int(bit)
                for bit in f"{value:0{structure.bits}b}"
            )
        if len(bits) != structure.block_bits:
            raise ValueError("tablo satırı blok boyutuyla uyuşmuyor")
        rows.append(tuple(bits))
    if len(rows) != structure.rounds:
        raise ValueError("tablo tur sayısıyla uyuşmuyor")
    return rows


def _ciphertext(output, structure: _Structure) -> tuple[int, ...]:
    ciphertext = [0] * structure.block_bits
    for source in range(structure.block_bits):
        ciphertext[structure.permutation[source]] = output[source]
    return tuple(ciphertext)


def _download(label: str, data: bytes, name: str, mime: str, key: str) -> None:
    st.download_button(
        label,
        data=data,
        file_name=name,
        mime=mime,
        key=key,
        use_container_width=True,
    )


def render_3d_editor_tab() -> None:
    st.subheader("Editable 3D differential characteristic")
    st.caption(
        "Each row is the S-box output difference of one round. Edit the hex "
        "nibbles and the 3D editor updates: active S-boxes are red and the "
        "following permutation wires are red. Rotate with the mouse and "
        "scroll to zoom."
    )

    solution = st.session_state.get("spn_solution")
    has_solution = bool(
        solution is not None and getattr(solution, "permutation", None)
    )

    if not has_solution:
        st.info(
            "No solved characteristic is loaded. You can enter differences "
            "manually below, or solve a PRESENT-10 demo first."
        )
        if st.button(
            "Solve PRESENT-10 demo and load it", key="three_d_solve_demo"
        ):
            try:
                from milpcrypt.spn import SPN, SPNModel

                with st.spinner(
                    "PRESENT-10 çözülüyor (5-round window)..."
                ):
                    model = SPNModel(SPN.present(10), window_size=5)
                    solved = model.solve(time_limit=60)
            except Exception as exc:
                st.error(str(exc))
            else:
                st.session_state["spn_solution"] = solved
                st.session_state["spn_model"] = model
                st.rerun()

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
        structure = _Structure(
            name=solution.spn_name,
            bits=solution.bits,
            num_sboxes=solution.num_sboxes,
            permutation=tuple(solution.permutation),
            rounds=solution.rounds,
        )
        rounds_input = solution.rounds
    else:
        rounds_input = columns[1].number_input(
            "Rounds",
            min_value=1,
            max_value=32,
            value=10,
            key="three_d_rounds",
        )
        try:
            from milpcrypt.spn import SPN

            spn = SPN.present(int(rounds_input))
        except Exception as exc:
            st.error(str(exc))
            return
        structure = _Structure(
            name=spn.name,
            bits=spn.bits,
            num_sboxes=spn.num_sboxes,
            permutation=tuple(spn.permutation),
            rounds=spn.rounds,
        )

    solved_outputs = None
    if has_solution:
        same_structure = (
            solution.bits == structure.bits
            and solution.num_sboxes == structure.num_sboxes
            and solution.rounds == structure.rounds
            and tuple(solution.permutation) == structure.permutation
        )
        if same_structure:
            solved_outputs = [
                tuple(item.state_out) for item in solution.round_data
            ]

    solution_token = "none"
    if solved_outputs is not None:
        solution_token = hashlib.sha1(
            json.dumps(solved_outputs).encode("utf-8")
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
                "solution": solution_token,
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    if st.session_state.get("three_d_editor_sig") != structure_sig:
        st.session_state["three_d_editor_sig"] = structure_sig
        st.session_state["three_d_seed_mode"] = (
            "solved" if solved_outputs is not None else "blank"
        )
        st.session_state["three_d_seed_version"] = (
            st.session_state.get("three_d_seed_version", 0) + 1
        )

    button_columns = st.columns(2)
    use_solved = button_columns[0].button(
        "Use solved characteristic",
        disabled=solved_outputs is None,
        key="three_d_use_solved",
        use_container_width=True,
    )
    clear_all = button_columns[1].button(
        "Clear all differences",
        key="three_d_clear_all",
        use_container_width=True,
    )
    if use_solved:
        st.session_state["three_d_seed_mode"] = "solved"
        st.session_state["three_d_seed_version"] = (
            st.session_state.get("three_d_seed_version", 0) + 1
        )
    if clear_all:
        st.session_state["three_d_seed_mode"] = "blank"
        st.session_state["three_d_seed_version"] = (
            st.session_state.get("three_d_seed_version", 0) + 1
        )

    seed_mode = st.session_state.get(
        "three_d_seed_mode",
        "solved" if solved_outputs is not None else "blank",
    )
    if seed_mode == "solved" and solved_outputs is not None:
        seed_outputs = solved_outputs
    else:
        seed_outputs = [
            tuple(0 for _ in range(structure.block_bits))
            for _ in range(structure.rounds)
        ]

    width = _hex_width(structure.bits)
    row_labels = [f"R{index}" for index in range(1, structure.rounds + 1)]
    column_labels = [
        f"S{index}" for index in range(structure.num_sboxes)
    ]
    seed_frame = pd.DataFrame(
        _output_rows(structure, seed_outputs),
        index=row_labels,
        columns=column_labels,
    )

    st.markdown("**Round S-box output differences (hex)**")
    edited = st.data_editor(
        seed_frame,
        key=(
            f"three_d_editor_{structure_sig[:12]}_"
            f"{st.session_state.get('three_d_seed_version', 0)}"
        ),
        num_rows="fixed",
        use_container_width=True,
        column_config={
            column: st.column_config.TextColumn(
                column, max_chars=width
            )
            for column in column_labels
        },
    )

    try:
        round_outputs = _bits_from_table(edited, structure)
    except ValueError as exc:
        st.error(str(exc))
        return

    control_columns = st.columns(3)
    show_all_wires = control_columns[0].checkbox(
        "Show all permutation wires",
        value=True,
        key="three_d_show_all",
    )
    show_inactive = control_columns[1].checkbox(
        "Show passive S-boxes",
        value=True,
        key="three_d_show_inactive",
    )
    show_labels = control_columns[2].checkbox(
        "Show S labels",
        value=True,
        key="three_d_show_labels",
    )

    try:
        from milpcrypt.three_d import build_wiring_figure
    except ImportError as exc:
        st.error(
            f"3D plotting requires plotly: {exc}. "
            'Install with `python -m pip install -e ".[ui]"`.'
        )
        return

    active_total = sum(
        1
        for output in round_outputs
        for sbox_index in range(structure.num_sboxes)
        if any(
            output[
                sbox_index * structure.bits :
                (sbox_index + 1) * structure.bits
            ]
        )
    )
    ciphertext = _ciphertext(round_outputs[-1], structure)
    cipher_hex = "".join(
        f"{int(''.join(str(bit) for bit in ciphertext[index:index + structure.bits]), 2):0{width}X}"
        for index in range(0, structure.block_bits, structure.bits)
    )

    metrics = st.columns(4)
    metrics[0].metric("Active S-boxes", active_total)
    metrics[1].metric("Rounds", structure.rounds)
    metrics[2].metric("S-boxes", structure.num_sboxes)
    metrics[3].metric("Ciphertext Δ", f"0x{cipher_hex}")

    try:
        figure = build_wiring_figure(
            name=structure.name,
            bits=structure.bits,
            num_sboxes=structure.num_sboxes,
            permutation=structure.permutation,
            round_outputs=round_outputs,
            show_all_wires=show_all_wires,
            show_inactive=show_inactive,
            show_labels=show_labels,
        )
    except Exception as exc:
        st.error(str(exc))
        return

    st.plotly_chart(figure, use_container_width=True, key="three_d_chart")

    html = figure.to_html(
        include_plotlyjs="cdn", full_html=True
    ).encode("utf-8")
    payload = {
        "structure": {
            "name": structure.name,
            "bits": structure.bits,
            "num_sboxes": structure.num_sboxes,
            "permutation": list(structure.permutation),
            "rounds": structure.rounds,
        },
        "round_outputs": [list(output) for output in round_outputs],
        "ciphertext": list(ciphertext),
        "ciphertext_hex": cipher_hex,
    }
    json_bytes = json.dumps(payload, indent=2).encode("utf-8")
    download_columns = st.columns(2)
    with download_columns[0]:
        _download(
            "Download interactive 3D HTML",
            html,
            "spn_characteristic_3d.html",
            "text/html",
            "three_d_editor_html",
        )
    with download_columns[1]:
        _download(
            "Download edited differences JSON",
            json_bytes,
            "spn_characteristic_edited.json",
            "application/json",
            "three_d_editor_json",
        )

    st.subheader("Active S-boxes by round")
    table_rows = []
    for round_index, output in enumerate(round_outputs, 1):
        active = [
            sbox_index
            for sbox_index in range(structure.num_sboxes)
            if any(
                output[
                    sbox_index * structure.bits :
                    (sbox_index + 1) * structure.bits
                ]
            )
        ]
        table_rows.append(
            {
                "round": round_index,
                "active": len(active),
                "S-boxes": ", ".join(str(index) for index in active),
            }
        )
    st.dataframe(
        pd.DataFrame(table_rows),
        use_container_width=True,
        hide_index=True,
    )

    with st.expander("Nasıl okunur?"):
        st.markdown(
            """
            - Her satır bir turun **S-box çıkış farkıdır**; hücreler 4-bit
              hex nibble'lardır (`0`–`F`).
            - Sıfır olmayan S-box kutuları **kırmızı** gösterilir.
            - O turdaki aktif çıkış bitlerinden permütasyonla giden kablolar
              **kırmızı**, tüm yapısal kablolar soluk gri gösterilir.
            - Son turun çıkış farkı permütasyondan geçirilerek **Ciphertext**
              satırı otomatik hesaplanır.
            - Hücreleri düzenleyince görünüm otomatik güncellenir.
            """
        )
