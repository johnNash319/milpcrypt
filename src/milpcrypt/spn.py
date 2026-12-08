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
from functools import reduce
from itertools import combinations
from pathlib import Path
from typing import Sequence

import numpy as np

try:
    import gurobipy as gp
    from gurobipy import GRB
except ImportError as exc:  # pragma: no cover - exercised when gurobi is absent
    raise ImportError(
        "SPN MILP models require gurobipy; install with "
        'python -m pip install -e ".[milp]"'
    ) from exc

from .hull import ConvexHullResult, HullInequality, compute_convex_hull
from .inequalities import format_sbox_inequality, parse_sbox_inequalities
from .presets import get_preset
from .sbox import ImpossibleClass, SBox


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
SBOX_SELECTIONS = ("milp", "greedy", "extended", "all")
SBOX_TARGETS = ("all", "other")
SBOX_EXTENSION_K = (2, 3)


@dataclass(frozen=True)
class SBoxCutSet:
    """S-box cutting-off inequalities and what they were chosen against.

    ``targets`` names the impossible paths the set had to cut:

    * ``"all"``: every impossible path (Sun et al. / Sasaki et al.);
    * ``"other"``: the thesis method.  Paths already removed by the zero-I/O
      constraints (zero input with nonzero output and vice versa) and by the
      differential-branch-number constraint (weight below the branch number)
      are dropped first, and only the remaining "other" paths are targeted;
    * ``"custom"``: inequalities supplied by the user.

    ``selection`` is how the cutting facets were reduced: ``"milp"`` (Sasaki
    et al.'s set cover), ``"greedy"`` (Sun et al.), ``"all"`` (no reduction)
    or ``"extended"`` (Boura and Coggia: the hull facets are first extended
    with sums of up to ``extension_k`` facets that are tight at a common
    possible path, then reduced by the set cover).

    The SPN model always contains the zero-I/O and branch-number constraints,
    so each choice gives an exact model as long as ``uncovered`` is empty.
    ``uncovered`` lists the impossible ``(Δin, Δout)`` paths excluded neither
    by the inequalities nor by those structural constraints.
    """

    inequalities: tuple[HullInequality, ...]
    selection: str
    total_hull_facets: int
    total_cutting_facets: int
    branch_number: int
    differential_uniformity: int
    targets: str = "all"
    bits: int = 0
    num_impossibles: int = 0
    num_zero_io_impossibles: int = 0
    num_low_weight_impossibles: int = 0
    num_target_impossibles: int = 0
    uncovered: tuple[tuple[int, int], ...] = ()
    source: str = "convex hull of the possible paths"
    sbox_name: str = ""
    sbox_hex: str = ""
    extension_k: int = 0
    num_extension_sets: int = 0
    num_candidates: int = 0

    @property
    def num_selected(self) -> int:
        return len(self.inequalities)

    @property
    def num_other_impossibles(self) -> int:
        return (
            self.num_impossibles
            - self.num_zero_io_impossibles
            - self.num_low_weight_impossibles
        )

    @property
    def is_exact(self) -> bool:
        """True when every impossible path is excluded from the model."""
        return not self.uncovered

    def expressions(self) -> tuple[str, ...]:
        return tuple(
            format_sbox_inequality(
                inequality.coefficients, inequality.constant, self.bits
            )
            for inequality in self.inequalities
        )

    def describe(self) -> str:
        """One-line description used in the model summary."""
        if self.targets == "custom":
            text = f"custom ({self.num_selected} inequalities"
            if self.uncovered:
                text += f", {len(self.uncovered)} impossible paths NOT cut"
            return text + ")"
        if self.selection == "extended":
            text = (
                f"extended k={self.extension_k} ({self.num_selected} "
                f"selected of {self.num_candidates} candidates; "
                f"{self.total_cutting_facets} cutting hull facets + "
                f"{self.num_extension_sets} new sets from sums)"
            )
        else:
            text = (
                f"{self.selection} ({self.num_selected} selected of "
                f"{self.total_cutting_facets} cutting, "
                f"{self.total_hull_facets} hull facets)"
            )
        if self.targets == "other":
            text += (
                f"; thesis targets: {self.num_target_impossibles} of "
                f"{self.num_impossibles} impossible paths"
            )
        return text

    def format_stats(self) -> str:
        width = max(1, (self.bits + 3) // 4)
        lines = [
            "S-box inequality set",
            "====================",
            f"S-box                     : {self.sbox_name} "
            f"({self.sbox_hex}), {self.bits}-bit",
            f"Source                    : {self.source}",
            f"Branch number             : {self.branch_number}",
            f"Impossible paths          : {self.num_impossibles}",
            f"  zero-I/O (Sun et al.)   : {self.num_zero_io_impossibles}",
            f"  weight < branch number  : {self.num_low_weight_impossibles}",
            f"  other                   : {self.num_other_impossibles}",
        ]
        if self.targets == "custom":
            lines.append(
                f"Inequalities supplied     : {self.num_selected} "
                f"({self.total_cutting_facets} cut at least one impossible "
                "path)"
            )
        else:
            target_text = (
                "all impossible paths"
                if self.targets == "all"
                else "other only (zero-I/O and low-weight paths dropped)"
            )
            lines.extend(
                [
                    f"Targets                   : {target_text} "
                    f"-> {self.num_target_impossibles} paths",
                    f"Hull facets               : {self.total_hull_facets}",
                    f"Facets cutting a target   : {self.total_cutting_facets}",
                ]
            )
            if self.selection == "extended":
                lines.extend(
                    [
                        "Extension (Boura-Coggia)  : sums of up to "
                        f"{self.extension_k} facets tight at a common "
                        "possible path",
                        "  new elimination sets    : "
                        f"{self.num_extension_sets}",
                        "  candidates after pruning: "
                        f"{self.num_candidates} (maximal elimination sets)",
                        "Reduction                 : extended "
                        "(extension + MILP set cover)",
                    ]
                )
            else:
                lines.append(
                    f"Reduction                 : {self.selection}"
                )
            lines.append(
                f"Selected inequalities     : {self.num_selected}"
            )
        if self.uncovered:
            shown = ", ".join(
                f"{delta_in:0{width}X}->{delta_out:0{width}X}"
                for delta_in, delta_out in self.uncovered[:12]
            )
            more = (
                f", ... ({len(self.uncovered) - 12} more)"
                if len(self.uncovered) > 12
                else ""
            )
            lines.append(
                f"Impossible paths NOT cut  : {len(self.uncovered)} "
                f"({shown}{more})"
            )
        else:
            lines.append(
                "Impossible paths NOT cut  : 0 (exact with the zero-I/O and "
                "branch-number constraints)"
            )
        return "\n".join(lines)

    def format_text(self) -> str:
        """Text file with the inequalities; readable by the parser."""
        lines = [
            "# milpcrypt S-box inequalities",
            *(f"# {line}" for line in self.format_stats().splitlines()[2:]),
            "#",
            f"# Variables: x0..x{self.bits - 1} input difference bits, "
            f"y0..y{self.bits - 1} output difference bits (x0, y0 = MSB).",
            "# The SPN model adds the zero-I/O and branch-number constraints "
            "itself.",
            *self.expressions(),
        ]
        return "\n".join(lines) + "\n"

    def write(self, path: str | Path) -> Path:
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.format_text(), encoding="utf-8")
        return path

    def to_dict(self) -> dict[str, object]:
        return {
            "sbox": self.sbox_name,
            "sbox_hex": self.sbox_hex,
            "bits": self.bits,
            "source": self.source,
            "selection": self.selection,
            "targets": self.targets,
            "branch_number": self.branch_number,
            "num_impossibles": self.num_impossibles,
            "num_zero_io_impossibles": self.num_zero_io_impossibles,
            "num_low_weight_impossibles": self.num_low_weight_impossibles,
            "num_other_impossibles": self.num_other_impossibles,
            "num_target_impossibles": self.num_target_impossibles,
            "total_hull_facets": self.total_hull_facets,
            "total_cutting_facets": self.total_cutting_facets,
            "extension_k": self.extension_k,
            "num_extension_sets": self.num_extension_sets,
            "num_candidates": self.num_candidates,
            "num_selected": self.num_selected,
            "uncovered": [list(path) for path in self.uncovered],
            "inequalities": [
                {
                    "coefficients": list(inequality.coefficients),
                    "constant": inequality.constant,
                    "expression": expression,
                    "num_cuts": inequality.num_eliminated,
                }
                for inequality, expression in zip(
                    self.inequalities, self.expressions()
                )
            ],
        }


_CUT_CACHE: dict[tuple[str, str, str, int], SBoxCutSet] = {}
_HULL_CACHE: dict[str, ConvexHullResult] = {}


def _path_vector(differential) -> tuple[int, ...]:
    return tuple(
        int(bit)
        for bit in differential.delta_in_bin + differential.delta_out_bin
    )


def _sbox_hull(sbox: SBox) -> ConvexHullResult:
    """Hull of the possible paths, tested against every impossible path.

    ``eliminated`` indices of the facets refer to
    ``sbox.impossible_differentials()``.
    """
    cached = _HULL_CACHE.get(sbox.to_hex)
    if cached is None:
        cached = compute_convex_hull(
            [_path_vector(item) for item in sbox.possible_differentials()],
            test_points=[
                _path_vector(item) for item in sbox.impossible_differentials()
            ],
            bits=sbox.bits,
            source=sbox.name,
            set_kind="possibles",
        )
        _HULL_CACHE[sbox.to_hex] = cached
    return cached


def _impossible_classes(sbox: SBox) -> tuple[set[int], set[int], set[int]]:
    """Indices of the zero-I/O, low-weight and other impossible paths."""
    lookup = {
        (item.delta_in, item.delta_out): index
        for index, item in enumerate(sbox.impossible_differentials())
    }
    classes = sbox.classify_impossible()

    def indices(*categories: ImpossibleClass) -> set[int]:
        return {
            lookup[(item.delta_in, item.delta_out)]
            for category in categories
            for item in classes[category]
        }

    return (
        indices(
            ImpossibleClass.ZERO_TO_NONZERO, ImpossibleClass.NONZERO_TO_ZERO
        ),
        indices(ImpossibleClass.LOW_WEIGHT),
        indices(ImpossibleClass.OTHER),
    )


def _milp_cutting_facets(
    cutting: Sequence[HullInequality],
    targets: set[int],
) -> tuple[HullInequality, ...]:
    """Sasaki-style set cover: minimum facets covering all targets."""
    coverage: dict[int, list[int]] = {index: [] for index in sorted(targets)}
    for facet_index, inequality in enumerate(cutting):
        for impossible_index in inequality.eliminated:
            if impossible_index in coverage:
                coverage[impossible_index].append(facet_index)

    missing = [index for index, facets in coverage.items() if not facets]
    if missing:
        raise ValueError(
            f"{len(missing)} impossible paths are not cut by any facet"
        )
    if not coverage:
        return ()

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
    cutting: Sequence[HullInequality],
    targets: set[int],
) -> tuple[HullInequality, ...]:
    remaining = set(targets)
    if remaining and not cutting:
        raise ValueError("the S-box has no cutting-off facets")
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


def _mask(flags) -> int:
    """Pack a boolean row over the impossible paths into one integer."""
    return int.from_bytes(np.packbits(flags).tobytes(), "big")


def _extended_candidates(
    sbox: SBox,
    hull: ConvexHullResult,
    target_indices: set[int],
    max_k: int,
) -> tuple[tuple[HullInequality, ...], int]:
    """Boura and Coggia's extension of the hull facets.

    For every possible path, the facets that are tight at it (the path lies
    on their hyperplanes) are summed in groups of 2 .. ``max_k``.  A sum of
    valid inequalities is valid, and sums of facets meeting at a possible
    path can cut impossible paths that no single facet cuts together.

    Returns the candidates worth keeping for a set cover over
    ``target_indices`` (one inequality per maximal elimination set, hull
    facets preferred) and the number of elimination sets that are new
    compared with the hull facets.
    """
    facets = hull.inequalities
    possible = np.array(
        [_path_vector(item) for item in sbox.possible_differentials()],
        dtype=np.int64,
    )
    impossible = np.array(hull.test_points, dtype=np.int64)
    coefficients = np.array(
        [facet.coefficients for facet in facets], dtype=np.int64
    )
    constants = np.array([facet.constant for facet in facets], dtype=np.int64)
    on_possible = possible @ coefficients.T + constants  # (path, facet)
    on_impossible = (impossible @ coefficients.T + constants).T  # (facet, path)

    target_flags = np.zeros(len(impossible), dtype=bool)
    target_flags[sorted(target_indices)] = True
    target_mask = _mask(target_flags)

    # elimination set (restricted to the targets) -> facet indices to sum
    recipes: dict[int, tuple[int, ...]] = {}
    for index in range(len(facets)):
        mask = _mask(on_impossible[index] < 0) & target_mask
        if mask:
            recipes.setdefault(mask, (index,))
    hull_sets = len(recipes)

    tight = [
        np.flatnonzero(on_possible[row] == 0).tolist()
        for row in range(len(possible))
    ]
    chunk_size = 100_000
    for size in range(2, max_k + 1):
        groups: set[tuple[int, ...]] = set()
        for facet_indices in tight:
            groups.update(combinations(facet_indices, size))
        ordered = sorted(groups)
        for start in range(0, len(ordered), chunk_size):
            chunk = ordered[start : start + chunk_size]
            index_array = np.array(chunk, dtype=np.int64)
            values = on_impossible[index_array[:, 0]].copy()
            for column in range(1, size):
                values += on_impossible[index_array[:, column]]
            packed = np.packbits(values < 0, axis=1)
            for group, row in zip(chunk, packed):
                mask = int.from_bytes(row.tobytes(), "big") & target_mask
                if mask and mask not in recipes:
                    recipes[mask] = group
    new_sets = len(recipes) - hull_sets

    # Only maximal elimination sets matter for a minimum cover.
    kept: list[int] = []
    for mask in sorted(recipes, key=lambda item: -item.bit_count()):
        if not any(mask & other == mask for other in kept):
            kept.append(mask)

    candidates: list[HullInequality] = []
    for mask in kept:
        group = recipes[mask]
        if len(group) == 1:
            candidates.append(facets[group[0]])
            continue
        summed = coefficients[list(group)].sum(axis=0).tolist()
        constant = int(constants[list(group)].sum())
        divisor = reduce(math.gcd, [abs(v) for v in summed] + [abs(constant)])
        if divisor > 1:
            summed = [value // divisor for value in summed]
            constant //= divisor
        values = on_impossible[list(group)].sum(axis=0)
        candidates.append(
            HullInequality(
                tuple(int(value) for value in summed),
                constant,
                tuple(int(index) for index in np.flatnonzero(values < 0)),
            )
        )
    for candidate in candidates:
        if any(candidate.evaluate(vector) < 0 for vector in possible):
            raise RuntimeError(  # pragma: no cover - sums of valid cuts
                "internal error: an extended inequality cuts a possible path"
            )
    return tuple(candidates), new_sets


def build_sbox_cut_set(
    sbox: SBox,
    *,
    selection: str = "greedy",
    targets: str = "all",
    extension_k: int = 2,
) -> SBoxCutSet:
    """Exact S-box cuts from the convex hull of the possible paths.

    ``selection`` reduces the cutting facets:

    * ``"milp"``: Sasaki et al.'s minimum set cover of the hull facets;
    * ``"greedy"``: Sun et al.'s greedy selection;
    * ``"extended"``: Boura and Coggia's extended reduction.  The hull facets
      are extended with sums of up to ``extension_k`` (2 or 3) facets that are
      tight at a common possible path, and the extended set is reduced by the
      same minimum set cover;
    * ``"all"``: no reduction.

    ``targets`` chooses the impossible paths that must be cut: ``"all"`` of
    them, or ``"other"`` for the thesis method, which leaves the zero-I/O and
    low-weight paths to the zero-I/O and branch-number constraints of the
    model.
    """
    if selection not in SBOX_SELECTIONS:
        raise ValueError(
            "sbox_inequalities must be 'milp', 'greedy', 'extended', or 'all'"
        )
    if targets not in SBOX_TARGETS:
        raise ValueError("sbox_targets must be 'all' or 'other'")
    if selection != "extended":
        extension_k = 0
    elif extension_k not in SBOX_EXTENSION_K:
        raise ValueError("extension_k must be 2 or 3")
    key = (sbox.to_hex, selection, targets, extension_k)
    cached = _CUT_CACHE.get(key)
    if cached is not None:
        return cached

    hull = _sbox_hull(sbox)
    zero_io, low_weight, other = _impossible_classes(sbox)
    total = hull.num_test_points
    target_indices = set(range(total)) if targets == "all" else other
    cutting = tuple(
        inequality
        for inequality in hull.inequalities
        if target_indices.intersection(inequality.eliminated)
    )

    extension_sets = 0
    num_candidates = len(cutting)
    if selection == "all":
        selected = cutting
    elif selection == "greedy":
        selected = _greedy_cutting_facets(cutting, target_indices)
    elif selection == "extended":
        candidates, extension_sets = _extended_candidates(
            sbox, hull, target_indices, extension_k
        )
        num_candidates = len(candidates)
        selected = _milp_cutting_facets(candidates, target_indices)
    else:
        selected = _milp_cutting_facets(cutting, target_indices)

    result = SBoxCutSet(
        inequalities=selected,
        selection=selection,
        total_hull_facets=hull.num_inequalities,
        total_cutting_facets=len(cutting),
        branch_number=sbox.branch_number(),
        differential_uniformity=sbox.differential_uniformity(),
        targets=targets,
        bits=sbox.bits,
        num_impossibles=total,
        num_zero_io_impossibles=len(zero_io),
        num_low_weight_impossibles=len(low_weight),
        num_target_impossibles=len(target_indices),
        uncovered=_uncovered_paths(sbox, selected),
        sbox_name=sbox.name,
        sbox_hex=sbox.to_hex,
        extension_k=extension_k,
        num_extension_sets=extension_sets,
        num_candidates=num_candidates,
    )
    _CUT_CACHE[key] = result
    return result


def _uncovered_paths(
    sbox: SBox, inequalities: Sequence[HullInequality]
) -> tuple[tuple[int, int], ...]:
    """Impossible paths cut neither structurally nor by ``inequalities``."""
    zero_io, low_weight, _ = _impossible_classes(sbox)
    covered = set(zero_io) | set(low_weight)
    for inequality in inequalities:
        covered.update(inequality.eliminated)
    return tuple(
        (item.delta_in, item.delta_out)
        for index, item in enumerate(sbox.impossible_differentials())
        if index not in covered
    )


def custom_sbox_cut_set(
    sbox: SBox,
    inequalities: str | Path | Sequence[tuple[Sequence[int], int]],
    *,
    source: str = "custom inequalities",
) -> SBoxCutSet:
    """Build a cut set from user-supplied S-box inequalities.

    ``inequalities`` is a file path / text understood by
    :func:`milpcrypt.inequalities.parse_sbox_inequalities`, or a sequence of
    ``(coefficients, constant)`` pairs meaning
    ``coefficients . (x, y) + constant >= 0`` with the bits MSB first.

    Every inequality must hold for all possible paths of the S-box;
    otherwise it would remove valid characteristics and a ``ValueError`` is
    raised.  Impossible paths that stay uncut are reported in ``uncovered``.
    """
    if isinstance(inequalities, (str, Path)):
        parsed = parse_sbox_inequalities(inequalities, sbox.bits)
    else:
        parsed = tuple(
            (tuple(int(value) for value in coefficients), int(constant))
            for coefficients, constant in inequalities
        )
    if not parsed:
        raise ValueError("no S-box inequalities supplied")

    width = max(1, (sbox.bits + 3) // 4)
    possible = [
        (item, _path_vector(item)) for item in sbox.possible_differentials()
    ]
    impossible = [
        _path_vector(item) for item in sbox.impossible_differentials()
    ]
    built: list[HullInequality] = []
    seen: set[tuple[tuple[int, ...], int]] = set()
    for number, (coefficients, constant) in enumerate(parsed, 1):
        if len(coefficients) != 2 * sbox.bits:
            raise ValueError(
                f"inequality {number}: expected {2 * sbox.bits} "
                f"coefficients for a {sbox.bits}-bit S-box, "
                f"got {len(coefficients)}"
            )
        if (coefficients, constant) in seen:
            continue
        seen.add((coefficients, constant))
        candidate = HullInequality(coefficients, constant)
        for item, vector in possible:
            if candidate.evaluate(vector) < 0:
                raise ValueError(
                    f"inequality {number} "
                    f"({format_sbox_inequality(coefficients, constant, sbox.bits)}) "
                    f"removes the possible path "
                    f"{item.delta_in:0{width}X} -> {item.delta_out:0{width}X}; "
                    "it is not a valid inequality for this S-box"
                )
        eliminated = tuple(
            index
            for index, vector in enumerate(impossible)
            if candidate.evaluate(vector) < 0
        )
        built.append(HullInequality(coefficients, constant, eliminated))

    zero_io, low_weight, _ = _impossible_classes(sbox)
    return SBoxCutSet(
        inequalities=tuple(built),
        selection="custom",
        total_hull_facets=len(built),
        total_cutting_facets=sum(1 for item in built if item.eliminated),
        branch_number=sbox.branch_number(),
        differential_uniformity=sbox.differential_uniformity(),
        targets="custom",
        bits=sbox.bits,
        num_impossibles=len(impossible),
        num_zero_io_impossibles=len(zero_io),
        num_low_weight_impossibles=len(low_weight),
        num_target_impossibles=len(impossible),
        uncovered=_uncovered_paths(sbox, built),
        source=source,
        sbox_name=sbox.name,
        sbox_hex=sbox.to_hex,
    )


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


def impossible_paths_in(
    solution: SPNSolution, sbox: SBox
) -> tuple[tuple[int, int, int, int], ...]:
    """Impossible S-box transitions used by a characteristic.

    Returns ``(round, S-box index, Δin, Δout)`` tuples.  The result is empty
    for a valid characteristic; it can be non-empty only when the model was
    built from inequalities that do not cut every impossible path.
    """
    return tuple(
        (item.round, sbox_index, delta_in, delta_out)
        for item in solution.round_data
        for sbox_index, (delta_in, delta_out) in enumerate(item.sbox_paths)
        if not sbox.is_possible(delta_in, delta_out)
    )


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
    sbox_targets: str = "all"
    sbox_description: str = ""
    sbox_branch_number: int = 0
    sbox_impossibles: int = 0
    sbox_target_impossibles: int = 0
    sbox_uncovered_impossibles: int = 0

    def format_text(self) -> str:
        description = self.sbox_description or (
            f"{self.sbox_selection} "
            f"({self.sbox_selected_facets} selected of "
            f"{self.sbox_cutting_facets} cutting, "
            f"{self.sbox_hull_facets} hull facets)"
        )
        lines = [
            "SPN model summary",
            "=================",
            f"Cipher             : {self.spn_name}",
            f"Rounds             : {self.rounds}",
            f"Block              : {self.block_bits} bits "
            f"({self.num_sboxes} S-boxes/round)",
            f"S-box inequalities : {description}",
            "S-box constraints  : zero-I/O (2 per S-box) + branch number "
            f"B={self.sbox_branch_number} (1 per S-box) + "
            f"{self.sbox_selected_facets} cutting-off (per S-box)",
        ]
        if self.sbox_uncovered_impossibles:
            lines.append(
                f"WARNING            : {self.sbox_uncovered_impossibles} "
                "impossible S-box paths are not cut; the result is a lower "
                "bound and the characteristic may be invalid"
            )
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
        sbox_inequalities: str | SBoxCutSet = "milp",
        sbox_targets: str = "all",
        sbox_extension_k: int = 2,
        round_lower_bounds: bool = True,
        final_nonzero: bool = True,
        window_size: int | None = None,
        window_time_limit: float | None = 600.0,
        name: str | None = None,
    ):
        start = time.perf_counter()
        self.spn = spn
        if isinstance(sbox_inequalities, SBoxCutSet):
            # A ready cut set, e.g. from custom_sbox_cut_set().
            if sbox_inequalities.bits != spn.bits:
                raise ValueError(
                    f"the S-box inequalities are for a "
                    f"{sbox_inequalities.bits}-bit S-box, but the cipher "
                    f"uses a {spn.bits}-bit S-box"
                )
            if (
                sbox_inequalities.sbox_hex
                and sbox_inequalities.sbox_hex != spn.sbox.to_hex
            ):
                raise ValueError(
                    f"the S-box inequalities were made for the S-box "
                    f"{sbox_inequalities.sbox_name} "
                    f"({sbox_inequalities.sbox_hex}), not for this "
                    f"cipher's S-box ({spn.sbox.to_hex})"
                )
            self.sbox_cuts = sbox_inequalities
        else:
            self.sbox_cuts = build_sbox_cut_set(
                spn.sbox,
                selection=sbox_inequalities,
                targets=sbox_targets,
                extension_k=sbox_extension_k,
            )
        self.sbox_inequalities = self.sbox_cuts.selection
        self.sbox_targets = self.sbox_cuts.targets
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
            sbox_inequalities=self.sbox_cuts,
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

                tag = f"{round_index}_{sbox_index}"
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

                # Zero-I/O constraints (Sun et al.): a nonzero input
                # difference never gives a zero output difference and vice
                # versa.  They remove the zero-I/O impossible paths.
                self.model.addConstr(
                    bits * gp.quicksum(inputs) - gp.quicksum(outputs) >= 0,
                    name=f"zeroio_in_{tag}",
                )
                self.model.addConstr(
                    bits * gp.quicksum(outputs) - gp.quicksum(inputs) >= 0,
                    name=f"zeroio_out_{tag}",
                )
                # Differential-branch-number constraint (Mouha et al.): it
                # removes the impossible paths of weight below the branch
                # number.
                self.model.addConstr(
                    gp.quicksum(inputs) + gp.quicksum(outputs)
                    >= self.sbox_cuts.branch_number * active,
                    name=f"dbn_{tag}",
                )

                # State vectors are LSB first, while the hull inequalities
                # order each S-box's bits MSB first.
                sbox_bits = list(reversed(inputs)) + list(reversed(outputs))
                for cut_index, inequality in enumerate(
                    self.sbox_cuts.inequalities
                ):
                    self.model.addConstr(
                        gp.quicksum(
                            coefficient * sbox_bits[index]
                            for index, coefficient in enumerate(
                                inequality.coefficients
                            )
                        )
                        + inequality.constant
                        >= 0,
                        name=f"cut_{tag}_{cut_index}",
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
            sbox_targets=self.sbox_targets,
            sbox_description=self.sbox_cuts.describe(),
            sbox_branch_number=self.sbox_cuts.branch_number,
            sbox_impossibles=self.sbox_cuts.num_impossibles,
            sbox_target_impossibles=self.sbox_cuts.num_target_impossibles,
            sbox_uncovered_impossibles=len(self.sbox_cuts.uncovered),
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
