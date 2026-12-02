"""Convex hull of S-box differential path sets.

The input is the CSV/TXT output produced by the differential extraction
commands (``report`` or ``differentials``).  The output is the set of facet
inequalities of the convex hull of the selected points.

Variables are ordered exactly like the bit-vector report:

    x_0 ... x_{n-1}       input difference bits (MSB first)
    x_n ... x_{2n-1}      output difference bits (MSB first)

Every facet is represented as an integer inequality

    a_0*x_0 + ... + a_{2n-1}*x_{2n-1} + b >= 0

with coefficients divided by their common gcd.  If a test set (normally the
impossible paths) is supplied, each facet also records which test points it
cuts, i.e. which points satisfy the strict opposite inequality.

The facet enumeration uses SciPy/Qhull to find the triangulated facets and
then reconstructs exact integer facet normals from the 0/1 vertices on each
facet.  This avoids floating-point coefficients in the final model.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from fractions import Fraction
from math import gcd, lcm
from pathlib import Path
from typing import Sequence

try:
    import numpy as np
    from scipy.spatial import ConvexHull, QhullError
except ImportError as exc:  # pragma: no cover - exercised when scipy is absent
    raise ImportError(
        "convex-hull support requires numpy and scipy; install with "
        'python -m pip install -e ".[hull]"'
    ) from exc


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DifferentialFile:
    """Parsed differential paths from a report TXT or differentials CSV."""

    source: str
    bits: int
    possibles: tuple[tuple[int, ...], ...]
    impossibles: tuple[tuple[int, ...], ...]

    @property
    def dimension(self) -> int:
        return 2 * self.bits

    @property
    def total(self) -> int:
        return len(self.possibles) + len(self.impossibles)

    def convex_hull(
        self, *, set_kind: str = "possibles"
    ) -> "ConvexHullResult":
        """Compute the hull of the selected section of this file."""
        points, tests = _select_sets(self, set_kind)
        return compute_convex_hull(
            points,
            test_points=tests,
            bits=self.bits,
            source=self.source,
            set_kind=set_kind,
        )


@dataclass(frozen=True)
class HullInequality:
    """One facet inequality ``coefficients . x + constant >= 0``."""

    coefficients: tuple[int, ...]
    constant: int
    eliminated: tuple[int, ...] = ()

    @property
    def num_eliminated(self) -> int:
        return len(self.eliminated)

    def evaluate(self, vector: Sequence[int]) -> int:
        return (
            sum(
                coefficient * int(bit)
                for coefficient, bit in zip(self.coefficients, vector)
            )
            + self.constant
        )

    def expression(self) -> str:
        parts: list[str] = []
        for index, coefficient in enumerate(self.coefficients):
            if coefficient == 0:
                continue
            if coefficient == 1:
                term = f"x{index}"
            elif coefficient == -1:
                term = f"-x{index}"
            else:
                term = f"{coefficient}*x{index}"

            if not parts:
                parts.append(term)
            elif coefficient > 0:
                parts.append(f"+ {term}")
            else:
                parts.append(f"- {term[1:]}" if term.startswith("-") else f"- {term}")

        if self.constant:
            if not parts:
                parts.append(str(self.constant))
            elif self.constant > 0:
                parts.append(f"+ {self.constant}")
            else:
                parts.append(f"- {abs(self.constant)}")

        if not parts:
            parts.append("0")
        return " ".join(parts) + " >= 0"


@dataclass(frozen=True)
class ConvexHullResult:
    """Facets of the convex hull plus optional cutting statistics."""

    source: str
    set_kind: str
    bits: int
    hull_points: tuple[tuple[int, ...], ...]
    test_points: tuple[tuple[int, ...], ...]
    inequalities: tuple[HullInequality, ...]
    raw_facet_count: int
    uncovered_test_point_indices: tuple[int, ...] = ()

    @property
    def dimension(self) -> int:
        return 2 * self.bits

    @property
    def num_points(self) -> int:
        return len(self.hull_points)

    @property
    def num_test_points(self) -> int:
        return len(self.test_points)

    @property
    def num_inequalities(self) -> int:
        return len(self.inequalities)

    @property
    def num_cutting_inequalities(self) -> int:
        return sum(
            1 for inequality in self.inequalities if inequality.eliminated
        )

    @property
    def uncovered_test_points(self) -> tuple[tuple[int, ...], ...]:
        return tuple(
            self.test_points[index]
            for index in self.uncovered_test_point_indices
        )

    @property
    def num_uncovered_test_points(self) -> int:
        return len(self.uncovered_test_point_indices)


# ---------------------------------------------------------------------------
# Reading the previous task's output
# ---------------------------------------------------------------------------
def _parse_int(token: str) -> int:
    try:
        return int(token, 0)
    except ValueError:
        return int(token, 10)


def _parse_vector(line: str) -> tuple[int, ...]:
    text = line.strip()
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1]
    tokens = [token for token in re.split(r"[\s,]+", text) if token]
    if not tokens:
        raise ValueError("empty bit vector")
    if any(token not in ("0", "1") for token in tokens):
        raise ValueError(f"not a 0/1 bit vector: {line!r}")
    vector = tuple(int(token) for token in tokens)
    if len(vector) % 2:
        raise ValueError(
            f"bit vector length must be even (input bits + output bits): "
            f"{len(vector)}"
        )
    return vector


def _dedupe(points: Sequence[tuple[int, ...]]) -> tuple[tuple[int, ...], ...]:
    return tuple(dict.fromkeys(points))


def _read_text(path: Path, text: str, bits: int | None) -> DifferentialFile:
    possibles: list[tuple[int, ...]] = []
    impossibles: list[tuple[int, ...]] = []
    current: str | None = None

    for line_number, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        heading = line.lower().rstrip(":")
        if heading in ("possibles", "possible"):
            current = "possibles"
            continue
        if heading in ("impossibles", "impossible"):
            current = "impossibles"
            continue

        try:
            vector = _parse_vector(line)
        except ValueError as exc:
            raise ValueError(f"{path}:{line_number}: {exc}") from exc

        if current == "impossibles":
            impossibles.append(vector)
        else:
            possibles.append(vector)

    all_vectors = possibles + impossibles
    if not all_vectors:
        raise ValueError(f"{path}: no differential bit vectors found")

    length = len(all_vectors[0])
    if any(len(vector) != length for vector in all_vectors):
        raise ValueError(f"{path}: all bit vectors must have the same length")

    inferred_bits = length // 2
    if bits is None:
        bits = inferred_bits
    elif bits != inferred_bits:
        raise ValueError(
            f"{path}: expected {2 * bits} bits per vector, got {length}"
        )

    return DifferentialFile(
        source=str(path),
        bits=bits,
        possibles=_dedupe(possibles),
        impossibles=_dedupe(impossibles),
    )


def _row_value(row: dict[str, str], field: str) -> str:
    value = row.get(field)
    return "" if value is None else value.strip()


def _read_csv(path: Path, text: str, bits: int | None) -> DifferentialFile:
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise ValueError(f"{path}: empty CSV")

    fields = {name.strip(): name for name in reader.fieldnames if name}
    has_in_bin = "delta_in_bin" in fields and "delta_out_bin" in fields
    has_values = "delta_in" in fields and "delta_out" in fields
    if not has_in_bin and not has_values:
        raise ValueError(
            f"{path}: CSV needs delta_in/delta_out or "
            "delta_in_bin/delta_out_bin columns"
        )

    rows = list(reader)
    if not rows:
        raise ValueError(f"{path}: no differential rows found")

    if has_in_bin:
        lengths = {
            len(_row_value(row, fields["delta_in_bin"]))
            for row in rows
            if _row_value(row, fields["delta_in_bin"])
        }
        if len(lengths) != 1:
            raise ValueError(
                f"{path}: inconsistent delta_in_bin column lengths"
            )
        inferred_bits = lengths.pop()
        if bits is None:
            bits = inferred_bits
        elif bits != inferred_bits:
            raise ValueError(
                f"{path}: expected {bits}-bit binary columns, got "
                f"{inferred_bits}"
            )
    elif bits is None:
        max_value = 0
        for row in rows:
            max_value = max(
                max_value,
                abs(_parse_int(_row_value(row, fields["delta_in"]))),
                abs(_parse_int(_row_value(row, fields["delta_out"]))),
            )
        bits = max(1, max_value.bit_length())

    if bits is None or bits < 1:
        raise ValueError(f"{path}: could not determine the S-box bit width")

    possibles: list[tuple[int, ...]] = []
    impossibles: list[tuple[int, ...]] = []
    has_possible_column = "possible" in fields
    limit = 1 << bits

    for line_number, row in enumerate(rows, 2):
        if has_in_bin:
            in_bin = _row_value(row, fields["delta_in_bin"])
            out_bin = _row_value(row, fields["delta_out_bin"])
            if len(in_bin) != bits or len(out_bin) != bits:
                raise ValueError(
                    f"{path}:{line_number}: expected {bits}-bit binary "
                    "differences"
                )
            vector = tuple(int(bit) for bit in in_bin + out_bin)
        else:
            try:
                delta_in = _parse_int(_row_value(row, fields["delta_in"]))
                delta_out = _parse_int(_row_value(row, fields["delta_out"]))
            except ValueError as exc:
                raise ValueError(
                    f"{path}:{line_number}: difference values must be integers"
                ) from exc
            if not (0 <= delta_in < limit and 0 <= delta_out < limit):
                raise ValueError(
                    f"{path}:{line_number}: differences do not fit in "
                    f"{bits} bits"
                )
            vector = tuple(
                int(bit) for bit in f"{delta_in:0{bits}b}{delta_out:0{bits}b}"
            )

        possible_text = (
            _row_value(row, fields["possible"]).lower()
            if has_possible_column
            else "1"
        )
        if possible_text in ("1", "true", "yes"):
            possibles.append(vector)
        elif possible_text in ("0", "false", "no"):
            impossibles.append(vector)
        elif possible_text:
            raise ValueError(
                f"{path}:{line_number}: unrecognised possible value "
                f"{possible_text!r}"
            )
        else:
            possibles.append(vector)

    return DifferentialFile(
        source=str(path),
        bits=bits,
        possibles=_dedupe(possibles),
        impossibles=_dedupe(impossibles),
    )


def read_differential_file(
    path: str | Path, *, bits: int | None = None
) -> DifferentialFile:
    """Read a differential report TXT or differentials CSV.

    The TXT parser expects the ``Possibles:`` / ``Impossibles:`` report from
    :func:`milpcrypt.report.write_differential_report`.  It also accepts a
    plain list of bit vectors, which is treated as the possible set.
    """
    path = Path(path).expanduser()
    text = path.read_text(encoding="utf-8-sig")
    first_line = next(
        (
            line.strip()
            for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ),
        "",
    )

    if path.suffix.lower() == ".csv" or first_line.lower().startswith(
        "delta_in"
    ):
        return _read_csv(path, text, bits)
    return _read_text(path, text, bits)


def _select_sets(
    data: DifferentialFile, set_kind: str
) -> tuple[tuple[tuple[int, ...], ...], tuple[tuple[int, ...], ...]]:
    if set_kind == "possibles":
        return data.possibles, data.impossibles
    if set_kind == "impossibles":
        return data.impossibles, data.possibles
    if set_kind == "all":
        return _dedupe(data.possibles + data.impossibles), ()
    raise ValueError(
        f"unknown set {set_kind!r}; expected possibles, impossibles, or all"
    )


# ---------------------------------------------------------------------------
# Exact facet reconstruction
# ---------------------------------------------------------------------------
def _rank_fraction(rows: Sequence[Sequence[int]]) -> int:
    if not rows:
        return 0

    matrix = [list(map(Fraction, row)) for row in rows]
    row_count = len(matrix)
    column_count = len(matrix[0])
    rank = 0

    for column in range(column_count):
        pivot = next(
            (
                row
                for row in range(rank, row_count)
                if matrix[row][column] != 0
            ),
            None,
        )
        if pivot is None:
            continue

        matrix[rank], matrix[pivot] = matrix[pivot], matrix[rank]
        pivot_value = matrix[rank][column]
        matrix[rank] = [value / pivot_value for value in matrix[rank]]

        for row in range(row_count):
            if row == rank or matrix[row][column] == 0:
                continue
            factor = matrix[row][column]
            matrix[row] = [
                matrix[row][index] - factor * matrix[rank][index]
                for index in range(column_count)
            ]

        rank += 1
        if rank == row_count:
            break

    return rank


def _select_affine_independent(
    points: Sequence[tuple[int, ...]], dimension: int
) -> list[tuple[int, ...]]:
    base = points[0]
    selected = [base]
    rows: list[list[int]] = []

    for point in points[1:]:
        difference = [
            int(point[index]) - int(base[index])
            for index in range(dimension)
        ]
        candidate = rows + [difference]
        if _rank_fraction(candidate) > len(rows):
            selected.append(point)
            rows = candidate
        if len(selected) == dimension:
            return selected

    raise ValueError(
        f"could not find {dimension} affinely independent vertices on a facet"
    )


def _integer_normal(
    points: Sequence[tuple[int, ...]],
) -> tuple[tuple[int, ...], int]:
    dimension = len(points[0])
    if len(points) != dimension:
        raise ValueError("expected exactly d affinely independent points")

    base = points[0]
    rows = [
        [
            Fraction(int(point[index]) - int(base[index]))
            for index in range(dimension)
        ]
        for point in points[1:]
    ]
    row_count = len(rows)
    pivot_columns: list[int] = []
    rank = 0

    for column in range(dimension):
        pivot = next(
            (
                row
                for row in range(rank, row_count)
                if rows[row][column] != 0
            ),
            None,
        )
        if pivot is None:
            continue

        rows[rank], rows[pivot] = rows[pivot], rows[rank]
        pivot_value = rows[rank][column]
        rows[rank] = [value / pivot_value for value in rows[rank]]

        for row in range(row_count):
            if row == rank or rows[row][column] == 0:
                continue
            factor = rows[row][column]
            rows[row] = [
                rows[row][index] - factor * rows[rank][index]
                for index in range(dimension)
            ]

        pivot_columns.append(column)
        rank += 1
        if rank == row_count:
            break

    free_columns = [
        column for column in range(dimension) if column not in pivot_columns
    ]
    if len(free_columns) != 1:
        raise ValueError("facet vertices are not affinely independent")

    free = free_columns[0]
    normal = [Fraction(0) for _ in range(dimension)]
    normal[free] = Fraction(1)
    for row, column in enumerate(pivot_columns):
        normal[column] = -rows[row][free]

    denominator = 1
    for value in normal:
        denominator = lcm(denominator, value.denominator)

    coefficients = [int(value * denominator) for value in normal]
    divisor = 0
    for coefficient in coefficients:
        divisor = gcd(divisor, abs(coefficient))
    if divisor == 0:
        raise ValueError("zero facet normal")
    coefficients = [coefficient // divisor for coefficient in coefficients]

    constant = -sum(
        coefficients[index] * int(base[index])
        for index in range(dimension)
    )
    divisor = 0
    for value in coefficients + [constant]:
        divisor = gcd(divisor, abs(value))
    if divisor:
        coefficients = [value // divisor for value in coefficients]
        constant //= divisor

    return tuple(coefficients), constant


def _extract_facets(
    points: np.ndarray, hull: ConvexHull
) -> tuple[tuple[tuple[int, ...], int], ...]:
    dimension = points.shape[1]
    point_rows = [
        tuple(int(value) for value in point) for point in points.tolist()
    ]

    # Qhull triangulates non-simplicial facets.  Merge the floating
    # hyperplanes first so exact reconstruction is done once per facet.
    groups: dict[tuple[float, ...], np.ndarray] = {}
    for equation in hull.equations:
        first_nonzero = next(
            (
                value
                for value in equation[:-1]
                if abs(float(value)) > 1e-8
            ),
            None,
        )
        if first_nonzero is None:
            continue
        sign = 1.0 if first_nonzero > 0 else -1.0
        key = tuple(
            float(round(float(value) * sign, 6)) for value in equation
        )
        groups.setdefault(key, equation)

    facets: set[tuple[tuple[int, ...], int]] = set()

    for equation in groups.values():
        normal = equation[:-1]
        constant = equation[-1]
        values = points.astype(float) @ normal + constant

        on_facet: np.ndarray | None = None
        for tolerance in (1e-7, 1e-6, 1e-5, 1e-4):
            candidate = points[np.abs(values) < tolerance]
            if len(candidate) >= dimension:
                on_facet = candidate
                break
        if on_facet is None:
            raise ValueError(
                "could not collect enough vertices on a Qhull facet; "
                "the input may be numerically degenerate"
            )

        selected = _select_affine_independent(
            [tuple(int(value) for value in point) for point in on_facet],
            dimension,
        )
        coefficients, offset = _integer_normal(selected)

        exact_values = points @ np.asarray(coefficients, dtype=np.int64) + offset
        if int(exact_values.min()) < 0:
            coefficients = tuple(-value for value in coefficients)
            offset = -offset
            exact_values = -exact_values

        if int(exact_values.min()) != 0:
            raise ValueError(
                "reconstructed facet does not touch the convex hull"
            )
        if int(np.count_nonzero(exact_values == 0)) < dimension:
            raise ValueError(
                "reconstructed facet has too few hull vertices"
            )
        if int(exact_values.max()) == 0:
            raise ValueError("degenerate facet hyperplane")

        facets.add((coefficients, offset))

    return tuple(sorted(facets))


# ---------------------------------------------------------------------------
# Public computation API
# ---------------------------------------------------------------------------
def _coerce_points(
    points: Sequence[Sequence[int]], bits: int | None
) -> tuple[tuple[int, ...], ...]:
    vectors = tuple(tuple(int(value) for value in point) for point in points)
    for vector in vectors:
        if len(vector) % 2:
            raise ValueError("differential vectors must have an even length")
        if any(value not in (0, 1) for value in vector):
            raise ValueError("differential vectors must contain only 0 and 1")
        if bits is not None and len(vector) != 2 * bits:
            raise ValueError(
                f"expected {2 * bits}-bit vectors, got {len(vector)} bits"
            )
    return vectors


def compute_convex_hull(
    points: Sequence[Sequence[int]],
    *,
    test_points: Sequence[Sequence[int]] = (),
    bits: int | None = None,
    source: str = "",
    set_kind: str = "custom",
) -> ConvexHullResult:
    """Compute the integer facet inequalities of a differential point set."""
    hull_points = _coerce_points(points, bits)
    if not hull_points:
        raise ValueError("no hull points supplied")
    if bits is None:
        bits = len(hull_points[0]) // 2
        hull_points = _coerce_points(hull_points, bits)
    if bits < 1:
        raise ValueError("bit width must be positive")

    dimension = 2 * bits
    test_vectors = _coerce_points(test_points, bits)
    hull_points = _dedupe(hull_points)
    test_vectors = _dedupe(test_vectors)

    if len(hull_points) < dimension + 1:
        raise ValueError(
            f"need at least {dimension + 1} points for a full-dimensional "
            f"{dimension}-dimensional hull, got {len(hull_points)}"
        )

    array = np.asarray(hull_points, dtype=np.int64)
    centered_rank = _rank_fraction(
        [
            [int(array[row][column]) - int(array[0][column]) for column in range(dimension)]
            for row in range(1, len(array))
        ]
    )
    if centered_rank < dimension:
        raise ValueError(
            f"the point set spans only {centered_rank} dimensions, not "
            f"{dimension}; include the (0,0) path or more differentials"
        )

    try:
        hull = ConvexHull(array.astype(float))
    except QhullError as exc:
        raise ValueError(f"Qhull failed to build the convex hull: {exc}") from exc

    raw_facets = _extract_facets(array, hull)

    if test_vectors:
        test_array = np.asarray(test_vectors, dtype=np.int64)
        covered = np.zeros(len(test_array), dtype=bool)
        inequalities: list[HullInequality] = []
        for coefficients, constant in raw_facets:
            values = (
                test_array @ np.asarray(coefficients, dtype=np.int64)
                + constant
            )
            cut = values < 0
            covered |= cut
            inequalities.append(
                HullInequality(
                    coefficients=coefficients,
                    constant=constant,
                    eliminated=tuple(int(index) for index in np.flatnonzero(cut)),
                )
            )
        uncovered = tuple(int(index) for index in np.flatnonzero(~covered))
    else:
        inequalities = [
            HullInequality(coefficients, constant)
            for coefficients, constant in raw_facets
        ]
        uncovered = ()

    return ConvexHullResult(
        source=source,
        set_kind=set_kind,
        bits=bits,
        hull_points=hull_points,
        test_points=test_vectors,
        inequalities=tuple(inequalities),
        raw_facet_count=len(hull.equations),
        uncovered_test_point_indices=uncovered,
    )


def compute_convex_hull_from_file(
    path: str | Path,
    *,
    set_kind: str = "possibles",
    bits: int | None = None,
) -> ConvexHullResult:
    """Read a differential CSV/TXT file and compute its convex hull."""
    return read_differential_file(path, bits=bits).convex_hull(
        set_kind=set_kind
    )


# ---------------------------------------------------------------------------
# Reporting and exports
# ---------------------------------------------------------------------------
def format_hull_summary(result: ConvexHullResult) -> str:
    lines = [
        "Convex hull report",
        "==================",
        f"Source            : {result.source}",
        f"Hull set          : {result.set_kind}",
        f"S-box bits        : {result.bits}",
        f"Variables         : x0..x{result.dimension - 1} "
        f"(x0..x{result.bits - 1} input, "
        f"x{result.bits}..x{result.dimension - 1} output)",
        f"Hull points       : {result.num_points}",
        f"Test points       : {result.num_test_points}",
        f"Dimension         : {result.dimension}",
        f"Qhull facets      : {result.raw_facet_count} (triangulated)",
        f"Unique facets     : {result.num_inequalities}",
        f"Cutting facets    : {result.num_cutting_inequalities}",
        f"Uncovered tests   : {result.num_uncovered_test_points}",
    ]
    if result.num_uncovered_test_points:
        lines.append(
            "  warning: some test points are inside the hull and cannot be "
            "separated by a facet"
        )
    return "\n".join(lines)


def format_hull_inequalities(
    result: ConvexHullResult, limit: int | None = None
) -> str:
    lines = [
        f"Facet inequalities (a.x + b >= 0), {result.num_inequalities} total:",
        "x0..x%d = input bits, x%d..x%d = output bits"
        % (result.bits - 1, result.bits, result.dimension - 1),
        "cuts = number of test points with a.x + b < 0",
        "",
    ]
    shown = (
        result.inequalities
        if limit is None
        else result.inequalities[:limit]
    )
    for index, inequality in enumerate(shown, 1):
        lines.append(
            f"#{index}: a={inequality.coefficients}, "
            f"b={inequality.constant}, cuts={inequality.num_eliminated}"
        )
    if limit is not None and len(result.inequalities) > limit:
        lines.append(
            f"... {len(result.inequalities) - limit} more "
            "(use --limit 0 to show all)"
        )
    return "\n".join(lines)


def write_hull_report(path: str | Path, result: ConvexHullResult) -> Path:
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        format_hull_summary(result)
        + "\n\n"
        + format_hull_inequalities(result)
        + "\n",
        encoding="utf-8",
    )
    return path


def write_hull_csv(path: str | Path, result: ConvexHullResult) -> Path:
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        ["facet_id"]
        + [f"a{index}" for index in range(result.dimension)]
        + ["constant", "num_cuts", "cut_indices"]
    )
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for index, inequality in enumerate(result.inequalities, 1):
            writer.writerow(
                [index]
                + list(inequality.coefficients)
                + [
                    inequality.constant,
                    inequality.num_eliminated,
                    ";".join(str(item) for item in inequality.eliminated),
                ]
            )
    return path


def write_hull_json(path: str | Path, result: ConvexHullResult) -> Path:
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source": result.source,
        "set_kind": result.set_kind,
        "bits": result.bits,
        "dimension": result.dimension,
        "full_dimensional": True,
        "num_hull_points": result.num_points,
        "num_test_points": result.num_test_points,
        "raw_facet_count": result.raw_facet_count,
        "num_inequalities": result.num_inequalities,
        "num_cutting_inequalities": result.num_cutting_inequalities,
        "uncovered_test_point_indices": list(
            result.uncovered_test_point_indices
        ),
        "test_points": [list(point) for point in result.test_points],
        "inequalities": [
            {
                "id": index,
                "coefficients": list(inequality.coefficients),
                "constant": inequality.constant,
                "num_cuts": inequality.num_eliminated,
                "cut_indices": list(inequality.eliminated),
                "expression": inequality.expression(),
            }
            for index, inequality in enumerate(result.inequalities, 1)
        ],
    }
    path.write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    return path
