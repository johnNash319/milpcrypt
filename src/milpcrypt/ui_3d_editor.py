"""Input-driven editable 3D characteristic page."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

import pandas as pd
import streamlit as st

from milpcrypt import SBox, get_preset
from milpcrypt.propagation import OutputRule, propagate_input_difference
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


def _hex_width(bits: int) -> int:
    return max(1, (bits + 3) // 4)


def _bits_to_hex(bits) -> str:
    width = max(1, (len(bits) + 3) // 4)
    value = 0
    for bit in bits:
        value = (value << 1) | (1 if bit else 0)
    return f"{value:0{width}X}"


def _bits_to_nibbles(bits, structure: _Structure) -> list[str]:
    width = _hex_width(structure.bits)
    row: list[str] = []
    for sbox_index in range(structure.num_sboxes):
        offset = sbox_index * structure.bits
        value = 0
        for bit in bits[offset : offset + structure.bits]:
            value = (value << 1) | (1 if bit else 0)
        row.append(f"{value:0{width}X}")
    return row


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
    bits: list[int] = []
    for cell in row.tolist():
        value = _parse_cell(cell, structure.bits)
        bits.extend(
            int(bit) for bit in f"{value:0{structure.bits}b}"
        )
    if len(bits) != structure.block_bits:
        raise ValueError("girdi satırı blok boyutuyla uyuşmuyor")
    return tuple(bits)


def _ciphertext_hex(bits, structure: _Structure) -> str:
    width = _hex_width(structure.bits)
    chunks = []
    for sbox_index in range(structure.num_sboxes):
        offset = sbox_index * structure.bits
        value = 0
        for bit in bits[offset : offset + structure.bits]:
            value = (value << 1) | (1 if bit else 0)
        chunks.append(f"{value:0{width}X}")
    return "".join(chunks)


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
    st.subheader("Input-driven 3D differential characteristic")
    st.caption(
        "Only the round-1 S-box input difference is editable. The selected "
        "S-box output rule propagates the difference through every round; "
        "intermediate values are computed and shown read-only."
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

    rounds_input = 10
    if structure_choice == "Solved model":
        sbox = _sbox_for_solution(solution, sidebar_sbox)
        if sbox is None:
            st.error(
                "This solved structure is missing its S-box. Solve it again "
                "in the Active S-boxes tab."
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
                "solved_input": (
                    list(solved_input) if solved_input is not None else None
                ),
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
    column_labels = [f"S{i}" for i in range(structure.num_sboxes)]
    row_labels = [f"R{i}" for i in range(1, structure.rounds + 1)]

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
        example_bits[structure.bits - 1] = 1
        input_bits = tuple(example_bits)
    else:
        input_bits = tuple(0 for _ in range(structure.block_bits))

    input_key = (
        f"three_d_input_{structure_sig[:12]}_"
        f"{st.session_state.get('three_d_input_version', 0)}"
    )
    st.markdown("**Round-1 input difference (only editable field)**")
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

    rule_labels = {
        rule.label: rule
        for rule in (
            OutputRule.MAX_PROBABILITY,
            OutputRule.LOWEST_WEIGHT,
            OutputRule.FIRST,
        )
    }
    rule_label = st.selectbox(
        "S-box output selection rule",
        list(rule_labels),
        key="three_d_rule",
    )
    rule = rule_labels[rule_label]
    st.caption(
        "An S-box input difference can have several possible output "
        "differences. The selected rule chooses one possible output at every "
        "active S-box; changing the rule changes the propagated trail."
    )

    try:
        result = propagate_input_difference(
            structure.sbox,
            structure.permutation,
            input_difference=input_bits,
            rounds=structure.rounds,
            rule=rule,
            name=structure.name,
        )
    except ValueError as exc:
        st.error(str(exc))
        return

    controls = st.columns(3)
    show_all_wires = controls[0].checkbox(
        "Show all permutation wires (thin grey)",
        value=True,
        key="three_d_show_all",
    )
    show_inactive = controls[1].checkbox(
        "Show passive S-boxes",
        value=True,
        key="three_d_show_inactive",
    )
    show_labels = controls[2].checkbox(
        "Show S-box labels",
        value=True,
        key="three_d_show_labels",
    )

    ciphertext = result.ciphertext_difference
    metrics = st.columns(4)
    metrics[0].metric("Total active S-boxes", result.total_active_sboxes)
    metrics[1].metric("Rounds", result.rounds)
    metrics[2].metric("Input Δ", f"0x{_bits_to_hex(input_bits)}")
    metrics[3].metric(
        "Ciphertext Δ",
        f"0x{_ciphertext_hex(ciphertext, structure)}",
    )

    try:
        figure = build_wiring_figure(
            name=structure.name,
            bits=structure.bits,
            num_sboxes=structure.num_sboxes,
            permutation=structure.permutation,
            round_outputs=[item.state_out for item in result.round_data],
            round_inputs=[item.state_in for item in result.round_data],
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
    payload = result.to_dict()
    payload["sbox"] = structure.sbox.to_hex
    json_bytes = json.dumps(payload, indent=2).encode("utf-8")
    downloads = st.columns(2)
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
            "Download propagated characteristic JSON",
            json_bytes,
            "spn_characteristic_propagated.json",
            "application/json",
            "three_d_editor_json",
        )

    st.subheader("Automatically computed round input differences")
    input_rows = [
        _bits_to_nibbles(item.state_in, structure)
        for item in result.round_data
    ]
    st.dataframe(
        pd.DataFrame(
            input_rows,
            index=row_labels,
            columns=column_labels,
        ),
        use_container_width=True,
    )
    with st.expander("Round output differences (read-only)"):
        output_rows = [
            _bits_to_nibbles(item.state_out, structure)
            for item in result.round_data
        ]
        st.dataframe(
            pd.DataFrame(
                output_rows,
                index=row_labels,
                columns=column_labels,
            ),
            use_container_width=True,
        )

    st.subheader("Propagation per round")
    rows = []
    for item in result.round_data:
        paths = []
        for index in item.active_sboxes:
            delta_in, delta_out = item.sbox_paths[index]
            paths.append(
                f"S{index}: {delta_in:0{width}X}→{delta_out:0{width}X}"
            )
        rows.append(
            {
                "round": item.round,
                "active": item.active_count,
                "S-boxes": ", ".join(str(index) for index in item.active_sboxes),
                "paths": "; ".join(paths),
            }
        )
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    with st.expander("Nasıl okunur?"):
        st.markdown(
            """
            - Tek düzenlenebilir alan **R1 giriş farkıdır**; her S-box için
              bir hex nibble gir (`0`–`F`).
            - Her aktif S-box için seçilen kurala göre olası bir çıkış farkı
              seçilir ve permütasyonla bir sonraki tura taşınır.
            - Aktif S-box küpleri kırmızı, çıkış farkı bitlerinden gelen
              kablolar kırmızıdır. Büyük küplerin alt yüzeyinden çıkan
              kablolar hangi S-box'a ait olduğunu gösterir.
            - R1 en üsttedir; turlar aşağı doğru ilerler ve en altta
              ciphertext satırı bulunur.
            - Tüm permütasyon kabloları ince gri olarak varsayılan açıktır;
              aktif kırmızı yolu daha net görmek için istersen kapatabilirsin.
            - Her 4-bit S-box'tan dört ayrı bit kablosu çıkar; küpün alt
              yüzeyindeki konumları hangi S-box'a ait olduklarını gösterir.
            """
        )
