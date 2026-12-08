"""Reading and writing S-box inequalities.

An S-box inequality is a linear inequality over the ``2n`` difference bits of
an ``n``-bit S-box,

    a_0*x_0 + ... + a_{n-1}*x_{n-1} + b_0*y_0 + ... + b_{n-1}*y_{n-1} + c >= 0

where ``x_0 .. x_{n-1}`` are the input difference bits and ``y_0 .. y_{n-1}``
the output difference bits, both MSB first (``x_0`` is the most significant
input bit).  This is the variable order of the convex-hull module and of the
thesis.

Accepted input formats:

* linear expressions, one per line, as in an LP file or the thesis::

      -x0 + x1 + x2 - x3 - y3 + 2 >= 0
      c7: 2 x0 + x1 - y3 >= -1
      x0 + x1 <= 3

  Variables are ``x0..x{n-1}`` / ``y0..y{n-1}`` (``x_0`` style also works);
  ``x{n}..x{2n-1}`` are accepted as the output bits, matching the hull
  report.  LP section keywords (``Subject To``, ``Binary``, ``End`` ...) and
  comment lines are ignored, so the constraint section of an LP file can be
  pasted as is.
* numeric rows of ``2n + 1`` integers: the ``2n`` coefficients followed by
  the constant ``c``.
* the CSV or JSON written by the ``hull`` command, or a JSON list of
  ``[a_0, ..., a_{2n-1}, c]`` rows.
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Sequence

# (coefficients, constant) meaning ``coefficients . v + constant >= 0``.
Inequality = tuple[tuple[int, ...], int]

_LP_KEYWORDS = frozenset(
    {
        "minimize",
        "minimise",
        "maximize",
        "maximise",
        "min",
        "max",
        "subject to",
        "such that",
        "st",
        "s.t.",
        "st.",
        "bounds",
        "bound",
        "binary",
        "binaries",
        "bin",
        "general",
        "generals",
        "gen",
        "end",
    }
)
_RELATIONS = (
    (">=", 1),
    ("=>", 1),
    ("≥", 1),
    ("<=", -1),
    ("=<", -1),
    ("≤", -1),
)
_TERM = re.compile(r"([+-]?)(\d+)?\*?([A-Za-z_]\w*)?")
_VARIABLE = re.compile(r"^([xyXY])_?(\d+)$")
_LABEL = re.compile(r"^\s*[\w.\[\]]+\s*:(?!=)")


def _variable_index(name: str, bits: int) -> int:
    match = _VARIABLE.match(name)
    if match is None:
        raise ValueError(
            f"unknown variable {name!r}; use x0..x{bits - 1} for input bits "
            f"and y0..y{bits - 1} for output bits"
        )
    kind = match.group(1).lower()
    index = int(match.group(2))
    if kind == "y":
        if index >= bits:
            raise ValueError(
                f"{name}: a {bits}-bit S-box has output bits y0..y{bits - 1}"
            )
        return bits + index
    if index >= 2 * bits:
        raise ValueError(
            f"{name}: a {bits}-bit S-box has variables x0..x{2 * bits - 1}"
        )
    return index


def _parse_linear(text: str, bits: int) -> tuple[list[int], int]:
    """Parse ``2 x0 - y1 + 3`` into coefficients and a constant."""
    compact = re.sub(r"\s+", "", text.replace("−", "-"))
    coefficients = [0] * (2 * bits)
    constant = 0
    position = 0
    if not compact:
        raise ValueError("empty side of an inequality")
    while position < len(compact):
        match = _TERM.match(compact, position)
        if match is None or match.end() == position:
            raise ValueError(f"cannot parse {text.strip()!r}")
        sign, number, name = match.groups()
        if number is None and name is None:
            raise ValueError(f"cannot parse {text.strip()!r}")
        if position > 0 and not sign:
            raise ValueError(f"missing + or - in {text.strip()!r}")
        value = int(number) if number is not None else 1
        if sign == "-":
            value = -value
        if name is None:
            constant += value
        else:
            coefficients[_variable_index(name, bits)] += value
        position = match.end()
    return coefficients, constant


def _parse_expression(line: str, bits: int) -> Inequality:
    body = _LABEL.sub("", line, count=1)
    for symbol, direction in _RELATIONS:
        if symbol in body:
            left, right = body.split(symbol, 1)
            break
    else:
        raise ValueError(
            "expected an inequality with >= or <= (equalities and strict "
            "inequalities are not supported)"
        )
    left_coefficients, left_constant = _parse_linear(left, bits)
    right_coefficients, right_constant = _parse_linear(right, bits)
    coefficients = tuple(
        direction * (a - b)
        for a, b in zip(left_coefficients, right_coefficients)
    )
    constant = direction * (left_constant - right_constant)
    return coefficients, constant


def _from_numbers(values: Sequence[object], bits: int) -> Inequality:
    numbers = [int(value) for value in values]
    if len(numbers) != 2 * bits + 1:
        raise ValueError(
            f"expected {2 * bits} coefficients followed by the constant "
            f"({2 * bits + 1} integers), got {len(numbers)}"
        )
    return tuple(numbers[:-1]), numbers[-1]


def _from_json(payload: object, bits: int) -> list[Inequality]:
    if isinstance(payload, dict):
        payload = payload.get("inequalities")
    if not isinstance(payload, list):
        raise ValueError(
            'JSON must be a list of rows or an object with "inequalities"'
        )
    result: list[Inequality] = []
    for index, item in enumerate(payload, 1):
        try:
            if isinstance(item, dict):
                coefficients = tuple(int(v) for v in item["coefficients"])
                if len(coefficients) != 2 * bits:
                    raise ValueError(
                        f"expected {2 * bits} coefficients, "
                        f"got {len(coefficients)}"
                    )
                result.append((coefficients, int(item.get("constant", 0))))
            else:
                result.append(_from_numbers(item, bits))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"inequality {index}: {exc}") from exc
    return result


def _from_hull_csv(text: str, bits: int) -> list[Inequality]:
    reader = csv.DictReader(io.StringIO(text))
    result: list[Inequality] = []
    for index, row in enumerate(reader, 1):
        try:
            coefficients = tuple(
                int(row[f"a{position}"]) for position in range(2 * bits)
            )
            result.append((coefficients, int(row["constant"])))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(
                f"CSV row {index}: expected columns a0..a{2 * bits - 1} "
                "and constant"
            ) from exc
    return result


def parse_sbox_inequalities(spec: str | Path, bits: int) -> tuple[Inequality, ...]:
    """Parse S-box inequalities from a file path or from text.

    Returns ``(coefficients, constant)`` pairs meaning
    ``coefficients . (x_0..x_{n-1}, y_0..y_{n-1}) + constant >= 0``.
    """
    if bits < 1:
        raise ValueError("bit width must be positive")
    raw = str(spec)
    try:
        path = Path(raw).expanduser()
        is_file = "\n" not in raw and path.is_file()
    except (OSError, ValueError):
        is_file = False
    text = path.read_text(encoding="utf-8-sig") if is_file else raw
    stripped = text.strip()
    if not stripped:
        raise ValueError("no S-box inequalities supplied")

    if stripped[0] in "[{":
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON: {exc}") from exc
        inequalities = _from_json(payload, bits)
    elif re.match(r"^\s*facet_id\s*,", stripped, flags=re.IGNORECASE):
        inequalities = _from_hull_csv(stripped, bits)
    else:
        inequalities = []
        for number, line in enumerate(stripped.splitlines(), 1):
            content = line.split("#", 1)[0].split("//", 1)[0].strip()
            if not content or content.startswith("\\"):
                continue
            if content.lower().rstrip(":") in _LP_KEYWORDS:
                continue
            try:
                if re.search(r"[A-Za-z]", content):
                    inequalities.append(_parse_expression(content, bits))
                else:
                    inequalities.append(
                        _from_numbers(
                            [t for t in re.split(r"[\s,;]+", content) if t],
                            bits,
                        )
                    )
            except ValueError as exc:
                raise ValueError(f"line {number}: {exc}") from exc

    if not inequalities:
        raise ValueError("no S-box inequalities found")
    for index, (coefficients, _) in enumerate(inequalities, 1):
        if not any(coefficients):
            raise ValueError(f"inequality {index} has no variables")
    return tuple(inequalities)


def format_sbox_inequality(
    coefficients: Sequence[int], constant: int, bits: int
) -> str:
    """LP-style text, e.g. ``-x0 + x1 + 2 y3 >= -2``."""
    names = [f"x{index}" for index in range(bits)] + [
        f"y{index}" for index in range(bits)
    ]
    parts: list[str] = []
    for name, coefficient in zip(names, coefficients):
        if coefficient == 0:
            continue
        magnitude = abs(coefficient)
        term = name if magnitude == 1 else f"{magnitude} {name}"
        if not parts:
            parts.append(term if coefficient > 0 else f"-{term}")
        else:
            parts.append(f"+ {term}" if coefficient > 0 else f"- {term}")
    if not parts:
        parts.append("0")
    return " ".join(parts) + f" >= {-constant}"
