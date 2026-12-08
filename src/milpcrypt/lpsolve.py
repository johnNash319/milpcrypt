"""Solve a user-supplied LP/MPS model file with Gurobi.

This is for models written or edited by hand (for example an LP file exported
by ``active-sboxes --lp`` whose S-box inequalities were replaced).  The model
is solved exactly as it is in the file.

If the variables follow the milpcrypt naming (``x_r_i`` state bits, ``y_r_i``
S-box output bits, ``a_r_j`` active-S-box flags), the solution is also shown
as a round-by-round characteristic.
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

try:
    import gurobipy as gp
    from gurobipy import GRB
except ImportError as exc:  # pragma: no cover - exercised when gurobi is absent
    raise ImportError(
        "solving LP files requires gurobipy; install with "
        'python -m pip install -e ".[milp]"'
    ) from exc

_STATUS_NAMES = {
    GRB.LOADED: "LOADED",
    GRB.OPTIMAL: "OPTIMAL",
    GRB.INFEASIBLE: "INFEASIBLE",
    GRB.INF_OR_UNBD: "INF_OR_UNBD",
    GRB.UNBOUNDED: "UNBOUNDED",
    GRB.CUTOFF: "CUTOFF",
    GRB.ITERATION_LIMIT: "ITERATION_LIMIT",
    GRB.NODE_LIMIT: "NODE_LIMIT",
    GRB.TIME_LIMIT: "TIME_LIMIT",
    GRB.SOLUTION_LIMIT: "SOLUTION_LIMIT",
    GRB.INTERRUPTED: "INTERRUPTED",
    GRB.NUMERIC: "NUMERIC",
    GRB.SUBOPTIMAL: "SUBOPTIMAL",
}
_MODEL_SUFFIXES = (".lp", ".mps", ".rew", ".rlp")
_COMPRESSION_SUFFIXES = (".gz", ".bz2", ".zip", ".7z")
_NAMED = re.compile(r"^([axy])_(\d+)_(\d+)$")


@dataclass(frozen=True)
class LPRound:
    """One round of a characteristic recognised in an LP solution."""

    round: int
    state_in_hex: str
    state_out_hex: str
    active_sboxes: tuple[int, ...]
    sbox_paths: tuple[tuple[int, int, int], ...]  # (S-box, Δin, Δout)


@dataclass(frozen=True)
class LPSolveResult:
    source: str
    status: str
    is_optimal: bool
    has_solution: bool
    sense: str
    objective: float | None
    best_bound: float | None
    mip_gap: float | None
    solve_time: float
    num_vars: int
    num_int_vars: int
    num_constrs: int
    variables: tuple[tuple[str, float], ...]
    rounds: tuple[LPRound, ...] = ()
    sbox_bits: int | None = None

    @property
    def nonzero_variables(self) -> tuple[tuple[str, float], ...]:
        return tuple(
            (name, value)
            for name, value in self.variables
            if abs(value) > 1e-9
        )

    def format_text(self, limit: int | None = 60) -> str:
        lines = [
            "LP model solution",
            "=================",
            f"Model       : {self.source}",
            f"Size        : {self.num_vars} variables "
            f"({self.num_int_vars} integer/binary), "
            f"{self.num_constrs} constraints",
            f"Sense       : {self.sense}",
            f"Status      : {self.status}",
        ]
        if self.objective is not None:
            lines.append(f"Objective   : {self.objective:g}")
        if self.best_bound is not None:
            lines.append(f"Best bound  : {self.best_bound:g}")
        if self.mip_gap is not None:
            lines.append(f"Gap         : {100 * self.mip_gap:.2f}%")
        lines.append(f"Solve time  : {self.solve_time:.2f} s")

        if not self.has_solution:
            lines.append("")
            lines.append("No feasible solution is available.")
            return "\n".join(lines) + "\n"

        if self.rounds:
            width = max(1, ((self.sbox_bits or 4) + 3) // 4)
            lines.append("")
            lines.append(
                "Characteristic (milpcrypt variable names recognised; "
                "S-box 0 = least significant nibble):"
            )
            for item in self.rounds:
                lines.append(
                    f"Round {item.round}: "
                    f"{len(item.active_sboxes)} active S-box(es)"
                )
                lines.append(f"  state in   : 0x{item.state_in_hex}")
                lines.append(f"  state out  : 0x{item.state_out_hex}")
                if item.sbox_paths:
                    lines.append(
                        "  paths      : "
                        + "; ".join(
                            f"{index}: 0x{delta_in:0{width}X} -> "
                            f"0x{delta_out:0{width}X}"
                            for index, delta_in, delta_out in item.sbox_paths
                        )
                    )

        nonzero = self.nonzero_variables
        lines.append("")
        lines.append(
            f"Nonzero variables: {len(nonzero)} of {len(self.variables)}"
        )
        shown = nonzero if limit is None else nonzero[:limit]
        for name, value in shown:
            lines.append(f"  {name} = {value:g}")
        if limit is not None and len(nonzero) > limit:
            lines.append(f"  ... {len(nonzero) - limit} more")
        return "\n".join(lines) + "\n"

    def format_sol(self) -> str:
        """Gurobi-style ``.sol`` text with every variable value."""
        lines = []
        if self.objective is not None:
            lines.append(f"# Objective value = {self.objective:g}")
        lines.extend(f"{name} {value:g}" for name, value in self.variables)
        return "\n".join(lines) + "\n"

    def to_dict(self) -> dict[str, object]:
        return {
            "source": self.source,
            "status": self.status,
            "is_optimal": self.is_optimal,
            "has_solution": self.has_solution,
            "sense": self.sense,
            "objective": self.objective,
            "best_bound": self.best_bound,
            "mip_gap": self.mip_gap,
            "solve_time": self.solve_time,
            "num_vars": self.num_vars,
            "num_int_vars": self.num_int_vars,
            "num_constrs": self.num_constrs,
            "variables": {name: value for name, value in self.variables},
            "nonzero_variables": {
                name: value for name, value in self.nonzero_variables
            },
            "rounds": [
                {
                    "round": item.round,
                    "state_in_hex": item.state_in_hex,
                    "state_out_hex": item.state_out_hex,
                    "active_sboxes": list(item.active_sboxes),
                    "sbox_paths": [list(path) for path in item.sbox_paths],
                }
                for item in self.rounds
            ],
        }

    def write_json(self, path: str | Path) -> Path:
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8"
        )
        return path

    def write_sol(self, path: str | Path) -> Path:
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.format_sol(), encoding="utf-8")
        return path


def _bits_to_int(bits) -> int:
    value = 0
    for index, bit in enumerate(bits):
        if bit:
            value |= 1 << index
    return value


def _recognise_characteristic(
    values: dict[str, float],
) -> tuple[tuple[LPRound, ...], int | None]:
    """Rebuild rounds from ``x_r_i`` / ``y_r_i`` / ``a_r_j`` variables."""
    families: dict[str, dict[tuple[int, int], int]] = {
        "a": {},
        "x": {},
        "y": {},
    }
    for name, value in values.items():
        match = _NAMED.match(name)
        if match is not None:
            families[match.group(1)][
                (int(match.group(2)), int(match.group(3)))
            ] = (1 if value > 0.5 else 0)
    if not all(families.values()):
        return (), None

    rounds = 1 + max(index for index, _ in families["a"])
    num_sboxes = 1 + max(index for _, index in families["a"])
    block = 1 + max(index for _, index in families["y"])
    if block % num_sboxes:
        return (), None
    bits = block // num_sboxes
    expected = {
        "a": {(r, j) for r in range(rounds) for j in range(num_sboxes)},
        "x": {(r, i) for r in range(rounds) for i in range(block)},
        "y": {(r, i) for r in range(rounds) for i in range(block)},
    }
    if not all(expected[kind] <= set(families[kind]) for kind in expected):
        return (), None

    width = max(1, (block + 3) // 4)
    result: list[LPRound] = []
    for round_index in range(rounds):
        state_in = [families["x"][(round_index, i)] for i in range(block)]
        state_out = [families["y"][(round_index, i)] for i in range(block)]
        active = tuple(
            j
            for j in range(num_sboxes)
            if families["a"][(round_index, j)]
        )
        paths = tuple(
            (
                j,
                _bits_to_int(state_in[j * bits : (j + 1) * bits]),
                _bits_to_int(state_out[j * bits : (j + 1) * bits]),
            )
            for j in range(num_sboxes)
            if any(state_in[j * bits : (j + 1) * bits])
            or any(state_out[j * bits : (j + 1) * bits])
        )
        result.append(
            LPRound(
                round=round_index + 1,
                state_in_hex=f"{_bits_to_int(state_in):0{width}X}",
                state_out_hex=f"{_bits_to_int(state_out):0{width}X}",
                active_sboxes=active,
                sbox_paths=paths,
            )
        )
    return tuple(result), bits


def _model_suffix(name: str) -> str:
    """File suffix Gurobi needs to recognise the format (e.g. ``.lp.gz``)."""
    suffixes = [suffix.lower() for suffix in Path(name).suffixes]
    if suffixes and suffixes[-1] in _COMPRESSION_SUFFIXES:
        if len(suffixes) >= 2 and suffixes[-2] in _MODEL_SUFFIXES:
            return suffixes[-2] + suffixes[-1]
    elif suffixes and suffixes[-1] in _MODEL_SUFFIXES:
        return suffixes[-1]
    raise ValueError(
        f"unsupported model file {name!r}; expected one of "
        + ", ".join(_MODEL_SUFFIXES)
        + " (optionally compressed)"
    )


def solve_lp_file(
    path: str | Path,
    *,
    time_limit: float | None = 600.0,
    mip_gap: float = 0.0,
    threads: int | None = None,
    output: bool = False,
    source: str | None = None,
) -> LPSolveResult:
    """Read an LP/MPS model file and solve it with Gurobi."""
    path = Path(path).expanduser()
    if not path.is_file():
        raise ValueError(f"model file not found: {path}")
    _model_suffix(path.name)

    # Keep Gurobi's default environment quiet while reading; the per-model
    # OutputFlag below decides whether the solve log is shown.
    try:
        gp.setParam("OutputFlag", 0)
        model = gp.read(str(path))
    except gp.GurobiError as exc:
        raise ValueError(f"Gurobi could not read {path.name}: {exc}") from exc

    try:
        model.Params.OutputFlag = 1 if output else 0
        if time_limit is not None:
            model.Params.TimeLimit = float(time_limit)
        model.Params.MIPGap = float(mip_gap)
        if threads is not None:
            model.Params.Threads = int(threads)
        try:
            model.optimize()
        except gp.GurobiError as exc:
            raise RuntimeError(f"Gurobi optimization failed: {exc}") from exc

        status = model.Status
        has_solution = model.SolCount > 0
        is_mip = bool(model.IsMIP)
        variables: tuple[tuple[str, float], ...] = ()
        objective = None
        if has_solution:
            objective = float(model.ObjVal)
            variables = tuple(
                (variable.VarName, float(variable.X) or 0.0)
                for variable in model.getVars()
            )
        best_bound = None
        gap = None
        if is_mip and status not in (
            GRB.INFEASIBLE,
            GRB.INF_OR_UNBD,
            GRB.UNBOUNDED,
        ):
            try:
                best_bound = float(model.ObjBound)
                if has_solution:
                    gap = float(model.MIPGap)
            except (gp.GurobiError, AttributeError):
                best_bound = None
                gap = None

        rounds, bits = _recognise_characteristic(dict(variables))
        return LPSolveResult(
            source=source or path.name,
            status=_STATUS_NAMES.get(status, f"STATUS_{status}"),
            is_optimal=status == GRB.OPTIMAL,
            has_solution=has_solution,
            sense=(
                "minimize" if model.ModelSense == GRB.MINIMIZE else "maximize"
            ),
            objective=objective,
            best_bound=best_bound,
            mip_gap=gap,
            solve_time=float(model.Runtime),
            num_vars=int(model.NumVars),
            num_int_vars=int(model.NumIntVars),
            num_constrs=int(model.NumConstrs),
            variables=variables,
            rounds=rounds,
            sbox_bits=bits,
        )
    finally:
        model.dispose()


def solve_lp_bytes(
    data: bytes,
    filename: str,
    **options,
) -> LPSolveResult:
    """Solve a model given as file contents (e.g. an upload)."""
    suffix = _model_suffix(filename)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / f"model{suffix}"
        path.write_bytes(data)
        return solve_lp_file(path, source=filename, **options)
