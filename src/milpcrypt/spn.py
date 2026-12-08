"""MILP models for bit-permutation SPN ciphers.

The model represents a differential characteristic over ``rounds`` S-box
layers.  Each round has a binary state-difference vector, an S-box output
vector, and one active-S-box indicator per S-box.  The S-box layer is encoded
with exact integer cutting-off inequalities obtained from the convex hull of
the S-box's possible differential paths.  A bit permutation connects one
round's S-box outputs to the next round's state.

The objective is the total number of active S-boxes.  Solving returns both
the minimum and one characteristic attaining it (or the best characteristic
found before a time limit).
"""

from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

try:
    import gurobipy as gp
    from gurobipy import GRB
except ImportError as exc:  # pragma: no cover - exercised when gurobi is absent
    raise ImportError(
        "SPN MILP models require gurobipy; install with "
        'python -m pip install -e ".[milp]"'
    ) from exc

from .hull import ConvexHullResult, HullInequality, compute_convex_hull
from .presets import get_preset
from .sbox import SBox


# ---------------------------------------------------------------------------
# Cipher description
# ---------------------------------------------------------------------------
# Bit numbering (the PRESENT convention, used everywhere in this module):
# bit ``i`` of a state is the coefficient of ``2**i``, so bit 0 is the least
# significant bit and state vectors are indexed LSB first (``state[i]`` is
# bit ``i``).  S-box ``j`` covers bits ``j*n .. j*n + n - 1`` with bit ``j*n``
# its least significant bit; S-box 0 is therefore the rightmost hex digit of
# the printed state.
def _bits_to_int(bits: Sequence[int]) -> int:
    """Integer value of an LSB-first bit vector."""
    value = 0
    for index, bit in enumerate(bits):
        if int(bit):
            value |= 1 << index
    return value


def _bits_to_hex(bits: Sequence[int]) -> str:
    width = max(1, (len(bits) + 3) // 4)
    return f"{_bits_to_int(bits):0{width}X}"


def _invert_permutation(permutation: Sequence[int]) -> tuple[int, ...]:
    size = len(permutation)
    inverse = [0] * size
    for output, source in enumerate(permutation):
        if not 0 <= source < size:
            raise ValueError("permutation entries are out of range")
        inverse[source] = output
    if sorted(permutation) != list(range(size)):
        raise ValueError("permutation must be a bijection of 0..n-1")
    return tuple(inverse)


def parse_permutation(
    text: str, *, convention: str = "destination"
) -> tuple[int, ...]:
    """Parse a permutation from a file, JSON array, or comma/space list.

    ``destination`` means ``permutation[i]`` is the output position of input
    bit ``i`` (the PRESENT pLayer convention). ``source`` means
    ``permutation[j]`` is the input bit that moves to output bit ``j``.
    """
    path = Path(text).expanduser()
    raw = path.read_text(encoding="utf-8-sig") if path.is_file() else text
    raw = raw.strip()
    if raw.startswith("["):
        values = tuple(int(value) for value in json.loads(raw))
    else:
        values = tuple(
            int(token) for token in re.split(r"[\s,;]+", raw) if token
        )

    if not values:
        raise ValueError("empty permutation")
    if sorted(values) != list(range(len(values))):
        raise ValueError(
            "permutation must be a bijection of 0..n-1 with no duplicates"
        )

    if convention == "destination":
        return values
    if convention == "source":
        inverse = [0] * len(values)
        for output, source in enumerate(values):
            inverse[source] = output
        return tuple(inverse)
    raise ValueError("convention must be destination or source")


@dataclass(frozen=True)
class SPN:
    """An SPN with a bijective S-box and a bit permutation.

    ``permutation[i]`` is the destination bit position of input bit ``i``.
    For a source-oriented table, use :meth:`from_source_permutation`.

    Bits are numbered from the least significant end (bit 0 is the LSB of
    the state) and S-box ``j`` covers bits ``j*n .. j*n + n - 1``, so S-box 0
    is the least significant (rightmost) nibble.  This is the numbering used
    in the PRESENT specification, where ``P(i) = 16*i mod 63``.
    """

    name: str
    sbox: SBox
    permutation: tuple[int, ...]
    rounds: int
    permute_last_round: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.sbox, SBox):
            raise ValueError("sbox must be an SBox instance")
        if not self.sbox.is_permutation:
            raise ValueError("SPN models require a permutation S-box")
        object.__setattr__(self, "permutation", tuple(self.permutation))
        if self.rounds < 1:
            raise ValueError("rounds must be at least 1")
        if not self.permutation:
            raise ValueError("permutation cannot be empty")
        if sorted(self.permutation) != list(range(len(self.permutation))):
            raise ValueError(
                "permutation must be a bijection of 0..block_bits-1"
            )
        if len(self.permutation) % self.sbox.bits:
            raise ValueError(
                "block size must be divisible by the S-box bit width"
            )

    @property
    def bits(self) -> int:
        return self.sbox.bits

    @property
    def block_bits(self) -> int:
        return len(self.permutation)

    @property
    def num_sboxes(self) -> int:
        return self.block_bits // self.bits

    @classmethod
    def present(cls, rounds: int = 10) -> "SPN":
        """PRESENT with its standard pLayer (destination convention)."""
        permutation = tuple((16 * index) % 63 for index in range(63)) + (63,)
        return cls(
            name="PRESENT",
            sbox=get_preset("present"),
            permutation=permutation,
            rounds=rounds,
        )

    @classmethod
    def from_preset(cls, name: str, rounds: int) -> "SPN":
        normalised = name.strip().lower().replace("_", "-")
        if normalised == "present":
            return cls.present(rounds)
        raise ValueError(
            "only PRESENT has a built-in bit-permutation layer; "
            "provide sbox and permutation explicitly for other ciphers"
        )

    @classmethod
    def from_source_permutation(
        cls,
        name: str,
        sbox: SBox,
        source_permutation: Sequence[int],
        rounds: int,
        *,
        permute_last_round: bool = True,
    ) -> "SPN":
        """Build an SPN from ``source_permutation[output] = input``."""
        if sorted(source_permutation) != list(range(len(source_permutation))):
            raise ValueError(
                "source permutation must be a bijection of 0..n-1"
            )
        return cls(
            name=name,
            sbox=sbox,
            permutation=_invert_permutation(source_permutation),
            rounds=rounds,
            permute_last_round=permute_last_round,
        )


# ---------------------------------------------------------------------------
# S-box cutting-off inequalities
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SBoxCutSet:
    inequalities: tuple[HullInequality, ...]
    selection: str
    total_hull_facets: int
    total_cutting_facets: int
    branch_number: int
    differential_uniformity: int

    @property
    def num_selected(self) -> int:
        return len(self.inequalities)


_CUT_CACHE: dict[tuple[str, str], SBoxCutSet] = {}


def _milp_cutting_facets(
    hull: ConvexHullResult,
    cutting: Sequence[HullInequality],
) -> tuple[HullInequality, ...]:
    """Sasaki-style set cover: minimum facets covering all impossibles."""
    coverage: dict[int, list[int]] = {
        index: [] for index in range(hull.num_test_points)
    }
    for facet_index, inequality in enumerate(cutting):
        for impossible_index in inequality.eliminated:
            coverage[impossible_index].append(facet_index)

    missing = [index for index, facets in coverage.items() if not facets]
    if missing:
        raise ValueError(
            f"{len(missing)} impossible paths are not cut by any facet"
        )

    try:
        model = gp.Model("milpcrypt_sbox_cut_selection")
    except gp.GurobiError as exc:  # pragma: no cover - license issues
        raise RuntimeError(f"could not create Gurobi model: {exc}") from exc
    model.Params.OutputFlag = 0
    variables = [
        model.addVar(vtype=GRB.BINARY, name=f"z_{index}")
        for index in range(len(cutting))
    ]
    for impossible_index, facet_indices in coverage.items():
        model.addConstr(
            gp.quicksum(variables[index] for index in facet_indices) >= 1
        )
    model.setObjective(gp.quicksum(variables), GRB.MINIMIZE)
    model.Params.TimeLimit = 60.0
    model.Params.MIPGap = 0.0
    try:
        model.optimize()
    except gp.GurobiError as exc:
        raise RuntimeError(f"Gurobi cut selection failed: {exc}") from exc
    if model.SolCount == 0:
        raise RuntimeError("Gurobi could not select cutting facets")

    return tuple(
        cutting[index]
        for index, variable in enumerate(variables)
        if variable.X > 0.5
    )


def _greedy_cutting_facets(
    hull: ConvexHullResult,
) -> tuple[HullInequality, ...]:
    cutting = tuple(
        inequality
        for inequality in hull.inequalities
        if inequality.eliminated
    )
    if not cutting:
        raise ValueError("the S-box has no cutting-off facets")

    remaining = set(range(hull.num_test_points))
    selected: list[HullInequality] = []

    while remaining:
        best: HullInequality | None = None
        best_cover: set[int] = set()
        for inequality in cutting:
            cover = remaining.intersection(inequality.eliminated)
            if len(cover) > len(best_cover):
                best = inequality
                best_cover = cover
        if best is None or not best_cover:
            raise ValueError(
                "greedy selection failed to cover every impossible path"
            )
        selected.append(best)
        remaining -= best_cover

    return tuple(selected)


def build_sbox_cut_set(
    sbox: SBox, *, selection: str = "greedy"
) -> SBoxCutSet:
    """Compute exact S-box cuts, optionally reduced by greedy set cover."""
    key = (sbox.to_hex, selection)
    cached = _CUT_CACHE.get(key)
    if cached is not None:
        return cached

    points = [
        tuple(
            int(bit)
            for bit in differential.delta_in_bin
            + differential.delta_out_bin
        )
        for differential in sbox.possible_differentials()
    ]
    impossible = [
        tuple(
            int(bit)
            for bit in differential.delta_in_bin
            + differential.delta_out_bin
        )
        for differential in sbox.impossible_differentials()
    ]
    hull = compute_convex_hull(
        points,
        test_points=impossible,
        bits=sbox.bits,
        source=sbox.name,
        set_kind="possibles",
    )
    cutting = tuple(
        inequality
        for inequality in hull.inequalities
        if inequality.eliminated
    )

    if selection == "all":
        selected = cutting
    elif selection == "greedy":
        selected = _greedy_cutting_facets(hull)
    elif selection == "milp":
        selected = _milp_cutting_facets(hull, cutting)
    else:
        raise ValueError(
            "sbox_inequalities must be 'all', 'greedy', or 'milp'"
        )

    result = SBoxCutSet(
        inequalities=selected,
        selection=selection,
        total_hull_facets=hull.num_inequalities,
        total_cutting_facets=len(cutting),
        branch_number=sbox.branch_number(),
        differential_uniformity=sbox.differential_uniformity(),
    )
    _CUT_CACHE[key] = result
    return result


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RoundCharacteristic:
    round: int
    state_in: tuple[int, ...]
    state_out: tuple[int, ...]
    next_state: tuple[int, ...]
    active_sboxes: tuple[int, ...]
    sbox_paths: tuple[tuple[int, int], ...]
    active_count: int

    @property
    def state_in_hex(self) -> str:
        return _bits_to_hex(self.state_in)

    @property
    def state_out_hex(self) -> str:
        return _bits_to_hex(self.state_out)

    @property
    def next_state_hex(self) -> str:
        return _bits_to_hex(self.next_state)


@dataclass(frozen=True)
class SPNSolution:
    spn_name: str
    rounds: int
    bits: int
    block_bits: int
    num_sboxes: int
    permutation: tuple[int, ...]
    num_active_sboxes: int
    active_per_round: tuple[int, ...]
    plaintext_difference: tuple[int, ...]
    ciphertext_difference: tuple[int, ...]
    round_data: tuple[RoundCharacteristic, ...]
    status: str
    is_optimal: bool
    mip_gap: float | None
    best_bound: float | None
    solve_time: float

    @property
    def plaintext_hex(self) -> str:
        return _bits_to_hex(self.plaintext_difference)

    @property
    def ciphertext_hex(self) -> str:
        return _bits_to_hex(self.ciphertext_difference)

    def to_dict(self) -> dict[str, object]:
        return {
            "spn": self.spn_name,
            "rounds": self.rounds,
            "bits": self.bits,
            "block_bits": self.block_bits,
            "num_sboxes": self.num_sboxes,
            "permutation": list(self.permutation),
            "num_active_sboxes": self.num_active_sboxes,
            "active_per_round": list(self.active_per_round),
            "plaintext_difference": list(self.plaintext_difference),
            "ciphertext_difference": list(self.ciphertext_difference),
            "plaintext_hex": self.plaintext_hex,
            "ciphertext_hex": self.ciphertext_hex,
            "status": self.status,
            "is_optimal": self.is_optimal,
            "mip_gap": self.mip_gap,
            "best_bound": self.best_bound,
            "solve_time": self.solve_time,
            "round_data": [
                {
                    "round": item.round,
                    "state_in": list(item.state_in),
                    "state_in_hex": item.state_in_hex,
                    "state_out": list(item.state_out),
                    "state_out_hex": item.state_out_hex,
                    "next_state": list(item.next_state),
                    "next_state_hex": item.next_state_hex,
                    "active_sboxes": list(item.active_sboxes),
                    "active_count": item.active_count,
                    "sbox_paths": [list(path) for path in item.sbox_paths],
                }
                for item in self.round_data
            ],
        }

    def write_json(self, path: str | Path) -> Path:
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2) + "\n",
            encoding="utf-8",
        )
        return path

    def format_text(self) -> str:
        width = max(1, (self.bits + 3) // 4)
        lines = [
            f"SPN: {self.spn_name}",
            f"Rounds: {self.rounds}, block: {self.block_bits} bits, "
            f"{self.num_sboxes} S-boxes/round",
            f"Minimum/best active S-boxes: {self.num_active_sboxes}",
            f"Status: {self.status}"
            + (
                f" (gap {100 * self.mip_gap:.2f}%)"
                if self.mip_gap is not None
                else ""
            )
            + (
                f", best bound {self.best_bound:g}"
                if self.best_bound is not None
                else ""
            ),
            f"Active S-boxes per round: "
            f"{', '.join(str(value) for value in self.active_per_round)}",
            f"Plaintext difference : 0x{self.plaintext_hex}",
            f"Ciphertext difference: 0x{self.ciphertext_hex}",
            "",
        ]

        for item in self.round_data:
            lines.append(
                f"Round {item.round}: {item.active_count} active S-box(es)"
            )
            lines.append(f"  state in   : 0x{item.state_in_hex}")
            lines.append(f"  state out  : 0x{item.state_out_hex}")
            lines.append(f"  next state : 0x{item.next_state_hex}")
            if item.active_sboxes:
                lines.append(
                    "  active     : "
                    + ", ".join(str(index) for index in item.active_sboxes)
                )
                paths = []
                for index in item.active_sboxes:
                    delta_in, delta_out = item.sbox_paths[index]
                    paths.append(
                        f"{index}: 0x{delta_in:0{width}X} -> "
                        f"0x{delta_out:0{width}X}"
                    )
                lines.append("  paths      : " + "; ".join(paths))
            else:
                lines.append("  active     : none")
            lines.append("")

        return "\n".join(lines).rstrip() + "\n"


@dataclass(frozen=True)
class ModelSummary:
    spn_name: str
    rounds: int
    bits: int
    block_bits: int
    num_sboxes: int
    sbox_selection: str
    sbox_hull_facets: int
    sbox_cutting_facets: int
    sbox_selected_facets: int
    window_size: int | None
    window_lower_bound: int | None
    window_constraints: int
    num_vars: int
    num_constrs: int
    build_time: float

    def format_text(self) -> str:
        lines = [
            "SPN model summary",
            "=================",
            f"Cipher             : {self.spn_name}",
            f"Rounds             : {self.rounds}",
            f"Block              : {self.block_bits} bits "
            f"({self.num_sboxes} S-boxes/round)",
            f"S-box inequalities : {self.sbox_selection} "
            f"({self.sbox_selected_facets} selected of "
            f"{self.sbox_cutting_facets} cutting, "
            f"{self.sbox_hull_facets} hull facets)",
        ]
        if self.window_size is not None:
            lines.append(
                f"Window bound       : {self.window_size}-round >= "
                f"{self.window_lower_bound} "
                f"({self.window_constraints} constraints)"
            )
        lines.extend(
            [
                f"Variables          : {self.num_vars}",
                f"Constraints        : {self.num_constrs}",
                f"Build time         : {self.build_time:.3f} s",
            ]
        )
        return "\n".join(lines)


class SPNModel:
    """Construct and solve the MILP model for a bit-permutation SPN."""

    def __init__(
        self,
        spn: SPN,
        *,
        sbox_inequalities: str = "milp",
        round_lower_bounds: bool = True,
        final_nonzero: bool = True,
        window_size: int | None = None,
        window_time_limit: float | None = 600.0,
        name: str | None = None,
    ):
        start = time.perf_counter()
        self.spn = spn
        self.sbox_cuts = build_sbox_cut_set(
            spn.sbox, selection=sbox_inequalities
        )
        self.sbox_inequalities = sbox_inequalities
        self.round_lower_bounds = round_lower_bounds
        self.final_nonzero = final_nonzero

        if window_size is not None and not 1 <= window_size < spn.rounds:
            raise ValueError(
                "window_size must satisfy 1 <= window_size < rounds"
            )
        self.window_size = window_size
        self.window_lower_bound: int | None = None
        self.window_constraints = 0
        if window_size is not None:
            self.window_lower_bound = self._compute_window_lower_bound(
                window_size, window_time_limit
            )

        try:
            self.model = gp.Model(
                name or f"milpcrypt_{spn.name}_r{spn.rounds}"
            )
        except gp.GurobiError as exc:  # pragma: no cover - license issues
            raise RuntimeError(f"could not create Gurobi model: {exc}") from exc
        self.model.Params.OutputFlag = 0

        self.state: list[list[gp.Var]] = []
        self.sbox_out: list[list[gp.Var]] = []
        self.active: list[list[gp.Var]] = []
        self._build()
        self.build_time = time.perf_counter() - start

    def _compute_window_lower_bound(
        self, window_size: int, time_limit: float | None
    ) -> int:
        window_spn = SPN(
            name=f"{self.spn.name}-window{window_size}",
            sbox=self.spn.sbox,
            permutation=self.spn.permutation,
            rounds=window_size,
            permute_last_round=self.spn.permute_last_round,
        )
        window_model = SPNModel(
            window_spn,
            sbox_inequalities=self.sbox_inequalities,
            round_lower_bounds=self.round_lower_bounds,
            final_nonzero=True,
            window_size=None,
            name=f"milpcrypt_window_{window_size}",
        )
        solution = window_model.solve(
            time_limit=time_limit, mip_gap=0.0, output=False
        )
        if solution.is_optimal:
            return solution.num_active_sboxes
        if solution.best_bound is None:
            return 0
        return max(0, math.ceil(solution.best_bound - 1e-6))

    def _build(self) -> None:
        spn = self.spn
        bits = spn.bits
        block = spn.block_bits
        ns = spn.num_sboxes
        rounds = spn.rounds
        permutation = spn.permutation

        self.state = [
            [
                self.model.addVar(
                    vtype=GRB.BINARY, name=f"x_{round_index}_{bit_index}"
                )
                for bit_index in range(block)
            ]
            for round_index in range(rounds + 1)
        ]
        self.sbox_out = [
            [
                self.model.addVar(
                    vtype=GRB.BINARY, name=f"y_{round_index}_{bit_index}"
                )
                for bit_index in range(block)
            ]
            for round_index in range(rounds)
        ]
        self.active = [
            [
                self.model.addVar(
                    vtype=GRB.BINARY, name=f"a_{round_index}_{sbox_index}"
                )
                for sbox_index in range(ns)
            ]
            for round_index in range(rounds)
        ]

        for round_index in range(rounds):
            for bit_index in range(block):
                if (
                    round_index == rounds - 1
                    and not spn.permute_last_round
                ):
                    self.model.addConstr(
                        self.state[round_index + 1][bit_index]
                        == self.sbox_out[round_index][bit_index]
                    )
                else:
                    self.model.addConstr(
                        self.state[round_index + 1][permutation[bit_index]]
                        == self.sbox_out[round_index][bit_index]
                    )

            for sbox_index in range(ns):
                offset = sbox_index * bits
                inputs = self.state[round_index][offset : offset + bits]
                outputs = self.sbox_out[round_index][offset : offset + bits]
                active = self.active[round_index][sbox_index]

                for variable in inputs:
                    self.model.addConstr(variable <= active)
                for variable in outputs:
                    self.model.addConstr(variable <= active)
                self.model.addConstr(
                    active <= gp.quicksum(inputs)
                )
                self.model.addConstr(
                    active <= gp.quicksum(outputs)
                )

                # The hull inequalities already imply these for integral
                # points; the redundant constraints strengthen the LP.
                self.model.addConstr(
                    bits * gp.quicksum(inputs) - gp.quicksum(outputs) >= 0
                )
                self.model.addConstr(
                    bits * gp.quicksum(outputs) - gp.quicksum(inputs) >= 0
                )
                self.model.addConstr(
                    gp.quicksum(inputs) + gp.quicksum(outputs)
                    >= self.sbox_cuts.branch_number * active
                )

                # State vectors are LSB first, while the hull inequalities
                # order each S-box's bits MSB first.
                sbox_bits = list(reversed(inputs)) + list(reversed(outputs))
                for inequality in self.sbox_cuts.inequalities:
                    self.model.addConstr(
                        gp.quicksum(
                            coefficient * sbox_bits[index]
                            for index, coefficient in enumerate(
                                inequality.coefficients
                            )
                        )
                        + inequality.constant
                        >= 0
                    )

            if self.round_lower_bounds:
                self.model.addConstr(gp.quicksum(self.active[round_index]) >= 1)

        if self.window_size is not None and self.window_lower_bound:
            for start in range(rounds - self.window_size + 1):
                self.model.addConstr(
                    gp.quicksum(
                        self.active[round_index][sbox_index]
                        for round_index in range(
                            start, start + self.window_size
                        )
                        for sbox_index in range(ns)
                    )
                    >= self.window_lower_bound
                )
                self.window_constraints += 1

        self.model.addConstr(gp.quicksum(self.state[0]) >= 1)
        if self.final_nonzero:
            self.model.addConstr(gp.quicksum(self.state[rounds]) >= 1)

        self.model.setObjective(
            gp.quicksum(
                self.active[round_index][sbox_index]
                for round_index in range(rounds)
                for sbox_index in range(ns)
            ),
            GRB.MINIMIZE,
        )
        self.model.update()

    def summary(self) -> ModelSummary:
        return ModelSummary(
            spn_name=self.spn.name,
            rounds=self.spn.rounds,
            bits=self.spn.bits,
            block_bits=self.spn.block_bits,
            num_sboxes=self.spn.num_sboxes,
            sbox_selection=self.sbox_inequalities,
            sbox_hull_facets=self.sbox_cuts.total_hull_facets,
            sbox_cutting_facets=self.sbox_cuts.total_cutting_facets,
            sbox_selected_facets=self.sbox_cuts.num_selected,
            window_size=self.window_size,
            window_lower_bound=self.window_lower_bound,
            window_constraints=self.window_constraints,
            num_vars=self.model.NumVars,
            num_constrs=self.model.NumConstrs,
            build_time=self.build_time,
        )

    def to_lp(self, path: str | Path) -> Path:
        """Write the Gurobi model as an LP file."""
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.model.write(str(path))
        return path

    def solve(
        self,
        *,
        time_limit: float | None = 600.0,
        mip_gap: float = 0.0,
        output: bool = False,
        threads: int | None = None,
        mip_focus: int | None = None,
    ) -> SPNSolution:
        if time_limit is not None:
            self.model.Params.TimeLimit = float(time_limit)
        self.model.Params.MIPGap = float(mip_gap)
        self.model.Params.OutputFlag = 1 if output else 0
        if threads is not None:
            self.model.Params.Threads = int(threads)
        if mip_focus is not None:
            self.model.Params.MIPFocus = int(mip_focus)

        try:
            self.model.optimize()
        except gp.GurobiError as exc:
            raise RuntimeError(f"Gurobi optimization failed: {exc}") from exc

        status = self.model.Status
        status_name = _STATUS_NAMES.get(status, f"STATUS_{status}")
        if self.model.SolCount == 0:
            raise RuntimeError(
                f"Gurobi found no feasible characteristic "
                f"(status: {status_name})"
            )

        bits = self.spn.bits
        ns = self.spn.num_sboxes
        rounds = self.spn.rounds
        block = self.spn.block_bits
        state_bits = [
            [1 if variable.X > 0.5 else 0 for variable in row]
            for row in self.state
        ]
        sbox_bits = [
            [1 if variable.X > 0.5 else 0 for variable in row]
            for row in self.sbox_out
        ]
        active_flags = [
            [1 if variable.X > 0.5 else 0 for variable in row]
            for row in self.active
        ]

        round_data: list[RoundCharacteristic] = []
        for round_index in range(rounds):
            active_sboxes = tuple(
                sbox_index
                for sbox_index, flag in enumerate(active_flags[round_index])
                if flag
            )
            paths = []
            for sbox_index in range(ns):
                offset = sbox_index * bits
                delta_in = _bits_to_int(
                    state_bits[round_index][offset : offset + bits]
                )
                delta_out = _bits_to_int(
                    sbox_bits[round_index][offset : offset + bits]
                )
                paths.append((delta_in, delta_out))

            round_data.append(
                RoundCharacteristic(
                    round=round_index + 1,
                    state_in=tuple(state_bits[round_index]),
                    state_out=tuple(sbox_bits[round_index]),
                    next_state=tuple(state_bits[round_index + 1]),
                    active_sboxes=active_sboxes,
                    sbox_paths=tuple(paths),
                    active_count=len(active_sboxes),
                )
            )

        active_per_round = tuple(
            item.active_count for item in round_data
        )
        active_total = sum(active_per_round)
        objective = int(round(self.model.ObjVal))
        if active_total != objective:
            raise RuntimeError(
                "internal inconsistency: objective and characteristic "
                f"active counts differ ({objective} vs {active_total})"
            )

        return SPNSolution(
            spn_name=self.spn.name,
            rounds=rounds,
            bits=bits,
            block_bits=block,
            num_sboxes=ns,
            permutation=tuple(self.spn.permutation),
            num_active_sboxes=active_total,
            active_per_round=active_per_round,
            plaintext_difference=tuple(state_bits[0]),
            ciphertext_difference=tuple(state_bits[rounds]),
            round_data=tuple(round_data),
            status=status_name,
            is_optimal=status == GRB.OPTIMAL,
            mip_gap=(
                float(self.model.MIPGap)
                if status != GRB.OPTIMAL
                else 0.0
            ),
            best_bound=(
                float(self.model.ObjBound)
                if status != GRB.OPTIMAL
                else float(objective)
            ),
            solve_time=float(self.model.Runtime),
        )


_STATUS_NAMES = {
    GRB.OPTIMAL: "OPTIMAL",
    GRB.INFEASIBLE: "INFEASIBLE",
    GRB.INF_OR_UNBD: "INF_OR_UNBD",
    GRB.UNBOUNDED: "UNBOUNDED",
    GRB.TIME_LIMIT: "TIME_LIMIT",
    GRB.INTERRUPTED: "INTERRUPTED",
    GRB.SUBOPTIMAL: "SUBOPTIMAL",
    GRB.NODE_LIMIT: "NODE_LIMIT",
    GRB.SOLUTION_LIMIT: "SOLUTION_LIMIT",
}
