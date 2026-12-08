"""Local Streamlit UI for milpcrypt.

Launch with:
    python -m milpcrypt ui

The app is intentionally a thin layer over the public Python APIs so every
CLI operation is available as a form and every result can be downloaded.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

_PRESENT_PERMUTATION_TEXT = ",".join(
    str((16 * index) % 63) for index in range(63)
) + ",63"

from milpcrypt import (  # noqa: E402
    SBox,
    get_preset,
    list_presets,
    resolve_sbox,
)
from milpcrypt.report import (  # noqa: E402
    format_summary,
    write_ddt_csv,
    write_differential_report,
    write_differentials_csv,
    write_differentials_json,
)
from milpcrypt.thesis import run_checks  # noqa: E402


st.set_page_config(
    page_title="milpcrypt UI",
    page_icon="🔐",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def _hex_labels(bits: int) -> list[str]:
    width = max(1, (bits + 3) // 4)
    return [f"{value:0{width}X}" for value in range(1 << bits)]


def _path(value: str) -> Path:
    return Path(value).expanduser()


def _writer_bytes(writer, *args, suffix: str = ".dat", **kwargs) -> bytes:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / f"output{suffix}"
        writer(path, *args, **kwargs)
        return path.read_bytes()


def _download(label: str, data: bytes, name: str, mime: str, key: str) -> None:
    st.download_button(
        label,
        data=data,
        file_name=name,
        mime=mime,
        key=key,
        use_container_width=True,
    )


def _differential_frame(sbox, differentials, classes=None):
    lookup = {}
    if classes:
        lookup = {
            (item.delta_in, item.delta_out): category.value
            for category, items in classes.items()
            for item in items
        }
    rows = []
    for item in differentials:
        category = lookup.get((item.delta_in, item.delta_out), "")
        rows.append(
            {
                "in": item.delta_in_hex,
                "out": item.delta_out_hex,
                "wt": item.weight,
                "count": item.count,
                "possible": item.possible,
                "class": category,
            }
        )
    return pd.DataFrame(rows)


def _sidebar_sbox():
    st.sidebar.title("milpcrypt")
    st.sidebar.caption("MILP cryptanalysis lab")
    st.sidebar.divider()

    source = st.sidebar.radio(
        "S-box source",
        ("Preset", "Custom"),
        key="sbox_source",
    )
    if source == "Preset":
        keys = [preset.key for preset in list_presets()]
        key = st.sidebar.selectbox(
            "Preset",
            keys,
            format_func=lambda value: next(
                preset.name for preset in list_presets() if preset.key == value
            ),
            key="sbox_preset",
        )
        sbox = get_preset(key)
        st.sidebar.caption(f"{sbox.bits}-bit, {len(sbox)} values")
        return sbox

    spec = st.sidebar.text_area(
        "Hex nibbles or comma-separated values",
        key="custom_spec_input",
        height=110,
        placeholder="c56b90ad3ef84712\nor\n12,5,6,11,9,0,10,13,3,14,15,8,4,7,1,2",
    )
    if st.sidebar.button("Load custom S-box", key="load_custom_sbox"):
        try:
            sbox = SBox(spec, name="custom")
        except ValueError as exc:
            st.sidebar.error(str(exc))
        else:
            st.session_state["custom_sbox"] = sbox
            st.sidebar.success(f"Loaded {sbox.bits}-bit S-box")
    sbox = st.session_state.get("custom_sbox")
    if sbox is not None:
        st.sidebar.caption(
            f"Loaded: {sbox.name}, {sbox.bits}-bit, {len(sbox)} values"
        )
    else:
        st.sidebar.info("Enter an S-box and click Load.")
    return sbox


def _environment_status() -> None:
    import importlib.util

    packages = {
        "scipy": importlib.util.find_spec("scipy") is not None,
        "gurobipy": importlib.util.find_spec("gurobipy") is not None,
    }
    with st.sidebar.expander("Environment"):
        st.write(f"Python: {sys.version.split()[0]}")
        for name, available in packages.items():
            st.write(f"{name}: {'available' if available else 'missing'}")
        st.write(f"Repository: {ROOT}")


# ---------------------------------------------------------------------------
# S-box explorer
# ---------------------------------------------------------------------------
def render_sbox_tab(sbox) -> None:
    if sbox is None:
        st.warning("Load an S-box in the left sidebar first.")
        return

    summary = sbox.summary()
    st.subheader("S-box summary")
    columns = st.columns(5)
    columns[0].metric("Name", summary.name)
    columns[1].metric("Bits", summary.bits)
    columns[2].metric("Permutation", "yes" if summary.is_permutation else "no")
    columns[3].metric("Differential uniformity", summary.differential_uniformity)
    columns[4].metric("Branch number", summary.branch_number)

    columns = st.columns(4)
    columns[0].metric("Possible", summary.possible)
    columns[1].metric("Impossible", summary.impossible)
    columns[2].metric("Cutting targets", summary.other)
    columns[3].metric("Low-weight", summary.low_weight)

    with st.expander("Full textual summary"):
        st.code(format_summary(sbox, summary))

    st.subheader("Difference distribution table")
    if sbox.bits <= 5:
        labels = _hex_labels(sbox.bits)
        ddt = pd.DataFrame(sbox.ddt, index=labels, columns=labels)
        st.dataframe(ddt, use_container_width=True)
    else:
        st.info("The DDT is too large for inline display; use the CSV download.")

    st.subheader("Downloads")
    classes = sbox.classify_impossible()
    possible = sbox.possible_differentials(include_zero_path=True)
    impossible = sbox.impossible_differentials()

    ddt_bytes = _writer_bytes(write_ddt_csv, sbox, suffix=".csv")
    report_bytes = _writer_bytes(
        write_differential_report, sbox, suffix=".txt"
    )
    possible_csv = _writer_bytes(
        write_differentials_csv, sbox, possible, suffix=".csv"
    )
    impossible_csv = _writer_bytes(
        write_differentials_csv, sbox, impossible, classes, suffix=".csv"
    )
    possible_json = _writer_bytes(
        write_differentials_json,
        sbox,
        possible,
        suffix=".json",
        kind="possible",
    )
    impossible_json = _writer_bytes(
        write_differentials_json,
        sbox,
        impossible,
        classes,
        suffix=".json",
        kind="impossible",
    )

    columns = st.columns(3)
    with columns[0]:
        _download(
            "DDT CSV",
            ddt_bytes,
            f"{sbox.name}_ddt.csv",
            "text/csv",
            "sbox_ddt",
        )
        _download(
            "Possibles CSV",
            possible_csv,
            f"{sbox.name}_possibles.csv",
            "text/csv",
            "sbox_possible_csv",
        )
    with columns[1]:
        _download(
            "Bit-vector report TXT",
            report_bytes,
            f"{sbox.name}_differentials.txt",
            "text/plain",
            "sbox_report",
        )
        _download(
            "Impossibles CSV",
            impossible_csv,
            f"{sbox.name}_impossibles.csv",
            "text/csv",
            "sbox_impossible_csv",
        )
    with columns[2]:
        _download(
            "Possibles JSON",
            possible_json,
            f"{sbox.name}_possibles.json",
            "application/json",
            "sbox_possible_json",
        )
        _download(
            "Impossibles JSON",
            impossible_json,
            f"{sbox.name}_impossibles.json",
            "application/json",
            "sbox_impossible_json",
        )


# ---------------------------------------------------------------------------
# Differential paths
# ---------------------------------------------------------------------------
def render_differentials_tab(sbox) -> None:
    if sbox is None:
        st.warning("Load an S-box in the left sidebar first.")
        return

    st.subheader("Differential path browser")
    columns = st.columns(4)
    kind = columns[0].selectbox(
        "Set", ("all", "possible", "impossible"), key="diff_kind"
    )
    category_name = "all"
    if kind == "impossible":
        categories = [
            "all",
            "zero-nonzero",
            "nonzero-zero",
            "low-weight",
            "other",
        ]
        category_name = columns[1].selectbox(
            "Impossible class", categories, key="diff_class"
        )
    else:
        columns[1].caption("Class filtering applies to impossible paths.")
    include_zero = columns[2].checkbox(
        "Include (0,0)", value=True, key="diff_zero"
    )
    limit = columns[3].number_input(
        "Preview rows", min_value=10, max_value=1000, value=100,
        key="diff_limit",
    )

    classes = sbox.classify_impossible()
    if kind == "possible":
        differentials = list(
            sbox.possible_differentials(include_zero_path=include_zero)
        )
    elif kind == "impossible":
        if category_name == "all":
            differentials = list(sbox.impossible_differentials())
        else:
            category = next(
                member
                for member in classes
                if member.value == category_name
            )
            differentials = list(classes[category])
    else:
        differentials = list(sbox.iter_all_differentials())
    differentials.sort(key=lambda item: (item.delta_in, item.delta_out))

    st.metric("Matching paths", len(differentials))
    frame = _differential_frame(
        sbox, differentials, classes if kind != "possible" else None
    )
    st.dataframe(
        frame.head(int(limit)),
        use_container_width=True,
        hide_index=True,
    )
    if len(frame) > limit:
        st.caption(
            f"Showing {int(limit)} of {len(frame)} rows; exports include all."
        )

    csv_bytes = _writer_bytes(
        write_differentials_csv,
        sbox,
        differentials,
        classes if kind != "possible" else None,
        suffix=".csv",
    )
    json_bytes = _writer_bytes(
        write_differentials_json,
        sbox,
        differentials,
        classes if kind != "possible" else None,
        suffix=".json",
        kind=kind,
    )
    columns = st.columns(2)
    with columns[0]:
        _download(
            "Download matching CSV",
            csv_bytes,
            f"{sbox.name}_{kind}.csv",
            "text/csv",
            "diff_csv",
        )
    with columns[1]:
        _download(
            "Download matching JSON",
            json_bytes,
            f"{sbox.name}_{kind}.json",
            "application/json",
            "diff_json",
        )


# ---------------------------------------------------------------------------
# Convex hull
# ---------------------------------------------------------------------------
def render_hull_tab() -> None:
    st.subheader("Convex hull from a differential file")
    st.caption(
        "Upload a TXT bit-vector report or a differentials CSV. "
        "The default hull is over the possible paths; impossible paths are "
        "used as test points for cut counts."
    )

    uploaded = st.file_uploader(
        "Differential TXT/CSV",
        type=("txt", "csv"),
        key="hull_upload",
    )
    columns = st.columns(4)
    path_text = columns[0].text_input(
        "Or path",
        value="results/present_differentials.txt",
        key="hull_path",
    )
    set_kind = columns[1].selectbox(
        "Hull set",
        ("possibles", "impossibles", "all"),
        key="hull_set",
    )
    bits_value = columns[2].number_input(
        "Bits (0 = auto)", min_value=0, max_value=12, value=0,
        key="hull_bits",
    )
    preview = columns[3].number_input(
        "Preview facets", min_value=10, max_value=1000, value=100,
        key="hull_preview",
    )

    if uploaded is not None:
        suffix = Path(uploaded.name).suffix or ".txt"
        upload_dir = Path(tempfile.mkdtemp(prefix="milpcrypt_ui_"))
        input_path = upload_dir / f"upload{suffix}"
        input_path.write_bytes(uploaded.getvalue())
        source_label = uploaded.name
    else:
        input_path = _path(path_text)
        source_label = str(input_path)

    if st.button("Compute convex hull", key="hull_compute"):
        if not input_path.exists():
            st.error(f"Input file not found: {input_path}")
        else:
            try:
                from milpcrypt.hull import (
                    compute_convex_hull_from_file,
                    write_hull_csv,
                    write_hull_json,
                    write_hull_report,
                )
            except ImportError as exc:
                st.error(str(exc))
            else:
                try:
                    with st.spinner("Computing exact integer facets..."):
                        result = compute_convex_hull_from_file(
                            input_path,
                            set_kind=set_kind,
                            bits=int(bits_value) or None,
                        )
                except Exception as exc:
                    st.error(str(exc))
                else:
                    st.session_state["hull_result"] = result
                    st.session_state["hull_source"] = source_label
                    st.session_state["hull_writers"] = {
                        "report": write_hull_report,
                        "csv": write_hull_csv,
                        "json": write_hull_json,
                    }

    result = st.session_state.get("hull_result")
    if result is None:
        st.info("Choose an input and click Compute convex hull.")
        return
    if st.session_state.get("hull_source") != source_label:
        st.warning(
            "The displayed hull is from a previous input. "
            "Click Compute to refresh it."
        )

    st.subheader("Result")
    columns = st.columns(4)
    columns[0].metric("Hull points", result.num_points)
    columns[1].metric("Facets", result.num_inequalities)
    columns[2].metric("Cutting facets", result.num_cutting_inequalities)
    columns[3].metric(
        "Uncovered test points", result.num_uncovered_test_points
    )
    if result.num_uncovered_test_points:
        st.warning(
            "Some test points are inside the hull and cannot be separated "
            "by a facet."
        )

    rows = [
        {
            "id": index,
            "coefficients": str(inequality.coefficients),
            "constant": inequality.constant,
            "cuts": inequality.num_eliminated,
        }
        for index, inequality in enumerate(result.inequalities, 1)
    ]
    st.dataframe(
        pd.DataFrame(rows).head(int(preview)),
        use_container_width=True,
        hide_index=True,
    )
    if len(rows) > preview:
        st.caption(
            f"Showing {int(preview)} of {len(rows)} facets; exports include all."
        )

    writers = st.session_state.get("hull_writers", {})
    if writers:
        report_bytes = _writer_bytes(
            writers["report"], result, suffix=".txt"
        )
        csv_bytes = _writer_bytes(writers["csv"], result, suffix=".csv")
        json_bytes = _writer_bytes(writers["json"], result, suffix=".json")
        columns = st.columns(3)
        with columns[0]:
            _download(
                "Download hull report",
                report_bytes,
                "hull_report.txt",
                "text/plain",
                "hull_report",
            )
        with columns[1]:
            _download(
                "Download facets CSV",
                csv_bytes,
                "hull_facets.csv",
                "text/csv",
                "hull_csv",
            )
        with columns[2]:
            _download(
                "Download hull JSON",
                json_bytes,
                "hull.json",
                "application/json",
                "hull_json",
            )


# ---------------------------------------------------------------------------
# Active S-box model
# ---------------------------------------------------------------------------
def _spn_signature(*parts) -> str:
    payload = json.dumps(parts, sort_keys=True, default=str).encode()
    return hashlib.sha1(payload).hexdigest()


def _gurobi_available() -> bool:
    import importlib.util

    return importlib.util.find_spec("gurobipy") is not None


_MODE_CIPHER = "A cipher model built here"
_MODE_LP = "My own LP file"

_INEQUALITY_SOURCES = {
    "hull_all": "Convex hull — cut every impossible path (Sun / Sasaki)",
    "hull_other": (
        "Thesis method — drop the zero-I/O and branch-number (DBN) "
        "impossibles, reduce against the rest"
    ),
    "custom": "My own S-box inequalities (file or text)",
}
_INEQUALITY_HELP = {
    "hull_all": (
        "The cutting-off inequalities are the facets of the convex hull of "
        "the possible paths, reduced so that **every** impossible path is "
        "cut by at least one of them."
    ),
    "hull_other": (
        "Impossible paths with a zero input or a zero output difference "
        "(zero-I/O) and paths lighter than the differential branch number "
        "(DBN) are already removed by the zero-I/O and DBN constraints of "
        "the model, so they are dropped from the target set. The hull "
        "facets are reduced against the remaining 'other' paths only, "
        "which needs fewer inequalities."
    ),
    "custom": (
        "One inequality per line over `x0..x{n-1}` (input difference bits) "
        "and `y0..y{n-1}` (output difference bits), MSB first, e.g. "
        "`-x0 + x1 + x2 - x3 - y3 >= -2`. Numeric rows (2n coefficients "
        "then the constant of `a.x + c >= 0`), the hull CSV/JSON and the "
        "file downloaded below are accepted too."
    ),
}


def render_active_tab(sidebar_sbox) -> None:
    st.subheader("Minimum active S-boxes — Gurobi MILP solver")
    st.markdown(
        "**This is the tab that runs Gurobi.** It builds the MILP model of "
        "the cipher (state bits, S-box output bits, the bit permutation and "
        "the S-box inequalities) and solves it to find the **minimum number "
        "of active S-boxes** and a differential characteristic that attains "
        "it. You can also bring your own S-box inequalities or solve your "
        "own LP file."
    )
    gurobi_ready = _gurobi_available()
    if not gurobi_ready:
        st.error(
            "Gurobi is not installed in this Python environment, so models "
            "cannot be built or solved. Install it with "
            '`python -m pip install -e ".[milp]"` and restart the UI.'
        )

    mode = st.radio(
        "What do you want to solve?",
        (_MODE_CIPHER, _MODE_LP),
        horizontal=True,
        key="spn_mode",
    )
    if mode == _MODE_LP:
        _render_lp_mode(gurobi_ready)
    else:
        _render_cipher_mode(sidebar_sbox, gurobi_ready)


def _render_lp_mode(gurobi_ready: bool) -> None:
    st.markdown("#### Solve my own LP file")
    st.caption(
        "Upload a model in LP or MPS format; Gurobi solves it exactly as "
        "written. Tip: build a model under 'A cipher model built here', "
        "download its LP file, edit it and upload it again. If the variable "
        "names `x_r_i`, `y_r_i` and `a_r_j` are kept, the solution is also "
        "shown as a round-by-round characteristic."
    )
    uploaded = st.file_uploader(
        "LP or MPS model file",
        type=("lp", "mps", "rew", "rlp", "gz", "bz2"),
        key="lp_file",
    )
    with st.expander("Solver options"):
        time_limit = st.number_input(
            "Time limit (seconds; 0 = unlimited)",
            min_value=0,
            max_value=86400,
            value=60,
            key="lp_time_limit",
        )
        mip_gap = st.number_input(
            "MIP gap target",
            min_value=0.0,
            max_value=1.0,
            value=0.0,
            step=0.01,
            key="lp_mip_gap",
        )
        threads = st.number_input(
            "Threads (0 = Gurobi default)",
            min_value=0,
            max_value=64,
            value=0,
            key="lp_threads",
        )

    columns = st.columns(2)
    solve_clicked = columns[0].button(
        "Solve uploaded model with Gurobi",
        key="lp_solve",
        type="primary",
        disabled=not gurobi_ready or uploaded is None,
        use_container_width=True,
    )
    if columns[1].button(
        "Clear results", key="lp_clear", use_container_width=True
    ):
        st.session_state.pop("lp_result", None)

    signature = None
    if uploaded is not None:
        signature = _spn_signature(
            uploaded.name, hashlib.sha1(uploaded.getvalue()).hexdigest()
        )
    if solve_clicked and uploaded is not None:
        try:
            from milpcrypt.lpsolve import solve_lp_bytes

            with st.spinner("Gurobi is solving the uploaded model..."):
                result = solve_lp_bytes(
                    uploaded.getvalue(),
                    uploaded.name,
                    time_limit=int(time_limit) if time_limit > 0 else None,
                    mip_gap=float(mip_gap),
                    threads=int(threads) or None,
                )
        except Exception as exc:
            st.error(str(exc))
            st.session_state.pop("lp_result", None)
        else:
            st.session_state["lp_result"] = (signature, result)

    stored = st.session_state.get("lp_result")
    if stored is None:
        st.info(
            "Upload a model file and click **Solve uploaded model with "
            "Gurobi**."
        )
        return
    stored_signature, result = stored
    if uploaded is not None and stored_signature != signature:
        st.warning(
            "A different file is selected now; the result below belongs to "
            f"{result.source}. Click Solve to solve the new file."
        )

    st.subheader(f"Solution of {result.source}")
    if not result.has_solution:
        st.error(
            f"Gurobi found no feasible solution (status: {result.status})."
        )
    elif result.is_optimal:
        st.success(
            f"Gurobi solved the model to optimality: objective "
            f"**{result.objective:g}** ({result.sense})."
        )
    else:
        st.warning(
            f"The solve stopped with status {result.status}; the objective "
            f"{result.objective:g} is the best value found, not a proven "
            "optimum."
        )
    metrics = st.columns(4)
    metrics[0].metric(
        "Objective",
        "—" if result.objective is None else f"{result.objective:g}",
    )
    metrics[1].metric("Status", result.status)
    metrics[2].metric(
        "Gap",
        "—" if result.mip_gap is None else f"{100 * result.mip_gap:.2f}%",
    )
    metrics[3].metric("Solve time", f"{result.solve_time:.2f} s")
    st.code(result.format_text(limit=0 if result.rounds else 40))
    if result.has_solution:
        with st.expander(
            f"Nonzero variables ({len(result.nonzero_variables)} of "
            f"{len(result.variables)})"
        ):
            st.dataframe(
                pd.DataFrame(
                    result.nonzero_variables, columns=["variable", "value"]
                ),
                use_container_width=True,
                hide_index=True,
            )
        downloads = st.columns(2)
        with downloads[0]:
            _download(
                "Download solution JSON",
                json.dumps(result.to_dict(), indent=2).encode("utf-8"),
                "lp_solution.json",
                "application/json",
                "lp_solution_json",
            )
        with downloads[1]:
            _download(
                "Download all variable values (.sol)",
                result.format_sol().encode("utf-8"),
                "lp_solution.sol",
                "text/plain",
                "lp_solution_sol",
            )


def _render_cipher_mode(sidebar_sbox, gurobi_ready: bool) -> None:
    st.markdown("#### 1. Cipher")
    source = st.radio(
        "SPN definition",
        ("PRESENT preset", "Custom bit-permutation SPN"),
        horizontal=True,
        key="spn_source",
    )
    rounds = st.number_input(
        "Number of rounds / S-box layers",
        min_value=1,
        max_value=64,
        value=10,
        key="spn_rounds",
    )

    custom_sbox = None
    permutation_text = ""
    permutation_file = None
    convention = "destination"
    if source == "Custom bit-permutation SPN":
        st.markdown("**Custom S-box**")
        sbox_choice = st.radio(
            "S-box to use",
            ("Sidebar S-box", "Custom text"),
            horizontal=True,
            key="spn_sbox_choice",
        )
        if sbox_choice == "Sidebar S-box":
            if sidebar_sbox is None:
                st.error("Load an S-box in the left sidebar first.")
            else:
                custom_sbox = sidebar_sbox
                st.caption(f"Using {sidebar_sbox.name}, {sidebar_sbox.bits}-bit")
        else:
            custom_spec = st.text_input(
                "Custom S-box",
                value="c56b90ad3ef84712",
                key="spn_custom_sbox",
            )
            try:
                custom_sbox = resolve_sbox(custom_spec)
            except ValueError as exc:
                st.error(str(exc))

        st.markdown("**Bit permutation**")
        permutation_text = st.text_area(
            "Destination permutation (input bit i -> output bit permutation[i])",
            value=_PRESENT_PERMUTATION_TEXT,
            height=110,
            key="spn_permutation",
            help=(
                "The default is the PRESENT pLayer for a 64-bit state. "
                "Replace it for a different block size. Bit 0 is the least "
                "significant bit of the state and S-box j covers bits "
                "j*n .. j*n+n-1 (PRESENT numbering)."
            ),
        )
        permutation_file = st.file_uploader(
            "Or upload a permutation file",
            type=("txt", "json"),
            key="spn_permutation_file",
        )
        convention = st.radio(
            "Permutation convention",
            ("destination", "source"),
            horizontal=True,
            key="spn_convention",
        )

    model_sbox = get_preset("present") if source == "PRESENT preset" else custom_sbox

    # ------------------------------------------------------------------
    st.markdown("#### 2. S-box inequalities")
    inequality_source = st.radio(
        "Where do the S-box cutting-off inequalities come from?",
        tuple(_INEQUALITY_SOURCES),
        format_func=_INEQUALITY_SOURCES.get,
        key="spn_inequality_source",
    )
    st.caption(_INEQUALITY_HELP[inequality_source])

    sbox_inequalities = "milp"
    extension_k = 2
    custom_inequality_text = ""
    custom_inequality_name = "pasted text"
    if inequality_source == "custom":
        inequality_file = st.file_uploader(
            "S-box inequality file",
            type=("txt", "lp", "csv", "json"),
            key="spn_inequality_file",
        )
        pasted = st.text_area(
            "...or paste the inequalities here",
            height=140,
            key="spn_inequality_text",
            placeholder="-x0 + x1 + x2 - x3 - y3 >= -2\nx3 + y0 + y1 + y2 - y3 >= 0",
        )
        if inequality_file is not None:
            custom_inequality_text = inequality_file.getvalue().decode(
                "utf-8-sig", errors="replace"
            )
            custom_inequality_name = f"file {inequality_file.name}"
        else:
            custom_inequality_text = pasted
    else:
        sbox_inequalities = st.radio(
            "How to reduce the inequalities?",
            ("milp", "greedy", "extended", "all"),
            index=0,
            key="spn_inequalities",
            format_func={
                "milp": "MILP — smallest subset of the hull facets (Sasaki et al., set cover solved by Gurobi)",
                "greedy": "Greedy — Sun et al.'s greedy selection of hull facets",
                "extended": "Extended reduction — Boura & Coggia: extend the hull with sums of facets, then MILP set cover (fewest inequalities)",
                "all": "No reduction — every cutting hull facet",
            }.get,
        )
        if sbox_inequalities == "extended":
            extension_k = st.radio(
                "Extension size k (sum up to k facets that are tight at a "
                "common possible path)",
                (2, 3),
                horizontal=True,
                key="spn_extension_k",
                help=(
                    "k = 2 already gives the counts reported in the thesis "
                    "and takes about a second. k = 3 takes several seconds "
                    "and rarely helps."
                ),
            )
    st.caption(
        "Whatever you choose here, the model also contains, for every "
        "S-box, the **zero-I/O constraints** (2) and the "
        "**branch-number (DBN) constraint** (1). The inequalities chosen "
        "here are added on top of them."
    )

    def cut_set_for(sbox):
        from milpcrypt.spn import build_sbox_cut_set, custom_sbox_cut_set

        if sbox is None:
            raise ValueError("Choose a valid S-box first.")
        if inequality_source == "custom":
            if not custom_inequality_text.strip():
                raise ValueError(
                    "Upload or paste your S-box inequalities first."
                )
            return custom_sbox_cut_set(
                sbox, custom_inequality_text, source=custom_inequality_name
            )
        return build_sbox_cut_set(
            sbox,
            selection=sbox_inequalities,
            targets="other" if inequality_source == "hull_other" else "all",
            extension_k=int(extension_k),
        )

    cuts_signature = _spn_signature(
        model_sbox.to_hex if model_sbox is not None else None,
        inequality_source,
        sbox_inequalities,
        int(extension_k),
        custom_inequality_text,
    )
    if st.button(
        "Compute / reduce the S-box inequalities",
        key="spn_cuts_button",
        disabled=not gurobi_ready,
        help=(
            "Shows the inequality set that the model will use, with the "
            "impossible-path counts, without building the whole model."
        ),
    ):
        try:
            with st.spinner("Computing the S-box inequalities..."):
                cut_set = cut_set_for(model_sbox)
        except Exception as exc:
            st.error(str(exc))
            st.session_state.pop("spn_cuts", None)
        else:
            st.session_state["spn_cuts"] = (cuts_signature, cut_set)

    stored_cuts = st.session_state.get("spn_cuts")
    if stored_cuts is not None and stored_cuts[0] == cuts_signature:
        _show_cut_set(stored_cuts[1], key="spn_cuts_preview")

    # ------------------------------------------------------------------
    st.markdown("#### 3. Build and solve")
    with st.expander("Solver options"):
        max_window = max(0, int(rounds) - 1)
        default_window = min(5, max_window)
        window_size = st.number_input(
            "Window size (0 = none)",
            min_value=0,
            max_value=64,
            value=default_window,
            key="spn_window",
            help=(
                "Add lower bounds from a K-round submodel at every window. "
                "For PRESENT-10 use 5. K must be smaller than the round count."
            ),
        )
        # A window as long as the cipher adds nothing; skip it instead of
        # failing when the round count is lowered below the window size.
        effective_window = (
            int(window_size) if int(window_size) < int(rounds) else 0
        )
        if int(window_size) and not effective_window:
            st.warning(
                "Window size must be smaller than the number of rounds, so "
                "no window bound is used for this model."
            )
        time_limit = st.number_input(
            "Main solve time limit (seconds; 0 = unlimited)",
            min_value=0,
            max_value=3600,
            value=60,
            key="spn_time_limit",
        )
        window_time_limit = st.number_input(
            "Window submodel time limit (seconds; 0 = unlimited)",
            min_value=0,
            max_value=3600,
            value=600,
            key="spn_window_time_limit",
        )
        mip_gap = st.number_input(
            "MIP gap target",
            min_value=0.0,
            max_value=1.0,
            value=0.0,
            step=0.01,
            key="spn_mip_gap",
        )
        threads = st.number_input(
            "Threads (0 = Gurobi default)",
            min_value=0,
            max_value=64,
            value=0,
            key="spn_threads",
        )

    signature = _spn_signature(
        source,
        int(rounds),
        custom_sbox.to_hex if custom_sbox is not None else None,
        permutation_text,
        permutation_file.getvalue() if permutation_file is not None else None,
        convention,
        cuts_signature,
        effective_window,
        int(window_time_limit),
    )

    def build_spn():
        from milpcrypt.spn import SPN, parse_permutation

        if source == "PRESENT preset":
            return SPN.present(rounds=int(rounds))
        if custom_sbox is None:
            raise ValueError("Choose a valid custom S-box first.")
        if permutation_file is not None:
            text = permutation_file.getvalue().decode("utf-8")
        else:
            text = permutation_text
        permutation = parse_permutation(text, convention=convention)
        return SPN(
            name=f"custom-{custom_sbox.name}",
            sbox=custom_sbox,
            permutation=permutation,
            rounds=int(rounds),
        )

    def build_model():
        from milpcrypt.spn import SPNModel

        spn = build_spn()
        return SPNModel(
            spn,
            sbox_inequalities=cut_set_for(spn.sbox),
            window_size=effective_window or None,
            window_time_limit=(
                int(window_time_limit) if window_time_limit > 0 else None
            ),
        )

    columns = st.columns(3)
    solve_clicked = columns[0].button(
        "Solve with Gurobi",
        key="spn_solve",
        type="primary",
        disabled=not gurobi_ready,
        use_container_width=True,
        help=(
            "Build the MILP model if needed, then let Gurobi minimise the "
            "number of active S-boxes."
        ),
    )
    build_clicked = columns[1].button(
        "Build model only (LP file)",
        key="spn_build",
        disabled=not gurobi_ready,
        use_container_width=True,
        help=(
            "Build the MILP model without solving it, to inspect its size "
            "or download the Gurobi LP file."
        ),
    )
    clear_clicked = columns[2].button(
        "Clear results", key="spn_clear", use_container_width=True
    )

    if clear_clicked:
        for key in ("spn_model", "spn_solution", "spn_signature", "spn_cuts"):
            st.session_state.pop(key, None)

    if build_clicked or solve_clicked:
        if (
            st.session_state.get("spn_signature") != signature
            or "spn_model" not in st.session_state
        ):
            try:
                with st.spinner(
                    "Building the MILP model (S-box cuts, window bound)..."
                ):
                    model = build_model()
            except Exception as exc:
                st.error(str(exc))
                st.session_state.pop("spn_model", None)
                st.session_state.pop("spn_signature", None)
                st.session_state.pop("spn_solution", None)
                model = None
            else:
                st.session_state["spn_model"] = model
                st.session_state["spn_signature"] = signature
                st.session_state["spn_solution"] = None
        if solve_clicked:
            model = st.session_state.get("spn_model")
            if model is not None:
                try:
                    with st.spinner(
                        "Gurobi is solving the MILP. This can take a while..."
                    ):
                        solution = model.solve(
                            time_limit=(
                                int(time_limit) if time_limit > 0 else None
                            ),
                            mip_gap=float(mip_gap),
                            output=False,
                            threads=int(threads) or None,
                        )
                except Exception as exc:
                    st.error(str(exc))
                else:
                    st.session_state["spn_solution"] = solution

    model = st.session_state.get("spn_model")
    if model is None:
        st.info(
            "Nothing has been solved yet. Choose the settings above and "
            "click **Solve with Gurobi**."
        )
        return
    if st.session_state.get("spn_signature") != signature:
        st.warning(
            "Settings changed after this model was built. "
            "Click Solve with Gurobi (or Build model only) to rebuild."
        )
        return

    st.subheader("Model")
    st.code(model.summary().format_text())
    with st.expander(
        f"S-box inequalities used by this model "
        f"({model.sbox_cuts.num_selected})"
    ):
        _show_cut_set(model.sbox_cuts, key="spn_cuts_model")
    lp_name = "spn_model.lp"
    with tempfile.TemporaryDirectory() as directory:
        lp_path = Path(directory) / lp_name
        model.to_lp(lp_path)
        lp_bytes = lp_path.read_bytes()
    _download(
        "Download Gurobi LP model",
        lp_bytes,
        lp_name,
        "text/plain",
        "spn_lp",
    )

    solution = st.session_state.get("spn_solution")
    if solution is None:
        st.info(
            "The model is built but not solved. Click **Solve with Gurobi** "
            "to compute the minimum and its characteristic."
        )
        return

    st.subheader("Solution")
    from milpcrypt.spn import impossible_paths_in

    invalid = impossible_paths_in(solution, model.spn.sbox)
    if invalid:
        width = max(1, (solution.bits + 3) // 4)
        shown = ", ".join(
            f"R{round_number} S{sbox_index}: "
            f"{delta_in:0{width}X}->{delta_out:0{width}X}"
            for round_number, sbox_index, delta_in, delta_out in invalid[:8]
        )
        st.error(
            f"The S-box inequalities do not cut every impossible path, and "
            f"this characteristic uses {len(invalid)} impossible S-box "
            f"transition(s) ({shown}{' ...' if len(invalid) > 8 else ''}). "
            f"**{solution.num_active_sboxes}** is only a lower bound; add "
            "inequalities that cut these paths."
        )
    elif solution.is_optimal:
        st.success(
            f"Gurobi proved the minimum: {solution.rounds}-round "
            f"{solution.spn_name} has at least "
            f"**{solution.num_active_sboxes} active S-boxes**. The "
            "characteristic below attains it."
        )
        if model.sbox_cuts.uncovered:
            st.info(
                f"The S-box inequalities leave "
                f"{len(model.sbox_cuts.uncovered)} impossible paths uncut, "
                "but this characteristic uses only possible S-box "
                "transitions, so the minimum is still exact."
            )
    columns = st.columns(4)
    columns[0].metric("Active S-boxes", solution.num_active_sboxes)
    columns[1].metric("Status", solution.status)
    columns[2].metric(
        "Gap",
        "0.00%" if solution.mip_gap is None else f"{100*solution.mip_gap:.2f}%",
    )
    columns[3].metric("Solve time", f"{solution.solve_time:.2f} s")
    if not solution.is_optimal:
        st.warning(
            "Time limit reached: this is the best characteristic found, "
            "not a proof of optimality."
        )
    st.code(solution.format_text())
    st.caption(
        "To step through this characteristic in 3D, open the **3D editor** "
        "tab and choose **Structure: Solved model**; its input difference "
        "is filled in from this solution."
    )
    solution_json = json.dumps(
        solution.to_dict(), indent=2
    ).encode("utf-8")
    _download(
        "Download solution JSON",
        solution_json,
        "spn_solution.json",
        "application/json",
        "spn_solution_json",
    )


def _show_cut_set(cut_set, *, key: str) -> None:
    """Statistics, inequality list and downloads for an S-box cut set."""
    if cut_set.uncovered:
        st.warning(
            f"{len(cut_set.uncovered)} impossible S-box paths are cut "
            "neither by these inequalities nor by the zero-I/O / "
            "branch-number constraints. The model is then a relaxation: "
            "its result is a lower bound."
        )
    st.code(cut_set.format_stats())
    st.dataframe(
        pd.DataFrame(
            {
                "inequality": cut_set.expressions(),
                "impossible paths cut": [
                    item.num_eliminated for item in cut_set.inequalities
                ],
            },
            index=range(1, cut_set.num_selected + 1),
        ),
        use_container_width=True,
    )
    downloads = st.columns(2)
    with downloads[0]:
        _download(
            "Download S-box inequalities (TXT, reusable as input)",
            cut_set.format_text().encode("utf-8"),
            "sbox_inequalities.txt",
            "text/plain",
            f"{key}_txt",
        )
    with downloads[1]:
        _download(
            "Download S-box inequalities (JSON)",
            json.dumps(cut_set.to_dict(), indent=2).encode("utf-8"),
            "sbox_inequalities.json",
            "application/json",
            f"{key}_json",
        )


# ---------------------------------------------------------------------------
# 3D characteristic
# ---------------------------------------------------------------------------
def render_three_d_tab(sbox=None) -> None:
    from milpcrypt.ui_3d_editor import render_3d_editor_tab

    render_3d_editor_tab(sbox)


# ---------------------------------------------------------------------------
# Thesis validation
# ---------------------------------------------------------------------------
def render_thesis_tab() -> None:
    st.subheader("Thesis consistency checks")
    st.caption(
        "Checks the counts and DDTs printed in the thesis against "
        "recomputed values. The two current PRESENT failures are "
        "data-consistency findings, not solver errors."
    )
    if st.button("Run thesis checks", key="thesis_run"):
        checks = run_checks()
        st.session_state["thesis_checks"] = checks
    checks = st.session_state.get("thesis_checks")
    if checks is None:
        st.info("Click Run thesis checks.")
        return

    passed = sum(1 for check in checks if check.ok)
    failed = len(checks) - passed
    columns = st.columns(2)
    columns[0].metric("Passed", passed)
    columns[1].metric("Failed", failed)

    rows = [
        {
            "group": check.group,
            "subject": check.subject,
            "item": check.item,
            "thesis": check.thesis_value,
            "computed": check.computed_value,
            "status": "PASS" if check.ok else "FAIL",
            "note": check.note,
        }
        for check in checks
    ]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    data = json.dumps(
        [asdict(check) for check in checks], indent=2
    ).encode("utf-8")
    _download(
        "Download check results JSON",
        data,
        "thesis_checks.json",
        "application/json",
        "thesis_json",
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
def render_tests_tab() -> None:
    st.subheader("Run the test suite")
    st.caption(
        "Runs `python -m pytest` in the repository root and shows the output. "
        "The full suite takes roughly 15-20 seconds."
    )
    if st.button("Run pytest", key="tests_run"):
        try:
            with st.spinner("Running pytest..."):
                completed = subprocess.run(
                    [sys.executable, "-m", "pytest", "-q"],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    timeout=600,
                )
        except Exception as exc:
            st.error(str(exc))
        else:
            st.session_state["test_output"] = {
                "code": completed.returncode,
                "stdout": completed.stdout,
                "stderr": completed.stderr,
            }
    output = st.session_state.get("test_output")
    if output is None:
        st.info("Click Run pytest.")
        return
    st.metric("Exit code", output["code"])
    st.code(output["stdout"] or "(no stdout)")
    if output["stderr"]:
        st.code(output["stderr"])


# ---------------------------------------------------------------------------
# Help
# ---------------------------------------------------------------------------
def render_help_tab() -> None:
    st.subheader("Quick guide")
    st.markdown(
        """
        **1. S-box / Differentials.** Choose a preset or paste a custom S-box
        in the sidebar. Browse the DDT and download the bit-vector report,
        possible paths, impossible paths, CSV, or JSON.

        **2. Hull.** Upload the TXT or CSV from the differential tab, choose
        the set to hull, and compute exact integer facets. Download the text,
        CSV, or JSON.

        **3. Active S-boxes (Gurobi).** This is the tab that runs the
        Gurobi MILP solver. Use the PRESENT preset or provide a custom
        S-box and destination bit permutation, then click **Solve with
        Gurobi** to get the minimum number of active S-boxes and a
        characteristic attaining it. For PRESENT-10, keep
        `window size = 5` to prove the 20-box bound in seconds. **Build
        model only** builds the model without solving, to download its
        Gurobi LP file.

        **4. 3D editor.** Enter only the round-1 S-box input difference.
        Every active S-box then gets a combobox listing its possible DDT
        output differences with counts/probabilities. Select one per active
        S-box; when a round is complete the next round is generated. Active
        cubes show Δin above and the chosen Δout below. The total
        characteristic probability is the product of the chosen path
        probabilities. R1 is at the top and the background is white.

        **Numbering.** Bits and S-boxes are numbered as in the PRESENT
        paper: bit 0 is the least significant bit of the state and S0 is the
        least significant (rightmost) nibble, so the hex state
        `0x0000000000004004` activates S0 and S3. This applies to the
        solver output, the 3D editor, and custom permutations.

        **5. Thesis checks.** Run the automated count/DDT comparison.

        **6. Tests.** Run the project test suite without a terminal.

        The S-box selected in the sidebar is used by the S-box, differential,
        and custom-SPN tabs. The hull tab takes its own file input.
        """
    )
    st.info(
        "PRINCE and KLEIN currently need non-bit-permutation linear layers, "
        "which are not implemented yet. Custom SPNs with a bit permutation "
        "are supported."
    )
    st.markdown(
        "Repository: <https://github.com/johnNash319/milpcrypt>  \n"
        "Full command/API guide: [`USAGE.md`](https://github.com/johnNash319/milpcrypt/blob/main/USAGE.md)"
    )


# ---------------------------------------------------------------------------
# Page layout
# ---------------------------------------------------------------------------
def main() -> None:
    st.title("milpcrypt UI")
    st.caption(
        "A graphical front-end for the MILP cryptanalysis toolkit. "
        "No terminal arguments required."
    )
    sbox = _sidebar_sbox()
    _environment_status()

    tabs = st.tabs(
        [
            "S-box",
            "Differentials",
            "Convex hull",
            "Active S-boxes (Gurobi)",
            "3D editor",
            "Thesis checks",
            "Tests",
            "Help",
        ]
    )
    with tabs[0]:
        render_sbox_tab(sbox)
    with tabs[1]:
        render_differentials_tab(sbox)
    with tabs[2]:
        render_hull_tab()
    with tabs[3]:
        render_active_tab(sbox)
    with tabs[4]:
        render_three_d_tab(sbox)
    with tabs[5]:
        render_thesis_tab()
    with tabs[6]:
        render_tests_tab()
    with tabs[7]:
        render_help_tab()


main()
