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


def render_active_tab(sidebar_sbox) -> None:
    st.subheader("SPN MILP model and minimum active S-boxes")
    st.caption(
        "PRESENT-10 is proven at 20 active S-boxes with a 5-round window "
        "decomposition. The default settings below reproduce that result."
    )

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
                "Replace it for a different block size."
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

    with st.expander("Solver and cut-set options"):
        sbox_inequalities = st.selectbox(
            "S-box cutting-off set",
            ("milp", "greedy", "all"),
            index=0,
            key="spn_inequalities",
        )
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
        if int(window_size) >= int(rounds):
            st.warning(
                "Window size must be smaller than the number of rounds; "
                "use 0 to disable windows."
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
        sbox_inequalities,
        int(window_size),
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

        return SPNModel(
            build_spn(),
            sbox_inequalities=sbox_inequalities,
            window_size=int(window_size) or None,
            window_time_limit=(
                int(window_time_limit) if window_time_limit > 0 else None
            ),
        )

    columns = st.columns(3)
    build_clicked = columns[0].button(
        "Build model / LP", key="spn_build", use_container_width=True
    )
    solve_clicked = columns[1].button(
        "Solve minimum", key="spn_solve", use_container_width=True
    )
    clear_clicked = columns[2].button(
        "Clear results", key="spn_clear", use_container_width=True
    )

    if clear_clicked:
        for key in ("spn_model", "spn_solution", "spn_signature"):
            st.session_state.pop(key, None)

    if build_clicked or solve_clicked:
        if (
            st.session_state.get("spn_signature") != signature
            or "spn_model" not in st.session_state
        ):
            try:
                with st.spinner("Building SPN model and S-box cuts..."):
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
                        "Solving MILP. This can take a while..."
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
        st.info("Choose the settings and click Build model or Solve minimum.")
        return
    if st.session_state.get("spn_signature") != signature:
        st.warning(
            "Settings changed after this model was built. "
            "Click Build model or Solve minimum to rebuild."
        )
        return

    st.subheader("Model")
    st.code(model.summary().format_text())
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
        st.info("Click Solve minimum to compute the active-S-box characteristic.")
        return

    st.subheader("Solution")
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
        "Open the **3D view** tab to inspect this characteristic as an "
        "interactive 3D model."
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


# ---------------------------------------------------------------------------
# 3D characteristic
# ---------------------------------------------------------------------------
def render_three_d_tab() -> None:
    st.subheader("3D differential characteristic")
    st.caption(
        "Rounds are horizontal layers, S-boxes are nodes, and the lines show "
        "the permutation/differential propagation. Drag to rotate and scroll "
        "to zoom. Hover over an S-box to see its Δin and Δout."
    )

    solution = st.session_state.get("spn_solution")
    if solution is None:
        st.info(
            "Solve a model in the **Active S-boxes** tab first, or run the "
            "PRESENT-10 demo below."
        )
        if st.button(
            "Solve PRESENT-10 demo (20 active S-boxes)",
            key="three_d_demo",
        ):
            try:
                from milpcrypt.spn import SPN, SPNModel

                with st.spinner(
                    "Building and solving PRESENT-10 (window 5)..."
                ):
                    probe = SPNModel(SPN.present(10), window_size=5)
                    solution = probe.solve(time_limit=60)
            except Exception as exc:
                st.error(str(exc))
            else:
                st.session_state["spn_solution"] = solution
                st.session_state["spn_model"] = probe
        solution = st.session_state.get("spn_solution")
        if solution is None:
            return

    try:
        import plotly.graph_objects as go  # noqa: F401
        from milpcrypt.three_d import build_characteristic_figure
    except ImportError as exc:
        st.error(
            f"3D plotting requires plotly: {exc}. "
            'Install with `python -m pip install -e ".[ui]"`.'
        )
        return

    if not getattr(solution, "permutation", None):
        st.error(
            "This solution has no permutation data. Re-solve it with the "
            "current version and try again."
        )
        return

    columns = st.columns(4)
    columns[0].metric("Active S-boxes", solution.num_active_sboxes)
    columns[1].metric("Rounds", solution.rounds)
    columns[2].metric("Status", solution.status)
    columns[3].metric(
        "Gap",
        "0.00%" if solution.mip_gap is None else f"{100*solution.mip_gap:.2f}%",
    )
    if not solution.is_optimal:
        st.warning(
            "This characteristic is the best found before the time limit; "
            "it is not proven optimal."
        )

    columns = st.columns(3)
    mode_label = columns[0].radio(
        "Connections",
        ("Active bit paths", "Active S-box links", "All structural links"),
        horizontal=False,
        key="three_d_edges",
    )
    mode = {
        "Active bit paths": "bits",
        "Active S-box links": "sboxes",
        "All structural links": "all",
    }[mode_label]
    max_round = columns[1].slider(
        "Rounds shown",
        min_value=1,
        max_value=solution.rounds,
        value=solution.rounds,
        key=f"three_d_max_round_{solution.rounds}",
    )
    show_inactive = columns[2].checkbox(
        "Show passive S-boxes", value=True, key="three_d_inactive"
    )
    show_labels = columns[2].checkbox(
        "Show active S-box labels", value=True, key="three_d_labels"
    )

    try:
        figure = build_characteristic_figure(
            solution,
            connection_mode=mode,
            max_round=int(max_round),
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
    _download(
        "Download interactive 3D HTML",
        html,
        "spn_characteristic_3d.html",
        "text/html",
        "three_d_html",
    )

    st.subheader("Active S-boxes by round")
    width = max(1, (solution.bits + 3) // 4)
    rows = []
    for item in solution.round_data[: int(max_round)]:
        paths = []
        for index in item.active_sboxes:
            delta_in, delta_out = item.sbox_paths[index]
            paths.append(
                f"S{index}: 0x{delta_in:0{width}X}→0x{delta_out:0{width}X}"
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

    with st.expander("How to read the 3D view"):
        st.markdown(
            """
            - Each horizontal layer is one round.
            - Grey nodes are passive S-boxes; orange nodes are active.
            - Gold lines are active propagation into an active next-round
              S-box; orange lines enter a passive S-box.
            - Hover over a node to see its round, index, Δin, and Δout.
            - Use the connection selector to switch between individual active
              bit paths, aggregated S-box links, and all structural links.
            """
        )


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

        **3. Active S-boxes.** Use the PRESENT preset or provide a custom
        S-box and destination bit permutation. For PRESENT-10, keep
        `window size = 5` to prove the 20-box bound in seconds. Build the
        model to download its Gurobi LP file, or solve to get the
        characteristic.

        **4. 3D view.** After solving, inspect the characteristic as an
        interactive 3D model: rounds are layers, active S-boxes are
        highlighted, and permutation paths are drawn. If no solution exists,
        the tab can solve the PRESENT-10 demo.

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
            "Active S-boxes",
            "3D view",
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
        render_three_d_tab()
    with tabs[5]:
        render_thesis_tab()
    with tabs[6]:
        render_tests_tab()
    with tabs[7]:
        render_help_tab()


main()
