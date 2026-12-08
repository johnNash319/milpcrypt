# milpcrypt — Usage Guide

**Last updated:** 2026-12-08
**Version:** 0.13.0
**Repository:** <https://github.com/johnNash319/milpcrypt> (public; only the owner can push to `main`)

This guide explains how to install and use the `milpcrypt` toolkit. For the
project overview, thesis context, and the PRESENT DDT validation finding, see
[`README.md`](README.md).

> **Maintenance rule.** This file is part of the deliverable. Whenever a CLI
> command, option, preset, public API, export format, dependency, or roadmap
> item changes, update this guide in the same commit. A checklist is provided
> in [Keeping this guide current](#keeping-this-guide-current).

## Contents

1. [Installation](#1-installation)
2. [Core concepts](#2-core-concepts)
3. [Command-line reference](#3-command-line-reference)
4. [Common workflows](#4-common-workflows)
5. [Python API](#5-python-api)
6. [File formats](#6-file-formats)
7. [Built-in presets](#7-built-in-presets)
8. [Thesis validation](#8-thesis-validation)
9. [Troubleshooting](#9-troubleshooting)
10. [Development and maintenance](#10-development-and-maintenance)
11. [Roadmap](#11-roadmap)
12. [Change log](#12-change-log)

---

## 1. Installation

### Requirements

- Python **3.10 or newer** (tested on Python 3.14)
- Git
- The core extraction code uses **only the Python standard library**
- Convex hull: `scipy` (+ NumPy)
- SPN MILP model: `gurobipy` + `scipy` (Gurobi license required)
- Graphical UI: `streamlit` + `plotly`

### Clone and install

The repository is public, so anyone can clone it read-only. To push changes
you must authenticate as the owner, `johnNash319`:

```powershell
git clone https://github.com/johnNash319/milpcrypt.git
cd milpcrypt
python -m pip install -e ".[dev,milp,ui]"
```

The editable install makes `milpcrypt` importable and installs `pytest`,
the convex-hull dependencies (`numpy`, `scipy`), `gurobipy` for the SPN
model, and `streamlit` for the UI. Use `".[dev]"` if you only need
extraction and hull work.
The console script `milpcrypt` may not be on `PATH` on Windows, so the
documentation uses the portable form:

```powershell
python -m milpcrypt --version
```

If you prefer the shell command, add the Python scripts directory to `PATH`
or invoke the installed `milpcrypt.exe` directly.

### Optional extras

```powershell
# Extraction + convex hull without Gurobi
python -m pip install -e ".[hull]"

# Full SPN MILP model support (Gurobi + scipy)
python -m pip install -e ".[milp]"

# Streamlit UI
python -m pip install -e ".[ui]"
```

### Verify the installation

```powershell
python -m milpcrypt presets
python -m milpcrypt info present
python -m pytest
```

The test suite currently has 127 tests and should pass on a clean checkout.

---

## 2. Core concepts

### 2.1 S-box input formats

A `SPEC` accepted by the CLI can be any of the following:

| Form | Example | Notes |
| --- | --- | --- |
| Preset name | `present`, `prince`, `prince-inverse`, `klein` | Case-insensitive; a few aliases are accepted |
| Hex nibble string | `c56b90ad3ef84712` | One hex digit per S-box value; intended for ≤4-bit S-boxes |
| Comma-separated values | `12,5,6,11,9,0,10,13,3,14,15,8,4,7,1,2` | Decimal or `0x`-prefixed values; works for larger S-boxes |
| Text file | `.\my_sbox.txt` | File contains either of the two forms above |

Examples:

```powershell
python -m milpcrypt info present
python -m milpcrypt info c56b90ad3ef84712
python -m milpcrypt info "12,5,6,11,9,0,10,13,3,14,15,8,4,7,1,2"
python -m milpcrypt info .\my_sbox.txt
```

> **Hex strings are nibble-oriented.** A compact hex string is read as one
> value per hex digit. For an 8-bit S-box, use a comma-separated list of
> values (for example `0x63,0x7c,0x77,...`) rather than a 256-character hex
> string.

The S-box table length must be a power of two, and every value must be in
`0 .. size-1`. The current implementation supports up to 12-bit S-boxes;
building a DDT costs `O(2^(2n))`, so 8-bit is comfortable and 12-bit is
already large.

### 2.2 Difference distribution table (DDT)

For an `n`-bit S-box `S`, the DDT entry is

```text
DDT[Δin][Δout] = #{ x : S(x) XOR S(x XOR Δin) = Δout }
```

`SBox.ddt` is a `2^n × 2^n` tuple of tuples. Every row and column sums to
`2^n`.

### 2.3 Possible and impossible paths

A differential path is the pair `(Δin, Δout)`.

- **Possible**: `DDT[Δin][Δout] > 0`
- **Impossible**: `DDT[Δin][Δout] == 0`

The all-zero path `(0,0)` is possible. It is included in the counts reported
by `info` and `summary()` because the total is `2^n × 2^n` pairs.

The `differentials --kind possible` command excludes `(0,0)` by default;
add `--include-zero-path` to include it. `--kind all` always includes it.

### 2.4 Differential branch number

The project uses the S-box differential branch number

```text
B = min( wt(Δin) + wt(Δout) )
```

over all possible paths with `Δin ≠ 0`. Every nonzero path whose total
Hamming weight is below `B` is therefore impossible.

| S-box | Branch number |
| --- | ---: |
| PRESENT | 3 |
| PRINCE | 2 |
| PRINCE inverse | 2 |
| KLEIN | 2 |

### 2.5 Impossible-path classes

`SBox.classify_impossible()` partitions the impossible paths in the order
used by the thesis:

| CLI value | Meaning | Eliminated by |
| --- | --- | --- |
| `zero-nonzero` | `Δin = 0`, `Δout ≠ 0` | Sun et al. zero/nonzero constraints |
| `nonzero-zero` | `Δin ≠ 0`, `Δout = 0` | Sun et al. zero/nonzero constraints |
| `low-weight` | nonzero path with `wt < B` | differential branch-number constraints |
| `other` | remaining impossible paths | cutting-off inequalities |

Only the `other` class needs to be eliminated by the convex-hull
cutting-off inequality set.

---

## 3. Command-line reference

General form:

```powershell
python -m milpcrypt [--version] COMMAND [OPTIONS] [SPEC]
```

List all commands and options:

```powershell
python -m milpcrypt --help
python -m milpcrypt COMMAND --help
```

### 3.1 `presets`

List the built-in S-boxes with their source references.

```powershell
python -m milpcrypt presets
```

### 3.2 `info`

Show a summary: hex table, permutation status, differential uniformity,
branch number, possible/impossible counts, and impossible-path classes.

```powershell
python -m milpcrypt info present
python -m milpcrypt info prince --json
```

Options:

| Option | Meaning |
| --- | --- |
| `--json` | Emit a machine-readable JSON object instead of text |

Example output (PRESENT):

```text
S-box: PRESENT
  hex                 : C56B90AD3EF84712
  size                : 4-bit, 16 values
  permutation         : yes
  differential unif.  : 4
  branch number       : 3

Differential pairs (2^n x 2^n, including the zero path):
  possible            : 97
    of which nonzero  : 96
  impossible          : 159

Impossible-path classes (thesis Chapter 3):
  zero -> nonzero     : 15
  nonzero -> zero     : 15
  weight < branch (3) : 16
  other               : 113
```

### 3.3 `ddt`

Print a small DDT in the terminal, or write the full DDT to CSV.

```powershell
python -m milpcrypt ddt present
python -m milpcrypt ddt present --csv results/present_ddt.csv
```

Options:

| Option | Meaning |
| --- | --- |
| `--csv PATH` | Write the full DDT as CSV instead of printing it |
| `--max-bits N` | Largest DDT allowed in the terminal (default: 5) |

A DDT larger than `--max-bits` is refused in the terminal; use `--csv` for
8-bit or larger S-boxes.

### 3.4 `differentials`

List possible, impossible, or all differential paths. This is the main
command for feeding the next MILP stage.

```powershell
# All 256 pairs of a 4-bit S-box
python -m milpcrypt differentials present --kind all --limit 20

# Possible paths without (0,0) by default
python -m milpcrypt differentials present --kind possible --limit 20

# Possible paths including (0,0)
python -m milpcrypt differentials present --kind possible --include-zero-path

# All impossible paths
python -m milpcrypt differentials present --kind impossible --limit 20

# Only the paths that need cutting-off inequalities
python -m milpcrypt differentials present --kind impossible --class other --limit 20

# Export all 113 "other" impossible paths
python -m milpcrypt differentials present --kind impossible --class other `
  --csv results/present_other_impossible.csv `
  --json results/present_other_impossible.json
```

Options:

| Option | Meaning |
| --- | --- |
| `--kind {all,possible,impossible}` | Which paths to select (default: `all`) |
| `--class CLASS` | Filter impossible paths: `zero-nonzero`, `nonzero-zero`, `low-weight`, `other` |
| `--limit N` | Rows shown in the terminal; `0` means all (default: 60) |
| `--include-zero-path` | Include `(0,0)` when `--kind possible` |
| `--csv PATH` | Export **all** selected paths to CSV |
| `--json PATH` | Export **all** selected paths to JSON |

Notes:

- `--class` is only valid with `--kind impossible`.
- `--limit` affects only terminal display; CSV/JSON exports are not truncated.
- If an export path is supplied, the terminal table is skipped and only the
  export confirmation is printed. Run without `--csv`/`--json` to see the
  table.
- The terminal table includes the class column when listing impossible paths.

### 3.5 `thesis-check`

Compare computed values with the numbers and DDTs printed in the thesis.

```powershell
python -m milpcrypt thesis-check
python -m milpcrypt thesis-check --json
python -m milpcrypt thesis-check --strict
```

Options:

| Option | Meaning |
| --- | --- |
| `--strict` | Exit with status 1 if any consistency check fails |
| `--json` | Emit JSON with `passed`, `failed`, and per-check details |

Current state: **18 checks pass and 2 fail**. Both failures are the PRESENT
Table 3.2 inconsistency described in
[README.md](README.md#important-validation-finding-present-table-32). The
default command still exits `0`; use `--strict` in CI if failures should
block. `scripts/validate_thesis.py` always exits `1` when a check fails.

### 3.6 `report`

Write a text file containing every possible differential path followed by
every impossible path:

```powershell
python -m milpcrypt report present --output results/present_differentials.txt
python -m milpcrypt report present -o results/present_nonzero.txt --skip-zero-path
```

Options:

| Option | Meaning |
| --- | --- |
| `--output PATH`, `-o PATH` | Output text file (required) |
| `--skip-zero-path` | Omit the trivial `(0,0)` path from the possible section |

The file has exactly this structure:

```text
Possibles:

(0,0,0,0,0,0,0,0)
(0,0,0,1,0,0,1,1)
...

Impossibles:

(0,0,0,0,0,0,0,1)
(0,0,0,0,0,0,1,0)
...
```

Each line is a `2n`-bit vector: the first `n` bits are the input difference
and the next `n` bits are the output difference. For a 4-bit S-box,
`(0,0,0,1,0,0,1,1)` means `Δin = 0001` and `Δout = 0011` (the PRESENT path
`1 -> 3`). The default includes `(0,0)`, so the possible count matches the
thesis's `2^n × 2^n` counting convention (97 for PRESENT). With
`--skip-zero-path`, the possible section has 96 entries for PRESENT.

### 3.7 `hull`

Compute the exact integer facet inequalities of the convex hull of a
differential set read from the CSV/TXT output of the previous commands.

```powershell
# TXT report -> text hull report
python -m milpcrypt hull results/present_differentials.txt `
  -o results/present_hull.txt

# Also export machine-readable facets
python -m milpcrypt hull results/present_differentials.txt `
  -o results/present_hull.txt `
  --json results/present_hull.json `
  --csv results/present_hull.csv

# CSV from differentials --kind all
python -m milpcrypt differentials present --kind all `
  --csv results/present_all.csv
python -m milpcrypt hull results/present_all.csv -o results/present_hull.txt
```

Options:

| Option | Meaning |
| --- | --- |
| `INPUT` | TXT report or differentials CSV |
| `--set {possibles,impossibles,all}` | Which parsed set to hull (default: `possibles`) |
| `--bits N` | S-box width when the CSV has no `*_bin` columns |
| `--output PATH`, `-o PATH` | Write the text hull report |
| `--json PATH` | Write facets and cut indices as JSON |
| `--csv PATH` | Write facet coefficients as CSV |
| `--limit N` | Terminal inequalities to show; `0` means all (default: 20) |

If no output option is given, the command prints the summary and the first
`--limit` inequalities. Each facet is an integer inequality

```text
a0*x0 + ... + a{2n-1}*x{2n-1} + b >= 0
```

where `x0..x{n-1}` are the input difference bits and `x{n}..x{2n-1}` are the
output difference bits, in the same order as the bit-vector report. `cuts`
is the number of test points (normally the impossible paths) that violate
the inequality.

The verified facet counts on the built-in S-boxes are:

| S-box | Possible points | Facets | Cutting facets | Uncovered impossible paths |
| --- | ---: | ---: | ---: | ---: |
| PRESENT | 97 | 327 | 311 | 0 |
| PRINCE | 106 | 300 | 284 | 0 |
| KLEIN | 106 | 311 | 295 | 0 |

Each hull has exactly 16 non-cutting facets: the coordinate bounds
`x_i >= 0` and `x_i <= 1`. They cannot cut any 0/1 impossible path.

> **Use the default report.** The thesis hull includes the `(0,0)` path.
> Omitting it with `report --skip-zero-path` changes the polytope; for
> PRESENT it produces 233 facets instead of 327.

> For cut statistics, the input must contain both sets: the TXT report, or a
> CSV produced with `differentials --kind all`. If only one set is present,
> the hull is still computed, but `cuts` will be zero because there is no
> test set.

Hull enumeration is intended for small S-boxes (the thesis's 4-bit S-boxes).
Qhull and the exact facet reconstruction grow quickly with the dimension
`2n` and the number of points.

### 3.8 `active-sboxes`

Build and solve the MILP model of a bit-permutation SPN. The model minimizes
the number of active S-boxes over the requested rounds and returns a
characteristic attaining the result.

```powershell
# PRESENT-10, with a 5-round decomposition that proves optimality
python -m milpcrypt active-sboxes `
  --preset present `
  --rounds 10 `
  --window-size 5 `
  --lp results/present_r10.lp `
  --json results/present_r10.json `

# Build the LP model only (no solve)
python -m milpcrypt active-sboxes --preset present --rounds 10 `
  --window-size 5 --build-only --lp results/present_r10.lp

# Custom SPN: destination permutation[i] = output position of input bit i
python -m milpcrypt active-sboxes `
  --sbox c56b90ad3ef84712 `
  --permutation "0,16,32,48,1,17,33,49,..." `
  --rounds 10 `
  --window-size 5 `
  --lp results/custom.lp
```

Options:

| Option | Meaning |
| --- | --- |
| `--preset {present}` | Use the built-in PRESENT SPN |
| `--sbox SPEC` | Custom S-box (preset/hex/value list/file) |
| `--permutation SPEC` | Bit permutation as a file or comma/space list; required with `--sbox` |
| `--permutation-convention {destination,source}` | Table orientation (default: destination) |
| `--rounds N` | Number of S-box layers/rounds |
| `--sbox-inequalities {milp,greedy,extended,all}` | Reduction of the S-box cuts (default: `milp`) |
| `--sbox-extension-k {2,3}` | With `extended`: sum up to this many facets (default: 2) |
| `--sbox-targets {all,other}` | Impossible paths the cuts must remove; `other` is the thesis reduction (default: `all`) |
| `--sbox-inequality-file PATH` | Use your own S-box inequalities instead of the hull cuts |
| `--sbox-cuts-out PATH` | Write the S-box inequalities used by the model |
| `--window-size K` | Add lower bounds from a K-round submodel at every window |
| `--window-time-limit T` | Time limit for the window submodel (default: 600) |
| `--lp PATH` | Write the Gurobi LP model |
| `--json PATH` | Write model summary + solution JSON |
| `--time-limit T` | Main solve time limit; 0 means unlimited (default: 600) |
| `--mip-gap G` | Relative MIP gap target (default: 0) |
| `--threads N` | Gurobi thread limit |
| `--verbose` | Show the Gurobi log |
| `--build-only` | Build/write the model without solving |

#### PRESENT-10 result

With `--window-size 5`, the model proves:

```text
Minimum/best active S-boxes: 20
Status: OPTIMAL (gap 0.00%), best bound 20
Active S-boxes per round: 2, 2, 2, 2, 2, 2, 2, 2, 2, 2
```

The 5-round submodel has minimum 10. Every 5-round window therefore has at
least 10 active S-boxes; the two disjoint windows in 10 rounds give the
lower bound 20. The main MILP then finds a 20-box characteristic and closes
the proof quickly.

Without `--window-size`, the model still finds 20 for PRESENT-10, but may
need a much longer time to prove optimality. The solution report includes
the status, gap, and best bound, so a time-limited result is clearly marked.

#### S-box cut sets

The `milp` selection reproduces the thesis's Sasaki reduction counts:

| S-box | Hull facets | Cutting facets | `milp` (Sasaki) | `greedy` |
| --- | ---: | ---: | ---: | ---: |
| PRESENT | 327 | 311 | **21** | 24 |
| PRINCE | 300 | 284 | **22** | 27 |
| PRINCE inverse | 300 | 284 | **22** | 27 |
| KLEIN | 311 | 295 | **21** | 23 |

- `milp` (default): Sasaki-style set cover; every impossible S-box path is
  still cut.
- `greedy`: greedy set cover; counts can differ from the thesis because of
  tie-breaking.
- `extended`: Boura and Coggia's extended reduction (see below).
- `all`: all cutting facets (311 for PRESENT).

All of them are exact for binary S-box differences; they trade model size
against LP strength.

#### Extended reduction (`--sbox-inequalities extended`)

Boura and Coggia observed that the hull facets are not the only useful
inequalities. For every possible path `p`, take the facets that are *tight*
at `p` (`p` lies on their hyperplanes) and add up to `k` of them. A sum of
valid inequalities is valid, and sums of facets meeting at a possible path
can cut groups of impossible paths that no single facet cuts together. The
extended candidate set is then reduced by the same MILP set cover as `milp`.

`--sbox-extension-k` chooses `k` (2 or 3; sums of 2 .. k facets are
generated). Internally only one candidate per *maximal* elimination set is
kept, which does not change the optimum and keeps the set cover small.

| S-box | Hull facets | Cutting facets | `greedy` | `milp` (Sasaki) | `extended` k=2 (Boura–Coggia) | `extended` k=3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| PRESENT | 327 | 311 | 24 | 21 | **17** | 17 |
| PRINCE | 300 | 284 | 27 | 22 | **19** | 18 |
| PRINCE inverse | 300 | 284 | 27 | 22 | **19** | 18 |
| KLEIN | 311 | 295 | 23 | 21 | **19** | 19 |

The k=2 column reproduces the "Extended Red. with MILP" column of the
thesis's Table 2.5. k=2 takes about a second per S-box; k=3 takes several
seconds and only improves PRINCE here.

#### Thesis reduction (`--sbox-targets other`)

Every S-box in the model always gets three structural constraints:

- the two **zero-I/O constraints** of Sun et al.,
  `n·Σx − Σy ≥ 0` and `n·Σy − Σx ≥ 0`, which remove the impossible paths
  with a zero input or a zero output difference;
- the **differential-branch-number (DBN) constraint**
  `Σx + Σy ≥ B·A` with `x_i ≤ A`, `y_i ≤ A`, which removes the impossible
  paths whose weight is below the branch number `B`.

With `--sbox-targets all` (the default) the cutting-off inequalities are
reduced against all impossible paths, as in Sun et al. and Sasaki et al.
With `--sbox-targets other` the thesis method is used: the zero-I/O and
low-weight paths are dropped from the target set because the structural
constraints already remove them, and the hull facets are reduced against
the remaining "other" paths only.

| S-box | Impossible | zero-I/O | weight < B | other (targets) | Cutting facets | `greedy` | `milp` | `extended` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| PRESENT | 159 | 30 | 16 | 113 | 297 | 24 | 18 | **15** |
| PRINCE | 150 | 30 | 0 | 120 | 276 | 26 | 22 | **18** |
| PRINCE inverse | 150 | 30 | 0 | 120 | 276 | 24 | 22 | **18** |
| KLEIN | 150 | 30 | 0 | 120 | 287 | 21 | 20 | **18** |

The `extended` column (`--sbox-inequalities extended --sbox-targets other`,
k=2) gives **15 / 18 / 18 / 18**: the counts the thesis reports for its own
method, which combines Boura and Coggia's extension with this filter.

The model stays exact: every impossible path is excluded either by a
structural constraint or by a selected inequality (this is checked by the
test suite on a one-S-box model). PRESENT-10 with `--sbox-targets other`
has 5618 constraints (`milp`) or 5138 (`extended`) instead of 6098 and still
proves 20.

#### Your own S-box inequalities (`--sbox-inequality-file`)

`--sbox-inequality-file PATH` replaces the convex-hull cuts with the
inequalities in `PATH` (see [section 6.7](#67-s-box-inequality-file) for the
format). The zero-I/O and DBN constraints are still added. The file is
checked against the S-box:

- an inequality that is violated by a **possible** path is an error, because
  it would remove valid characteristics;
- impossible paths that neither the file nor the structural constraints cut
  are counted in the model summary (`WARNING ... not cut`). The model is
  then a relaxation: its optimum is a lower bound. If the returned
  characteristic uses an impossible S-box transition this is reported; if it
  uses only possible transitions the optimum is still exact.

`--sbox-cuts-out PATH` writes the inequalities a model uses, in the same
format, so a reduced set can be saved, edited and fed back.

#### LP and characteristic output

`--lp` writes the Gurobi LP model, including state/S-box/active variables,
the bit-permutation equalities, and the selected cutting-off inequalities.

`--json` writes both the model summary and the solution. The solution
contains per-round state differences, active S-box indices, S-box
input/output differences, and plaintext/ciphertext differences. Without
`--json`, the same characteristic is printed in text form.

#### Bit and S-box numbering

Bits and S-boxes are numbered as in the PRESENT specification: bit 0 is the
least significant bit of the state, and S-box `j` covers bits
`j*n .. j*n+n-1`, so **S0 is the least significant (rightmost) hex digit**
and S15 the leftmost one for PRESENT. The state `0x0000000000004004`
therefore activates S0 and S3.

The same numbering applies to `--permutation` (`permutation[i]` is the
destination of bit `i`; for PRESENT `P(i) = 16*i mod 63`), to the LP
variables `x_r_i` / `y_r_i` / `a_r_j`, to the `active` and `paths` lines of
the text output, and to the 3D editor. Bit vectors in the JSON output are
indexed by bit number (`state_in[i]` is bit `i`, LSB first), while the
`*_hex` strings are ordinary hexadecimal numbers (most significant digit
first).

> Only PRESENT has a built-in preset at the moment. Custom SPNs with an
> arbitrary bit permutation are supported. PRINCE and KLEIN have
> non-bit-permutation linear layers and are future work.

### 3.9 `sbox-cuts`

Compute and reduce the S-box cutting-off inequalities without building a
cipher model, or check a file of your own inequalities:

```powershell
# Thesis reduction (default): targets = "other" impossible paths, MILP set cover
python -m milpcrypt sbox-cuts present

# Classic reduction against all impossible paths
python -m milpcrypt sbox-cuts present --targets all

# Choose the reduction: milp (default), greedy, or Boura-Coggia's extended
python -m milpcrypt sbox-cuts present --selection greedy
python -m milpcrypt sbox-cuts present --selection extended            # 15
python -m milpcrypt sbox-cuts present --selection extended --targets all   # 17
python -m milpcrypt sbox-cuts prince --selection extended --targets all --extension-k 3

# Save the reduced set (text is reusable as --sbox-inequality-file / --file)
python -m milpcrypt sbox-cuts klein -o results/klein_cuts.txt --json results/klein_cuts.json

# Check your own inequalities against an S-box
python -m milpcrypt sbox-cuts present --file my_cuts.txt
```

| Option | Meaning |
| --- | --- |
| `--targets {other,all}` | Impossible paths to cut (default: `other`, the thesis method) |
| `--selection {milp,greedy,extended,all}` | Reduction of the cutting facets (default: `milp`) |
| `--extension-k {2,3}` | With `extended`: sum up to this many facets (default: 2) |
| `--file PATH` | Check your own inequality file instead of computing hull cuts |
| `--output PATH`, `-o` | Write the inequalities as text |
| `--json PATH` | Write inequalities and statistics as JSON |

```text
S-box inequality set
====================
S-box                     : PRESENT (C56B90AD3EF84712), 4-bit
Source                    : convex hull of the possible paths
Branch number             : 3
Impossible paths          : 159
  zero-I/O (Sun et al.)   : 30
  weight < branch number  : 16
  other                   : 113
Targets                   : other only (zero-I/O and low-weight paths dropped) -> 113 paths
Hull facets               : 327
Facets cutting a target   : 297
Reduction                 : milp
Selected inequalities     : 18
Impossible paths NOT cut  : 0 (exact with the zero-I/O and branch-number constraints)

Inequalities (x0..x3 input bits, y0..y3 output bits, MSB first):
    1: -2 x0 - 2 x1 + x2 - x3 - 2 y0 - y1 + y2 >= -6
    ...
```

`Impossible paths NOT cut` counts the impossible paths removed neither by
the listed inequalities nor by the zero-I/O / DBN constraints; it is 0 for
every hull-based set.

### 3.10 `solve-lp`

Solve a complete model of your own with Gurobi. The file is solved exactly
as written; LP and MPS formats (optionally `.gz`/`.bz2` compressed) are
accepted.

```powershell
python -m milpcrypt solve-lp my_model.lp
python -m milpcrypt solve-lp my_model.lp --time-limit 300 --json results/my.json --sol results/my.sol
```

| Option | Meaning |
| --- | --- |
| `--time-limit T` | Time limit in seconds; 0 means unlimited (default: 600) |
| `--mip-gap G` | Relative MIP gap target (default: 0) |
| `--threads N` | Gurobi thread limit |
| `--verbose` | Show the Gurobi log |
| `--limit N` | Nonzero variables to print; 0 means all (default: 60) |
| `--json PATH` | Write status, objective and all variable values as JSON |
| `--sol PATH` | Write every variable value as a Gurobi-style `.sol` file |

The command prints the model size, status, objective, bound, gap and the
nonzero variables, and exits with status 1 when no feasible solution exists.
A convenient starting point is a model exported with `active-sboxes --lp`:
its S-box constraints are named `zeroio_in_r_j`, `zeroio_out_r_j`, `dbn_r_j`
and `cut_r_j_k` (round `r`, S-box `j`), so they are easy to find and replace.
If the variable names `x_r_i`, `y_r_i` and `a_r_j` are kept, the solution is
also printed as a round-by-round characteristic.

### 3.11 `ui`

Launch the local graphical interface:

```powershell
python -m milpcrypt ui
# or simply double-click start_ui.bat in the repository root
```

The UI is served on `127.0.0.1` and opens in the default browser. Use
`--port` if the default 8501 is occupied:

```powershell
python -m milpcrypt ui --port 8502
```

Tabs:

- **S-box** — preset/custom S-box, DDT, counts, downloads
- **Differentials** — browse/filter paths and export CSV/JSON
- **Convex hull** — upload a differential TXT/CSV and compute facets
- **Active S-boxes (Gurobi)** — the tab that runs the Gurobi MILP solver: **Solve with Gurobi** builds the model and finds the minimum number of active S-boxes with a characteristic attaining it; **Build model only (LP file)** builds it without solving so the LP file can be downloaded. The buttons are disabled with an explanation when `gurobipy` is missing. Details below
- **3D editor** — input-difference-driven characteristic with a DDT output combobox per active S-box and total probability
- **Thesis checks** — run the count/DDT consistency checks
- **Tests** — run `pytest` inside the app
- **Help** — in-app guide

The **Active S-boxes (Gurobi)** tab first asks what to solve:

- **A cipher model built here** has three steps.
  1. *Cipher*: the PRESENT preset or a custom S-box and bit permutation, and
     the number of rounds.
  2. *S-box inequalities*: choose where the cutting-off inequalities come
     from — **Convex hull** (every impossible path is cut), **Thesis
     method** (the zero-I/O and branch-number impossibles are dropped and
     the hull facets are reduced against the rest), or **My own S-box
     inequalities** (upload a file or paste text). For the two hull-based
     sources, **How to reduce the inequalities?** offers **MILP**,
     **Greedy**, **Extended reduction** (Boura & Coggia, with k = 2 or 3)
     and **No reduction**. **Compute / reduce the
     S-box inequalities** shows the resulting set with the impossible-path
     counts and offers it as a TXT/JSON download; the TXT can be edited and
     uploaded again as your own file. The zero-I/O and DBN constraints are
     always part of the model.
  3. *Build and solve*: **Solve with Gurobi** or **Build model only (LP
     file)**. The model summary, the inequalities used, the LP download and
     the solution appear below. With incomplete custom inequalities the
     result is marked as a lower bound when the characteristic uses an
     impossible S-box transition.
- **My own LP file** uploads an LP/MPS model and solves it as written
  (objective, status, bound, nonzero variables, JSON/`.sol` downloads). A
  model downloaded from the first mode can be edited and solved here.

The **3D editor** tab works as follows:

- Enter the **round-1 S-box input difference**, one hex nibble per S-box
  (`0`-`F`). This is the only editable difference.
- Every active S-box gets its own **combobox** listing the possible output
  differences from its DDT, with `count` and `p = count / 2^n`.
- Choose one output difference per active S-box. When **all** active S-boxes
  in a round have a selection, the chosen outputs are permuted and the next
  round's active S-boxes/comboboxes appear. Intermediate differences are
  read-only and are never typed in manually.
- The 3D model shows **Δin above** and the selected **Δout below** each
  active cube (`Δout=?` while pending). The matching combobox is in the
  selection panel.
- R1 is at the **top**; later rounds go downward. The final Ciphertext row
  appears only when all rounds are complete.
- S-boxes are **large, opaque, matte cubes with equal edge lengths**; every
  4-bit S-box has four bit wires starting at distinct positions on its lower
  face. Inactive wires are thin grey; active wires are thick red.
- The total characteristic probability is

  ```text
  P = Π (DDT[Δin][Δout] / 2^n)
  ```

  over all selected S-box paths. A partial probability is shown until every
  round is selected.
- Rotate with the mouse, scroll to zoom, hover a cube for details, and
  download the interactive 3D HTML or characteristic JSON.

> S-box input/output differences are **not unique**. The combobox shows the
> actual DDT possibilities; the trail and probability change with your
> choices.

Every long action has a spinner; results are downloadable. The launcher
`start_ui.bat` installs the UI dependencies on first use if Streamlit is
missing.

---

## 4. Common workflows

### 4.1 Analyze a built-in S-box

```powershell
python -m milpcrypt info present
python -m milpcrypt ddt present
python -m milpcrypt differentials present --kind impossible --class other --limit 20
```

### 4.2 Analyze a custom S-box

Create a text file containing either a hex nibble string or a comma-separated
value list:

```text
12,5,6,11,9,0,10,13,3,14,15,8,4,7,1,2
```

Then:

```powershell
python -m milpcrypt info .\my_sbox.txt
python -m milpcrypt differentials .\my_sbox.txt --kind impossible --class other
```

You can also pass the specification inline:

```powershell
python -m milpcrypt info "c56b90ad3ef84712"
```

### 4.3 Export the reduced impossible set for MILP work

The thesis models only need cutting-off inequalities for the `other` class:

```powershell
python -m milpcrypt differentials present --kind impossible --class other `
  --csv results/present_other_impossible.csv `
  --json results/present_other_impossible.json
```

The CSV contains one row per path with binary/hex differences, Hamming
weights, DDT count, possibility flag, and class. The JSON additionally
contains the S-box metadata and its summary.

### 4.4 Export a DDT

```powershell
python -m milpcrypt ddt present --csv results/present_ddt.csv
```

The CSV has a `delta_in` header column followed by output differences
`0..15`; each subsequent row is one input difference.

### 4.5 Script against the JSON output

```powershell
python -m milpcrypt info klein --json > results/klein_info.json
python -m milpcrypt differentials prince --kind impossible --json results/prince_impossible.json
```

Read it with Python:

```python
import json

with open("results/prince_impossible.json", encoding="utf-8") as handle:
    data = json.load(handle)

print(data["sbox"]["name"])
print(data["count"])
for path in data["differentials"][:5]:
    print(path["delta_in_hex"], path["delta_out_hex"], path["class"])
```

> On Windows PowerShell, prefer the CLI `--json PATH` option over shell
> redirection (`>`) to avoid encoding surprises. Both work, but `--json`
> writes UTF-8 explicitly.

### 4.6 Validate the thesis data

```powershell
python -m milpcrypt thesis-check
python scripts\validate_thesis.py
```

The script exits `1` on any failed check and is suitable for CI.

### 4.7 Write the bit-vector Possibles/Impossibles report

```powershell
python -m milpcrypt report present --output results/present_differentials.txt
```

This writes the bit-vector report for inspecting the complete possible and
impossible sets. To omit the trivial `(0,0)` path:

```powershell
python -m milpcrypt report present -o results/present_nonzero.txt --skip-zero-path
```

The same operation is available from Python:

```python
from milpcrypt import get_preset, write_differential_report

write_differential_report(
    "results/present_differentials.txt", get_preset("present")
)
```

### 4.8 Compute the convex hull of the possible paths

```powershell
python -m milpcrypt hull results/present_differentials.txt `
  -o results/present_hull.txt `
  --json results/present_hull.json `
  --csv results/present_hull.csv
```

The text report lists the summary and all facet inequalities; the JSON keeps
the full cut incidence data, and the CSV has one row per facet. See
[section 3.7](#37-hull) for options and verified counts.

The same result can be produced from Python:

```python
from milpcrypt.hull import compute_convex_hull_from_file

result = compute_convex_hull_from_file(
    "results/present_differentials.txt",
    set_kind="possibles",
)

print(result.num_inequalities)          # 327
print(result.num_cutting_inequalities)  # 311
```

### 4.9 Build/solve the active-S-box model

```powershell
python -m milpcrypt active-sboxes --preset present --rounds 10 `
  --window-size 5 `
  --lp results/present_r10.lp `
  --json results/present_r10.json
```

For a custom bit-permutation SPN:

```powershell
python -m milpcrypt active-sboxes `
  --sbox c56b90ad3ef84712 `
  --permutation "0,16,32,48,1,17,33,49,..." `
  --rounds 10 `
  --window-size 5 `
  --lp results/custom.lp
```

`--window-size 5` adds a 5-round lower bound at every sliding window and is
what makes the PRESENT-10 proof fast. See [section 3.8](#38-active-sboxes)
for the full option list. The LP file can be inspected without solving with
`--build-only`.

### 4.10 Use the graphical UI

```powershell
python -m milpcrypt ui
```

Or double-click `start_ui.bat`. Use the sidebar to choose a preset/custom
S-box, then work through the tabs. All generated reports, hull facets, LP
models, solution JSON files, propagated-characteristic JSON, and the
interactive 3D HTML have download buttons, so no terminal redirection is
needed. In the 3D editor, enter only the round-1 input difference, then pick
one DDT output difference from the combobox of every active S-box; completing
a round generates the next one. The cubes, Δin/Δout labels, red wires,
intermediate differences, and total characteristic probability update
automatically. The UI is local to `127.0.0.1`.

The input row and the 3D model use the PRESENT numbering described in
[section 3.8](#bit-and-s-box-numbering): the columns run from S15 on the
left to S0 on the right, like the printed hex state. For example, the
4-round iterative PRESENT differential of Wang (2008, Table 5) starts from
`x0 = 4, x3 = 4`: type `4` in columns **S0** and **S3**, choose Δout `0x5`
for both, and round 2 shows S0 and S8 active with Δin `0x9`.

---

## 5. Python API

### 5.1 Imports

```python
from milpcrypt import (
    Differential,
    ImpossibleClass,
    SBox,
    SBoxSummary,
    get_preset,
    list_presets,
    resolve_sbox,
    write_differential_report,
)
from milpcrypt.report import (
    format_summary,
    format_ddt,
    format_differentials,
    write_ddt_csv,
    write_differential_report,
    write_differentials_csv,
    write_differentials_json,
)
```

### 5.2 Creating an S-box

```python
from milpcrypt import SBox, get_preset

present = get_preset("present")
custom_hex = SBox("c56b90ad3ef84712", name="my-cipher")
custom_values = SBox(
    [0xC, 0x5, 0x6, 0xB, 0x9, 0x0, 0xA, 0xD,
     0x3, 0xE, 0xF, 0x8, 0x4, 0x7, 0x1, 0x2],
    name="my-cipher",
)
```

Both constructors accept a sequence of integers or a string in the formats
described in [S-box input formats](#21-s-box-input-formats). `SBox.from_hex`
and `SBox.from_values` are convenience aliases.

### 5.3 Properties and methods

| Member | Description |
| --- | --- |
| `table` | Tuple of S-box values |
| `name` | Display name |
| `bits` | Input/output bit width |
| `size` | Number of values (`2**bits`) |
| `is_permutation` | Whether the table is bijective |
| `to_hex` | Uppercase hex representation |
| `ddt` / `difference_distribution_table` | The full DDT |
| `inverse()` | Inverse S-box (requires a permutation) |
| `difference_count(din, dout)` | DDT entry |
| `is_possible(din, dout)` | Whether the path has nonzero probability |
| `differential(din, dout)` | Build a `Differential` object |
| `possible_differentials(include_zero_path=True)` | Tuple of possible paths |
| `impossible_differentials()` | Tuple of impossible paths |
| `iter_all_differentials()` | Iterate over all `2^n × 2^n` paths |
| `differential_uniformity()` | Maximum DDT entry outside the zero-input row |
| `branch_number()` | S-box differential branch number |
| `classify_impossible(threshold=None)` | Partition impossible paths into classes |
| `summary()` | Aggregate `SBoxSummary` |
| `write_differential_report(path, include_zero_path=True)` | Write the bit-vector Possibles/Impossibles report |

Example:

```python
from milpcrypt import get_preset, ImpossibleClass

sbox = get_preset("present")

print(sbox.ddt[1])                    # DDT row for Δin = 1
print(sbox.differential_uniformity()) # 4
print(sbox.branch_number())           # 3

for path in sbox.impossible_differentials()[:5]:
    print(
        path.delta_in_hex,
        path.delta_out_hex,
        path.weight,
        path.count,
    )

classes = sbox.classify_impossible()
for category in ImpossibleClass:
    print(category.value, len(classes[category]))
```

### 5.4 `Differential` objects

Each path exposes:

| Member | Description |
| --- | --- |
| `delta_in`, `delta_out` | Integer differences |
| `count` | DDT count |
| `bits` | S-box bit width |
| `possible` | `count > 0` |
| `weight_in`, `weight_out`, `weight` | Hamming weights |
| `is_zero_path` | `delta_in == 0 and delta_out == 0` |
| `delta_in_hex`, `delta_out_hex` | Zero-padded hex strings |
| `delta_in_bin`, `delta_out_bin` | Zero-padded binary strings |
| `hex_width` | Hex width for the S-box size |

### 5.5 `SBoxSummary` fields

`summary()` returns a frozen dataclass with:

```text
name, bits, size, is_permutation,
differential_uniformity, branch_number,
possible, possible_nonzero, impossible,
zero_to_nonzero, nonzero_to_zero, low_weight, other
```

The last four sum to `impossible`.

### 5.6 Export functions

```python
from milpcrypt import get_preset, ImpossibleClass
from milpcrypt.report import (
    write_ddt_csv,
    write_differential_report,
    write_differentials_csv,
    write_differentials_json,
)

sbox = get_preset("present")
classes = sbox.classify_impossible()
other = classes[ImpossibleClass.OTHER]

write_ddt_csv("results/present_ddt.csv", sbox)
write_differential_report(
    "results/present_differentials.txt", sbox
)
write_differentials_csv(
    "results/present_other.csv", sbox, other, classes
)
write_differentials_json(
    "results/present_other.json",
    sbox,
    other,
    classes,
    kind="impossible:other",
)
```

You can also call the report writer as a method:

```python
sbox.write_differential_report(
    "results/present_differentials.txt"
)
```

All writer functions create parent directories and return the written
`Path`.

### 5.7 Resolving CLI-style specifications

```python
from milpcrypt import resolve_sbox

sbox = resolve_sbox("present")        # preset
sbox = resolve_sbox("c56b90ad3ef84712")  # inline hex
sbox = resolve_sbox("my_sbox.txt")    # file
```

`resolve_sbox` raises `ValueError` for an unknown preset or invalid table.

### 5.8 Convex hull from a differential file

The hull API lives in `milpcrypt.hull` and requires `numpy` and `scipy`
(installed by the `dev` or `hull` extra).

```python
from milpcrypt.hull import (
    compute_convex_hull,
    compute_convex_hull_from_file,
    read_differential_file,
    write_hull_report,
    write_hull_csv,
    write_hull_json,
)

# File-based API: reads the same TXT/CSV produced by the previous commands
data = read_differential_file(
    "results/present_differentials.txt"
)
print(data.bits)              # 4
print(len(data.possibles))    # 97
print(len(data.impossibles))  # 159

result = data.convex_hull(set_kind="possibles")

# Equivalent convenience function
result = compute_convex_hull_from_file(
    "results/present_differentials.txt",
    set_kind="possibles",
)

# Raw-vector API (first n bits input, next n bits output)
# hull_points and impossible_points are sequences of 0/1 vectors of length 2n
result = compute_convex_hull(
    hull_points,
    test_points=impossible_points,
    bits=4,
)

write_hull_report("results/present_hull.txt", result)
write_hull_json("results/present_hull.json", result)
write_hull_csv("results/present_hull.csv", result)
```

`set_kind` is one of `"possibles"` (default), `"impossibles"`, or `"all"`.
For the thesis workflow, `"possibles"` is the relevant choice; the
impossible paths are then used as the test set for cut statistics.

`ConvexHullResult` fields and properties:

| Member | Meaning |
| --- | --- |
| `bits` | S-box bit width `n` |
| `dimension` | `2n` |
| `hull_points` / `test_points` | Input bit vectors used for the hull and the cut tests |
| `num_points` / `num_test_points` | Counts |
| `raw_facet_count` | Qhull's triangulated facet count |
| `num_inequalities` | Unique merged facets |
| `num_cutting_inequalities` | Facets that cut at least one test point |
| `uncovered_test_point_indices` | Test points not cut by any facet (should be empty for the thesis sets) |
| `inequalities` | Tuple of `HullInequality` |

`HullInequality` fields/methods:

| Member | Meaning |
| --- | --- |
| `coefficients` | Integer coefficients `a0..a{2n-1}` |
| `constant` | Integer constant `b` |
| `evaluate(vector)` | Exact `a.x + b` value |
| `expression()` | Human-readable `a.x + b >= 0` |
| `eliminated` | Indices of test points with `a.x + b < 0` |
| `num_eliminated` | Length of `eliminated` |

The inequality orientation is always `a.x + b >= 0` for hull points.

### 5.9 Active-S-box SPN model

The model API lives in `milpcrypt.spn` and requires `gurobipy` plus `scipy`.

```python
from milpcrypt.spn import SPN, SPNModel, parse_permutation

# PRESENT preset
spn = SPN.present(rounds=10)
model = SPNModel(spn, window_size=5)   # 5-round decomposition proof

model.to_lp("results/present_r10.lp")
solution = model.solve(time_limit=60)

print(solution.format_text())
print(solution.num_active_sboxes)       # 20
print(solution.is_optimal)              # True
solution.write_json("results/present_r10.json")
```

Custom SPN:

```python
from milpcrypt import SBox
from milpcrypt.spn import SPN, SPNModel

sbox = SBox("c56b90ad3ef84712", name="my-sbox")
permutation = tuple(parse_permutation("0,16,32,48,..."))
spn = SPN(
    name="my-spn",
    sbox=sbox,
    permutation=permutation,   # destination: input i -> output permutation[i]
    rounds=10,
)
model = SPNModel(spn, sbox_inequalities="milp", window_size=5)
```

S-box inequality sets, the thesis reduction, and your own inequalities:

```python
from milpcrypt import get_preset
from milpcrypt.spn import (
    SPN, SPNModel, build_sbox_cut_set, custom_sbox_cut_set,
    impossible_paths_in,
)

sbox = get_preset("present")

# Thesis reduction: drop zero-I/O and low-weight impossibles, then reduce
cuts = build_sbox_cut_set(sbox, selection="milp", targets="other")
print(cuts.num_selected)          # 18

# Boura-Coggia extended reduction, alone and with the thesis filter
print(build_sbox_cut_set(sbox, selection="extended").num_selected)   # 17
cuts = build_sbox_cut_set(
    sbox, selection="extended", targets="other", extension_k=2
)
print(cuts.num_selected)          # 15
print(cuts.format_stats())
cuts.write("results/present_cuts.txt")

model = SPNModel(SPN.present(10), sbox_targets="other", window_size=5)
solution = model.solve(time_limit=60)   # 20 active S-boxes

# Your own inequalities: a file path, text, or (coefficients, constant) pairs
mine = custom_sbox_cut_set(sbox, "results/present_cuts.txt")
print(mine.uncovered)             # impossible (Δin, Δout) paths left uncut
model = SPNModel(SPN.present(10), sbox_inequalities=mine, window_size=5)
solution = model.solve(time_limit=60)
print(impossible_paths_in(solution, sbox))   # () for a valid characteristic
```

Solve a model file of your own:

```python
from milpcrypt.lpsolve import solve_lp_file

result = solve_lp_file("my_model.lp", time_limit=300)
print(result.status, result.objective)
print(result.nonzero_variables[:5])
print(result.format_text())
result.write_json("results/my_model.json")
```

If your table is source-oriented (`table[output] = input`), use:

```python
spn = SPN.from_source_permutation(
    "my-spn", sbox, source_permutation, rounds=10
)
```

`SPN` members:

| Member | Meaning |
| --- | --- |
| `name` | Cipher label |
| `sbox` | `SBox` instance |
| `permutation` | Destination bit permutation (bit 0 = least significant bit of the state) |
| `rounds` | Number of S-box layers |
| `bits` / `block_bits` | S-box width / block width |
| `num_sboxes` | S-boxes per round |
| `permute_last_round` | Whether to apply the final bit permutation |

`SPNModel` members:

| Member | Meaning |
| --- | --- |
| `SPNModel(spn, sbox_inequalities="milp", sbox_targets="all", sbox_extension_k=2, window_size=None)` | Build the model |
| `sbox_cuts` | The `SBoxCutSet` used by the model |
| `summary()` | Model summary (cuts, window bound, vars, constraints, build time) |
| `to_lp(path)` | Write the Gurobi LP model |
| `solve(time_limit=600, mip_gap=0, output=False, threads=None)` | Solve and return `SPNSolution` |

`sbox_inequalities` is `milp` (Sasaki-style set cover), `greedy`,
`extended` (Boura–Coggia extension followed by the set cover; `k` from
`sbox_extension_k`), `all`, or a ready `SBoxCutSet` (for example from
`custom_sbox_cut_set`). `sbox_targets` is `all` or `other` (thesis
reduction) and applies to the named selections. `window_size=K` solves a K-round submodel and adds
sliding-window lower bounds.

`SBoxCutSet` members (returned by `build_sbox_cut_set(sbox, selection=,
targets=, extension_k=)` and `custom_sbox_cut_set(sbox, inequalities)`):

| Member | Meaning |
| --- | --- |
| `inequalities` | Selected `HullInequality` objects (`coefficients . (x, y) + constant >= 0`, bits MSB first) |
| `selection`, `targets` | `milp`/`greedy`/`extended`/`all`/`custom` and `all`/`other`/`custom` |
| `extension_k`, `num_extension_sets`, `num_candidates` | Extended reduction: `k`, new elimination sets found by the sums, candidates given to the set cover |
| `num_selected`, `total_cutting_facets`, `total_hull_facets` | Set sizes |
| `num_impossibles`, `num_zero_io_impossibles`, `num_low_weight_impossibles`, `num_other_impossibles`, `num_target_impossibles` | Impossible-path counts by class |
| `uncovered`, `is_exact` | Impossible `(Δin, Δout)` paths left uncut; exactness flag |
| `expressions()`, `format_stats()`, `format_text()`, `write(path)`, `to_dict()` | Text/JSON output |

`impossible_paths_in(solution, sbox)` lists the impossible S-box transitions
a characteristic uses as `(round, S-box, Δin, Δout)`; it is empty unless the
model was built from incomplete custom inequalities.

`milpcrypt.lpsolve.solve_lp_file(path, time_limit=600, mip_gap=0,
threads=None, output=False)` and `solve_lp_bytes(data, filename, ...)`
return an `LPSolveResult` with `status`, `is_optimal`, `has_solution`,
`sense`, `objective`, `best_bound`, `mip_gap`, `solve_time`, the model size,
`variables` / `nonzero_variables`, the recognised `rounds`, and
`format_text()`, `format_sol()`, `to_dict()`, `write_json()`, `write_sol()`.

`SPNSolution` members:

| Member | Meaning |
| --- | --- |
| `num_active_sboxes` | Minimum/best objective |
| `active_per_round` | Active count per round |
| `permutation` | Destination bit permutation used by the model |
| `plaintext_difference` / `ciphertext_difference` | Bit vectors, indexed by bit number (LSB first) |
| `round_data` | Per-round `RoundCharacteristic` entries |
| `status`, `is_optimal`, `mip_gap`, `best_bound`, `solve_time` | Solver status |
| `format_text()` / `write_json(path)` | Human-readable / JSON output |

Each `RoundCharacteristic` contains `state_in`, `state_out`, `next_state`,
`active_sboxes`, all `sbox_paths` as `(Δin, Δout)` pairs, and the active
count. S-box `j` is the nibble at bits `j*n .. j*n+n-1`, so S-box 0 is the
least significant one. See [section 6.6](#66-spn-model-and-solution-output).

---

## 6. File formats

### 6.1 DDT CSV

Header:

```text
delta_in,0,1,2,3,...,15
```

Each following row starts with the input difference and contains the 16
output-difference counts (or `2^n` entries for a larger S-box).

### 6.2 Differential-path CSV

Columns:

```text
delta_in,delta_in_hex,delta_in_bin,wt_in,
delta_out,delta_out_hex,delta_out_bin,wt_out,wt_total,
count,possible,class
```

- `possible` is `1` for possible paths and `0` for impossible paths.
- `class` is filled only when the caller supplies a classification mapping
  (the CLI does this for `--kind impossible`); it is empty otherwise.

### 6.3 Differential-path JSON

Top-level shape:

```json
{
  "sbox": {
    "name": "PRESENT",
    "bits": 4,
    "hex": "C56B90AD3EF84712",
    "table": [12, 5, 6, 11]
  },
  "summary": {
    "possible": 97,
    "impossible": 159,
    "other": 113
  },
  "kind": "impossible:other",
  "count": 113,
  "differentials": [
    {
      "delta_in": 1,
      "delta_in_hex": "1",
      "delta_in_bin": "0001",
      "wt_in": 1,
      "delta_out": 5,
      "delta_out_hex": "5",
      "delta_out_bin": "0101",
      "wt_out": 2,
      "wt_total": 3,
      "count": 0,
      "possible": false,
      "class": "other"
    }
  ]
}
```

The `summary` object contains every `SBoxSummary` field, not just the
abbreviated fields shown above.

### 6.4 Bit-vector Possibles/Impossibles report

`report` (and `write_differential_report`) writes a plain UTF-8 text file:

```text
Possibles:

(0,0,0,0,0,0,0,0)
(0,0,0,1,0,0,1,1)
...

Impossibles:

(0,0,0,0,0,0,0,1)
(0,0,0,0,0,0,1,0)
...
```

Line format:

```text
(<Δin bits>,<Δout bits>)
```

For an `n`-bit S-box, each line contains exactly `2n` bits. The first `n`
bits are the input difference and the next `n` bits are the output
difference. Example for a 4-bit S-box:
`(0,0,0,1,0,0,1,1)` = `Δin = 0001`, `Δout = 0011`.

The possible section includes `(0,0)` by default; use
`include_zero_path=False` in Python or `--skip-zero-path` on the CLI to
omit it.

### 6.5 Hull outputs

The text hull report contains the summary followed by one line per facet:

```text
#1: a=(-4, 1, 1, 2, 3, 2, 3, 1), b=0, cuts=18
```

Each line means:

```text
a0*x0 + ... + a{2n-1}*x{2n-1} + b >= 0
```

The facet CSV header is:

```text
facet_id,a0,...,a{2n-1},constant,num_cuts,cut_indices
```

`cut_indices` is a semicolon-separated list of indices into the deduplicated
test-point set (the `test_points` array in JSON). Those are the test points
with `a.x + b < 0`.

The hull JSON contains:

- source path, selected set, `bits`, `dimension`
- hull/test point counts
- `raw_facet_count` (Qhull triangulated facets)
- `num_inequalities` and `num_cutting_inequalities`
- `uncovered_test_point_indices`
- `test_points` (so cut indices are self-contained)
- `inequalities` with coefficients, constant, cut indices, and a readable
  `expression`

All hull coefficients are exact integers, normalized by their common gcd.

### 6.6 SPN model and solution output

`--lp` writes a standard Gurobi LP file containing:

- binary state bits `x_r_i` for each round boundary
- binary S-box output bits `y_r_i`
- active-S-box bits `a_r_j`
- permutation equalities `x_{r+1}[P(i)] = y_r_i`
- active/output linkage and zero/branch-number constraints
- the selected exact S-box cutting-off inequalities
- optional sliding-window lower bounds
- the active-S-box objective

`--json` writes a combined document:

```json
{
  "model": {
    "spn_name": "PRESENT",
    "rounds": 10,
    "bits": 4,
    "block_bits": 64,
    "num_sboxes": 16,
    "sbox_selection": "milp",
    "sbox_selected_facets": 21,
    "window_size": 5,
    "window_lower_bound": 10,
    "window_constraints": 6,
    "num_vars": 1504,
    "num_constrs": 6098,
    "build_time": 4.9
  },
  "solution": {
    "num_active_sboxes": 20,
    "active_per_round": [2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
    "plaintext_hex": "0003300000000000",
    "ciphertext_hex": "1000000000801080",
    "status": "OPTIMAL",
    "is_optimal": true,
    "mip_gap": 0.0,
    "best_bound": 20.0,
    "solve_time": 0.5,
    "round_data": [
      {
        "round": 1,
        "state_in_hex": "0003300000000000",
        "state_out_hex": "0004400000000000",
        "next_state_hex": "0000180000000000",
        "active_sboxes": [11, 12],
        "active_count": 2,
        "sbox_paths": [[3, 4]]
      }
    ]
  }
}
```

The actual `round_data` contains all 16 S-box path pairs for every round;
only a shortened example is shown here. `sbox_paths[j] = [Δin, Δout]` for
S-box `j`, where S-box 0 is the least significant (rightmost) hex digit: in
the example the digits `33` of `0003300000000000` are S-boxes 12 and 11.
The solution also includes the destination `permutation`, which
the 3D editor uses to draw the inter-round links.

If the time limit is reached, `status` is `TIME_LIMIT`, `is_optimal` is
false, and `mip_gap` / `best_bound` describe the remaining proof gap.

### 6.7 S-box inequality file

Used by `active-sboxes --sbox-inequality-file`, `sbox-cuts --file` and the
UI; written by `sbox-cuts -o`, `active-sboxes --sbox-cuts-out` and the UI
download. An inequality is over the `2n` difference bits of an `n`-bit
S-box: `x0..x{n-1}` are the input difference bits and `y0..y{n-1}` the
output difference bits, **MSB first** (`x0` is the most significant input
bit), the variable order of the thesis and of the hull output.

```text
# milpcrypt S-box inequalities
# comment lines start with #, // or \
-x0 + x1 + x2 - x3 - y3 >= -2
x3 + y0 + y1 + y2 - y3 >= 0
c7: 2 x0 - y1 <= 3
```

Accepted forms:

- **Expressions**, one per line, with `>=` or `<=`, constants on either
  side, coefficients written `2 x0`, `2*x0` or `2x0`, and an optional
  `name:` label. `x4..x7` (for a 4-bit S-box) are accepted as aliases of
  `y0..y3`, matching the hull report. LP section keywords such as
  `Subject To`, `Binary` and `End` are skipped, so the constraint section
  of an LP file can be pasted as is.
- **Numeric rows** of `2n + 1` integers: the `2n` coefficients followed by
  the constant `c` of `a·v + c >= 0`.
- The **CSV or JSON written by `hull`**, or a JSON list of
  `[a0, ..., a{2n-1}, c]` rows.

Equalities and strict inequalities are not accepted. Each inequality must be
satisfied by every possible path of the S-box.

### 6.8 LP solution output

`solve-lp --json` writes `source`, `status`, `is_optimal`, `has_solution`,
`sense`, `objective`, `best_bound`, `mip_gap`, `solve_time`, the model size,
`variables` (name → value), `nonzero_variables`, and `rounds` when the
milpcrypt variable names are recognised. `--sol` writes one `name value`
line per variable after a `# Objective value = ...` comment.

---

## 7. Built-in presets

| Key | Name | S-box hex | Bits | Possible | Impossible | Branch | Zero→nonzero | Nonzero→zero | Low weight | Other |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `present` | PRESENT | `C56B90AD3EF84712` | 4 | 97 | 159 | 3 | 15 | 15 | 16 | 113 |
| `prince` | PRINCE | `BF32AC916780E5D4` | 4 | 106 | 150 | 2 | 15 | 15 | 0 | 120 |
| `prince-inverse` | PRINCE inverse | `B732FD89A6405EC1` | 4 | 106 | 150 | 2 | 15 | 15 | 0 | 120 |
| `klein` | KLEIN | `74A91FB0C3268ED5` | 4 | 106 | 150 | 2 | 15 | 15 | 0 | 120 |

All four are permutations with differential uniformity 4. The `possible`
column includes the `(0,0)` path.

To inspect a preset from Python:

```python
from milpcrypt import list_presets, get_preset

for preset in list_presets():
    print(preset.key, preset.name, preset.source)
```

---

## 8. Thesis validation

The reference numbers come from:

> Can Türesin, *On Measuring Security Bounds of Some Ciphers Using Mixed
> Integer Linear Programming (MILP) Approach*, METU, September 2021.

Run:

```powershell
python -m milpcrypt thesis-check
```

What is checked:

- possible and impossible path counts for each S-box,
- differential branch numbers,
- the number of paths left after removing zero/nonzero conflicts and
  low-weight impossibles,
- every DDT printed in the thesis against the DDT recomputed from the
  corresponding S-box.

Current result: **18 passed, 2 failed**. The two failures are both PRESENT:

- Table 3.2 row `Δ = 1` is printed as `{4,5,6,7,C,D,E,F}`, while the
  S-box in Table 3.1 gives `{3,7,9,D}`; 129 of 256 entries differ.
- Consequently, the “118 remaining impossibles” figure is not reproduced:
  the correct S-box gives `159 − 30 − 16 = 113`, and the printed table
  gives 115 when branch number 3 is imposed.

PRINCE, PRINCE inverse, and KLEIN match their printed DDTs exactly. See the
[README section](README.md#important-validation-finding-present-table-32)
for the full discussion.

`python scripts\validate_thesis.py` prints the same report and exits `1`
when any check fails.

---

## 9. Troubleshooting

### `milpcrypt` is not recognized

Use the module form:

```powershell
python -m milpcrypt ...
```

Or add the Python scripts directory to `PATH`. The script is usually under
`%LOCALAPPDATA%\Programs\Python\Python3xx\Scripts` or the path printed by
`python -m site --user-base`.

### `No module named milpcrypt`

Run the editable install from the repository root:

```powershell
python -m pip install -e ".[dev]"
```

### The DDT is too large for the terminal

`ddt` refuses DDTs above 5 bits by default. Export instead:

```powershell
python -m milpcrypt ddt my_sbox.txt --csv results/my_ddt.csv
```

### “S-box table length must be a power of two”

The number of values must be `2, 4, 8, 16, 32, ...`. A hex string is read
one digit per value, so `abc` is three values and is invalid. For an 8-bit
S-box, use a comma-separated list of 256 values.

### `--class` can only be used with `--kind impossible`

Remove `--class` or change the selection:

```powershell
python -m milpcrypt differentials present --kind impossible --class other
```

### PowerShell shows a red error after a successful command

Some native tools write progress to stderr; PowerShell may render that as an
error even when the command succeeded. Check `$LASTEXITCODE` or the produced
file. For exports, prefer `--csv`/`--json` over shell redirection.

### Gurobi is not available

`active-sboxes` requires `gurobipy` and a valid Gurobi license. Install the
full extra:

```powershell
python -m pip install -e ".[milp]"
```

The repository root contains `gbTest.py`, which prints the installed Gurobi
version:

```powershell
python gbTest.py
```

If Gurobi is installed but the model reports a license error, check the
license with `python gbTest.py` or run a tiny Gurobi model interactively.

### The active-S-box solve reaches the time limit

This is expected for a monolithic long-round model. The result still contains
the best characteristic found; `status`, `mip_gap`, and `best_bound` show
whether optimality was proven. Try:

- `--window-size K` to add sliding-window lower bounds (for PRESENT-10 use
  `--window-size 5`);
- `--sbox-inequalities milp` (the default, 21 PRESENT cuts);
- a larger `--time-limit` if you need a monolithic proof.

### The graphical UI does not start

Make sure Streamlit is installed:

```powershell
python -m pip install -e ".[ui]"
```

Then launch with `python -m milpcrypt ui` or double-click `start_ui.bat`.
If port 8501 is busy, use `python -m milpcrypt ui --port 8502`. The UI binds
to `127.0.0.1` only.

### Pushing to the public repository from another device

Anyone can clone `johnNash319/milpcrypt` without authentication. Only the
owner, `johnNash319`, can push to `main`; authenticate with that account
using a personal access token or Git Credential Manager/browser login.
`main` is protected against force-pushes and deletion.

---

## 10. Development and maintenance

### Run the tests

```powershell
python -m pytest
```

Current suite: 127 tests.

### Add a new S-box preset

1. Add an entry to `PRESETS` in `src/milpcrypt/presets.py`.
2. Add it to the preset-related tests if the counts are known.
3. Add a row to the preset table in [section 7](#7-built-in-presets).
4. Add a thesis claim to `CLAIMS`/`PRINTED_DDTS` in `src/milpcrypt/thesis.py`
   if it comes from the thesis and should be validated.
5. Run `python -m pytest` and `python -m milpcrypt presets`.

### Add a CLI command or option

1. Update `build_parser()` and add a handler in `src/milpcrypt/cli.py`.
2. Add a CLI test in `tests/test_cli.py`.
3. Document the command/option in [section 3](#3-command-line-reference).
4. Add a workflow example if it is a common task.
5. Update the README quick-start table if the command is user-facing.

### Change the public Python API

1. Update the implementation and tests.
2. Update the API tables/examples in [section 5](#5-python-api).
3. Check that the README examples still work.

### Change an export format

1. Update `src/milpcrypt/report.py`.
2. Update the format description in [section 6](#6-file-formats).
3. Add or update a round-trip test.

### Keeping this guide current

Treat `USAGE.md` as part of the definition of done. In the same commit as a
feature, check:

- [ ] `Last updated` date and version at the top are current.
- [ ] Command reference reflects every new/removed option.
- [ ] Examples still produce the shown output.
- [ ] Python API signatures and tables are current.
- [ ] Preset/count tables are current.
- [ ] File-format examples are current.
- [ ] Installation/dependency instructions are current.
- [ ] Roadmap status is current.
- [ ] Change log has a new entry.
- [ ] `python -m pytest` passes.
- [ ] `python -m milpcrypt --help` and the changed command’s `--help` work.

Then commit and push:

```powershell
git add .
git commit -m "Update usage guide for <feature>"
git push
```

---

## 11. Roadmap

Current milestone: **S-box extraction, exact hull, Sasaki-style cut reduction,
a generic bit-permutation SPN MILP model with PRESENT bounds, and a local UI**.

- [x] Arbitrary S-box input, DDT, possible/impossible paths
- [x] Differential branch number and thesis impossible-path classification
- [x] CSV/JSON export of all differential paths
- [x] Bit-vector text report of all possible and impossible differential paths
- [x] Exact integer convex hull of possible paths → inequality set `Hset`
- [x] Sasaki-style MILP set-cover reduction of S-box cuts
- [x] Automated thesis-table and count validation
- [x] Generic bit-permutation SPN MILP model with LP export
- [x] Active-S-box minimization and characteristic recovery
- [x] PRESENT 5-round = 10 and 10-round = 20 active S-boxes, proven
- [x] Local Streamlit UI with one-click launcher
- [x] Input-difference-driven 3D characteristic editor with per-S-box DDT output selection and total probability
- [x] Thesis-filtered reduction on the hull facets: zero-I/O and
      branch-number impossibles dropped, 18 / 22 / 22 / 20 inequalities
      (PRESENT / PRINCE / PRINCE inverse / KLEIN), verified exact
- [x] User-supplied S-box inequalities with validation, and solving
      user-supplied LP/MPS models
- [x] Boura–Coggia extended reduction (candidate inequalities from k-sums):
      17 / 19 / 19 / 19, and 15 / 18 / 18 / 18 together with the thesis
      filter, reproducing the thesis's counts on the correct DDTs
- [ ] PRINCE / KLEIN non-bit-permutation linear layers
- [ ] Linear (LAT-based) counterpart

When a roadmap item is implemented, move it to the completed list, document
the new commands/API here, and add a change-log entry.

---

## 12. Change log

| Date | Version | Change |
| --- | --- | --- |
| 2026-12-08 | 0.13.0 | Added Boura–Coggia's extended reduction as a third reduction choice next to `milp` and `greedy` (`--sbox-inequalities extended`, `sbox-cuts --selection extended`, `--sbox-extension-k` / `--extension-k`, and a reduction choice in the UI): 17 / 19 / 19 / 19 inequalities, and 15 / 18 / 18 / 18 with the thesis filter; test suite now 127 tests |
| 2026-12-08 | 0.12.0 | Added the thesis reduction (`--sbox-targets other`, `sbox-cuts`): hull facets reduced against the impossible paths left after dropping the zero-I/O and branch-number ones (PRESENT 21 → 18, KLEIN 21 → 20); user-supplied S-box inequalities (`--sbox-inequality-file`, validated against the S-box); `solve-lp` for user-supplied LP/MPS models; named S-box constraints in exported LP files; the Gurobi tab of the UI exposes all three; test suite now 113 tests |
| 2026-12-08 | 0.11.1 | Made the Gurobi solve step explicit in the UI: the tab is now "Active S-boxes (Gurobi)" with a short how-to, a primary **Solve with Gurobi** button, a missing-Gurobi notice, and a result banner; a window size that is not smaller than the round count is now skipped with a warning instead of failing the solve |
| 2026-12-08 | 0.11.0 | Switched bit and S-box numbering to the PRESENT convention (bit 0 = LSB, S0 = least significant nibble) in the MILP model, solver output, JSON bit vectors, and the 3D editor, so published characteristics can be entered as written; `start_ui.bat` now prefers a project `.venv`; test suite now 81 tests |
| 2026-12-02 | 0.10.0 | Replaced automatic output selection with per-active-S-box DDT comboboxes, round-by-round manual selection, Δin/Δout cube labels, and exact total characteristic probability |
| 2026-12-02 | 0.9.2 | Made S-box cubes fully opaque and matte (no transparency or specular reflection) so lower red cubes do not tint upper cubes |
| 2026-12-02 | 0.9.1 | Fixed cube aspect ratio (equal edges), made all inactive permutation wires thin grey by default, and clarified the four bit wires per 4-bit S-box |
| 2026-12-02 | 0.9.0 | Rebuilt the 3D editor around a single input difference with automatic S-box-output propagation, large cube S-boxes, white background, R1-at-top layout, and red bit wires originating from cube faces; test suite now 76 tests |
| 2026-12-02 | 0.8.0 | Replaced the 3D viewer with an editable row-per-round characteristic editor: edit S-box output differences, see active boxes and red permutation paths, and compute the ciphertext row automatically; test suite still 74 tests |
| 2026-12-02 | 0.7.0 | Added the interactive 3D differential-characteristic view to the UI, with active bit/S-box/structural connection modes and HTML export; test suite now 74 tests |
| 2026-12-02 | 0.6.0 | Added the local Streamlit UI (`milpcrypt ui`, `start_ui.bat`) with tabs for S-boxes, differentials, hulls, active-S-box models, thesis checks, and tests; test suite now 73 tests |
| 2026-12-02 | 0.5.0 | Added SPN MILP model constructor, Gurobi LP export, Sasaki-style set-cover cuts, active-S-box solve/characteristics, and 5-round window decomposition proving PRESENT-10 = 20; test suite now 72 tests |
| 2026-12-02 | 0.4.0 | Added exact integer convex-hull computation from differential CSV/TXT files, with text/CSV/JSON outputs and cut statistics; test suite now 61 tests |
| 2026-11-23 | 0.3.0 | Changed the report lines to `2n`-bit vectors (input bits followed by output bits) |
| 2026-11-23 | 0.2.0 | Added `report` CLI command and `write_differential_report` API for the Possibles/Impossibles text file; test suite now 49 tests |
| 2026-11-23 | 0.1.0 | Initial usage guide for S-box extraction, CLI, API, exports, and thesis validation |
