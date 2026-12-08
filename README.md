# milpcrypt

A small research toolkit for the thesis **“On Measuring Security Bounds of
Some Ciphers Using Mixed Integer Linear Programming (MILP) Approach”**
(Can Türesin, METU, September 2021).

> **Full command and API reference:** [`USAGE.md`](USAGE.md)
>
> **Repository access:** public read-only; only `johnNash319` can push to
> `main`. Force-pushes and branch deletion are disabled.

The end goal is a reproducible implementation of the thesis pipeline:

1. extract the possible/impossible differential paths of an S-box,
2. build the convex hull of the possible paths,
3. extend/reduce the cutting-off inequality set (Sun, Sasaki, Boura),
4. apply the thesis's impossible-path classification to shrink the S-box
   model,
5. build full cipher models and compute minimum active S-box counts.

**Current milestone:** differential extraction, exact integer convex-hull
facets, a Sasaki-style MILP set-cover reduction of the S-box cuts, a generic
bit-permutation SPN model with LP export, active-S-box minimization, and
characteristic recovery, plus a local graphical UI with an editable 3D
differential-characteristic editor. A PRESENT preset is included.

## Quick start

```powershell
git clone https://github.com/johnNash319/milpcrypt.git
cd milpcrypt
python -m pip install -e ".[dev,milp,ui]"

python -m milpcrypt presets
python -m milpcrypt info present
python -m milpcrypt ddt present
python -m milpcrypt differentials present --kind impossible --class other --limit 20
python -m milpcrypt report present --output results\present_differentials.txt
python -m milpcrypt hull results\present_differentials.txt -o results\present_hull.txt
python -m milpcrypt active-sboxes --preset present --rounds 10 --window-size 5 --lp results\present_r10.lp
python -m milpcrypt thesis-check
python -m pytest
```

`milpcrypt.exe` is installed in the Python scripts directory, but
`python -m milpcrypt ...` works without touching `PATH`.

For the graphical UI, double-click `start_ui.bat` or run
`python -m milpcrypt ui` in a separate terminal.

### Commands

| Command | Purpose |
| --- | --- |
| `presets` | list the built-in S-boxes (PRESENT, PRINCE, PRINCE inverse, KLEIN) |
| `info SPEC` | DDT summary, differential uniformity, branch number, impossible-path classes |
| `ddt SPEC` | print a small DDT or export it with `--csv PATH` |
| `differentials SPEC` | list possible/impossible paths; filter with `--kind`, `--class`, `--limit` |
| `differentials ... --csv PATH` | export all matching paths as CSV |
| `differentials ... --json PATH` | export all matching paths as JSON |
| `report SPEC --output PATH` | write a bit-vector `Possibles:` / `Impossibles:` report (`--skip-zero-path` omits `(0,0)`) |
| `hull INPUT` | compute exact integer facets of the convex hull of a differential CSV/TXT file |
| `active-sboxes` | build/solve an SPN MILP for minimum active S-boxes; export LP and characteristic (`--sbox-inequalities {milp,greedy,extended,all}` for the reduction, `--sbox-targets other` for the thesis filter, `--sbox-inequality-file` for your own inequalities) |
| `sbox-cuts SPEC` | compute and reduce the S-box cutting-off inequalities (`--selection milp`, `greedy` or `extended`; thesis filter by default), or check a file of your own inequalities |
| `solve-lp MODEL` | solve your own LP/MPS model file with Gurobi |
| `ui` | launch the local graphical user interface |
| `thesis-check` | compare computed values with the thesis tables/text (`--strict` exits 1 on failure) |

`SPEC` can be a preset name, a path to a text file, a hex nibble string
(`c56b90ad3ef84712`), or a comma-separated value list
(`12,5,6,11,9,0,10,13,3,14,15,8,4,7,1,2`).

## Graphical UI

No terminal arguments are required. Double-click **`start_ui.bat`** in the
repository root, or run:

```powershell
python -m milpcrypt ui
```

The local Streamlit app opens in your browser and provides tabs for:

- **S-box** — DDT, summary, and downloadable reports
- **Differentials** — browse possible/impossible paths and export CSV/JSON
- **Convex hull** — upload the previous TXT/CSV and compute facets
- **Active S-boxes (Gurobi)** — the tab that runs the Gurobi MILP solver: **Solve with Gurobi** finds the minimum number of active S-boxes and a characteristic attaining it; **Build model only** exports the LP model. The S-box inequalities can come from the convex hull (all impossible paths), from the thesis method (zero-I/O and branch-number impossibles dropped before reducing), or from your own file, and are reduced by MILP set cover, greedy selection, or Boura–Coggia's extended reduction; **My own LP file** solves an uploaded LP/MPS model
- **3D editor** — input-difference-driven characteristic with a DDT output-difference combobox per active S-box and total probability
- **Thesis checks** — run the automated count/DDT comparison
- **Tests** — run `pytest` and see the output
- **Help** — a short in-app guide

The 3D editor takes only the **round-1 input difference** (one hex nibble per
S-box). Every active S-box then gets a **combobox** containing its possible
output differences from the DDT, each labelled with its count and
probability. Select one output difference per active S-box; when every
selection in a round is made, the chosen output difference is permuted to
the next round and the next set of active S-boxes/comboboxes appears.
Intermediate differences are never edited directly; they are generated from
your selections.

Bits and S-boxes are numbered as in the PRESENT specification: bit 0 is the
least significant bit of the state, and S-box `j` covers bits
`j*n .. j*n+n-1`, so **S0 is the least significant (rightmost) hex digit**
and S15 the leftmost one for PRESENT. The state `0x0000000000004004`
therefore activates S0 and S3. Tables and the 3D model are
drawn in the same order as the printed hex state (S15 on the left, S0 on the
right), so published characteristics can be entered as they are written.

Each round is a row of large, opaque, matte 3D S-box cubes with equal edge
lengths, R1 at the top and the ciphertext/next-state row at the bottom.
Active cubes show **Δin above** and the selected **Δout below** (`Δout=?`
while pending). Every 4-bit S-box has four separate bit wires, starting at
distinct positions on the cube's lower face and fanning out according to the
permutation. Inactive wires are thin grey; active wires are thick red. The
white background keeps the wiring readable. The model can be rotated/zoomed
and downloaded as interactive HTML.

The displayed characteristic probability is

```text
P = Π (DDT[Δin][Δout] / 2^n)
```

over the selected S-box paths. Partial probability is shown until all
rounds are selected; the final total and ciphertext are shown when the
characteristic is complete.

The UI is bound to `127.0.0.1` and is only for your local machine. The first
launch via `start_ui.bat` installs missing UI dependencies automatically.

### Example

```text
$ python -m milpcrypt info present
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

## Python API

```python
from milpcrypt import get_preset, ImpossibleClass

sbox = get_preset("present")

print(sbox.ddt[1])                 # difference distribution row for Δin = 1
print(sbox.differential_uniformity())
print(sbox.branch_number())

for path in sbox.impossible_differentials():
    print(path.delta_in_hex, path.delta_out_hex, path.count)

classes = sbox.classify_impossible()
for category in ImpossibleClass:
    print(category.value, len(classes[category]))
```

Conventions:

* All `2^n × 2^n` input/output pairs are counted; the all-zero path
  `(0,0)` is possible and is included by default in ``possible`` counts.
* The differential branch number is
  `min(wt(Δin) + wt(Δout))` over possible paths with `Δin ≠ 0`. This gives
  `3` for PRESENT's S-box and `2` for PRINCE/KLEIN, matching the thesis.
* The impossible-path classes use the thesis's filtering order: zero/nonzero
  conflicts first, then weight below the branch number, then “other”.
  Only the “other” paths need cutting-off inequalities.

## Convex hull

`hull` reads the CSV/TXT output from the previous extraction step and computes
the exact integer facet inequalities of the convex hull:

```powershell
python -m milpcrypt report present -o results\present_differentials.txt
python -m milpcrypt hull results\present_differentials.txt -o results\present_hull.txt
```

Use `--json` / `--csv` for machine-readable facet data. The default hull set
is the possible paths; the impossible paths are used to report how many
facets actually cut an impossible path.

Verified against the thesis's convex-hull counts:

| S-box | Possible points | Facets | Cutting facets | Uncovered impossible paths |
| --- | ---: | ---: | ---: | ---: |
| PRESENT | 97 | **327** | 311 | 0 |
| PRINCE | 106 | **300** | 284 | 0 |
| KLEIN | 106 | **311** | 295 | 0 |

Each S-box has 16 non-cutting facets, which are exactly the coordinate
bounds (`x_i >= 0` and `x_i <= 1`); these cannot cut any 0/1 test point.

Use the default report, which includes the `(0,0)` path. Omitting it with
`--skip-zero-path` changes the hull: PRESENT then has 233 facets, not 327.

## Active S-box MILP model

`active-sboxes` builds a Gurobi MILP for a bit-permutation SPN (S-box layer,
bit permutation, round count). It minimizes the total number of active
S-boxes and returns a characteristic attaining the optimum.

### PRESENT

```powershell
python -m milpcrypt active-sboxes --preset present --rounds 10 `
  --window-size 5 `
  --lp results\present_r10.lp `
  --json results\present_r10.json
```

This proves the 10-round PRESENT bound:

```text
Minimum/best active S-boxes: 20
Status: OPTIMAL (gap 0.00%), best bound 20
Active S-boxes per round: 2, 2, 2, 2, 2, 2, 2, 2, 2, 2
```

The `--window-size 5` option solves a 5-round submodel (minimum 10 active
S-boxes) and adds sliding-window lower bounds. Two disjoint 5-round windows
certify at least 20 active S-boxes; the solver then finds a 20-box
characteristic and proves optimality in seconds. Without window bounds the
solver may find 20 but need much longer to prove it.

The default S-box cut selection is `milp` (Sasaki-style set cover). The
resulting counts match the thesis's Sasaki reduction:

| S-box | Hull facets | Cutting facets | `milp` (Sasaki) | `greedy` |
| --- | ---: | ---: | ---: | ---: |
| PRESENT | 327 | 311 | **21** | 24 |
| PRINCE | 300 | 284 | **22** | 27 |
| PRINCE inverse | 300 | 284 | **22** | 27 |
| KLEIN | 311 | 295 | **21** | 23 |

`all` uses all cutting facets. The greedy counts here can differ from the
thesis because of tie-breaking; the `milp` counts reproduce Table 2.4.

### Reduction methods: MILP, greedy, extended

`--sbox-inequalities` (and `sbox-cuts --selection`) chooses how the
cutting-off inequalities are reduced:

- `milp` — Sasaki et al.: the smallest subset of the hull facets that cuts
  every target path (set cover solved by Gurobi);
- `greedy` — Sun et al.: repeatedly take the facet that cuts most of the
  remaining paths;
- `extended` — Boura and Coggia's extended reduction: the hull facets are
  first extended with sums of up to `k` facets that are tight at a common
  possible path (`--sbox-extension-k`, 2 or 3), then reduced by the same set
  cover. The sums are still valid inequalities and cut larger groups of
  impossible paths, so fewer are needed.

| S-box | Hull facets | Cutting facets | `greedy` | `milp` (Sasaki) | `extended` k=2 (Boura–Coggia) | `extended` k=3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| PRESENT | 327 | 311 | 24 | 21 | **17** | 17 |
| PRINCE | 300 | 284 | 27 | 22 | **19** | 18 |
| PRINCE inverse | 300 | 284 | 27 | 22 | **19** | 18 |
| KLEIN | 311 | 295 | 23 | 21 | **19** | 19 |

The `extended` k=2 column reproduces the thesis's Table 2.5
(17 / 19 / 19 / 19).

### Thesis reduction: drop the zero-I/O and branch-number impossibles

The model always contains, for every S-box, Sun et al.'s two zero-I/O
constraints and the differential-branch-number (DBN) constraint. They
already remove the impossible paths with a zero input or output difference
and the paths lighter than the branch number, so the thesis reduces the
hull facets against the remaining "other" paths only:

```powershell
python -m milpcrypt sbox-cuts present -o results\present_cuts.txt
python -m milpcrypt sbox-cuts present --selection extended
python -m milpcrypt active-sboxes --preset present --rounds 10 `
  --window-size 5 --sbox-targets other --sbox-inequalities extended
```

| S-box | Impossible | zero-I/O | weight < B | other (targets) | Cutting facets | `greedy` | `milp` | `extended` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| PRESENT | 159 | 30 | 16 | 113 | 297 | 24 | 18 | **15** |
| PRINCE | 150 | 30 | 0 | 120 | 276 | 26 | 22 | **18** |
| PRINCE inverse | 150 | 30 | 0 | 120 | 276 | 24 | 22 | **18** |
| KLEIN | 150 | 30 | 0 | 120 | 287 | 21 | 20 | **18** |

With the `milp` reduction PRESENT drops from 21 to 18 inequalities per S-box
and KLEIN from 21 to 20. Combined with the extended reduction
(`--sbox-inequalities extended --sbox-targets other`) the counts are
**15 / 18 / 18 / 18**, the numbers reported in the thesis. The 10-round
PRESENT model shrinks from 6098 constraints to 5618 (`milp`) and 5138
(`extended`) and still proves 20 active S-boxes. Every variant is exact: all
159 (150) impossible paths remain excluded.

### Your own S-box inequalities and LP files

```powershell
# check a file of inequalities against an S-box
python -m milpcrypt sbox-cuts present --file my_cuts.txt
# build and solve the SPN model with them
python -m milpcrypt active-sboxes --preset present --rounds 10 `
  --sbox-inequality-file my_cuts.txt
# solve a complete model of your own
python -m milpcrypt solve-lp my_model.lp
```

An inequality file has one inequality per line over `x0..x3` (input
difference bits) and `y0..y3` (output difference bits), MSB first, e.g.
`-x0 + x1 + x2 - x3 - y3 >= -2`. An inequality that removes a possible path
is rejected; impossible paths that stay uncut are reported, and a solution
that uses one is flagged as a lower bound only.

### Custom SPN

```powershell
python -m milpcrypt active-sboxes `
  --sbox c56b90ad3ef84712 `
  --permutation "0,16,32,48,1,17,33,49,..." `
  --rounds 10 `
  --window-size 5 `
  --lp results\custom.lp
```

`--permutation` uses the destination convention by default:
`permutation[i]` is the output position of input bit `i`. Use
`--permutation-convention source` if your table is indexed by output bit.
Bit 0 is the least significant bit of the state and S-box `j` covers bits
`j*n .. j*n+n-1` (the PRESENT numbering, `P(i) = 16*i mod 63`); reported
active S-box indices use the same numbering.

Python API:

```python
from milpcrypt.spn import SPN, SPNModel

spn = SPN.present(rounds=10)
model = SPNModel(spn, window_size=5)
model.to_lp("results/present_r10.lp")
solution = model.solve(time_limit=60)
print(solution.format_text())
```

The solution includes the minimum/best active count, per-round state
differences, active S-box indices, S-box input/output differences, and the
plaintext/ciphertext differences. `solution.write_json(...)` exports the full
characteristic.

> Only PRESENT has a built-in SPN preset so far. Custom SPNs with an arbitrary
> bit permutation are supported. PRINCE and KLEIN use non-bit-permutation
> linear layers and are future work.

## Important validation finding: PRESENT Table 3.2

`python -m milpcrypt thesis-check` recomputes every count and also compares
each DDT printed in the thesis with the DDT of the corresponding S-box.

* PRINCE (Table 3.4), PRINCE inverse (Table 3.6), and KLEIN (Table 3.8):
  **match exactly**, and all printed counts are reproduced.
* PRESENT's S-box (Table 3.1) and DDT (Table 3.2) are **inconsistent**:
  * Table 3.2 row `Δ = 1` is `{4,5,6,7,C,D,E,F}`;
  * the S-box in Table 3.1 gives `{3,7,9,D}`;
  * in total, 129 of the 256 DDT entries differ.

The `{3,7,9,D}` row is independently confirmed in the literature (e.g.,
Albrecht–Cid, “Algebraic Techniques in Differential Cryptanalysis,”
IACR ePrint 2008/177, which states that for input difference `1` the possible
output differences are `3, 7, 9, D`).

This affects the filtering arithmetic in Section 3.1.1:

| Source | impossible | − zero/nonzero | − low weight | residual |
| --- | ---: | ---: | ---: | ---: |
| thesis text | 159 | 30 | 11 | 118 |
| correct S-box | 159 | 30 | 16 | **113** |
| printed Table 3.2 | 159 | 30 | 14 | **115** |

The printed table would also imply branch number 2, not 3. The 118 figure is
not reproduced from either table. The PRESENT “15 inequalities” model should
therefore be re-run/verified against the correct DDT before the speed-up in
Table 3.9 is relied upon. PRINCE and KLEIN results are unaffected by this
particular issue.

The check is intentionally reported by `thesis-check` as a **data-consistency
finding**, not a solver error.

## Project layout

```text
milpcrypt/
├── pyproject.toml
├── USAGE.md
├── start_ui.bat       # double-click launcher for the graphical UI
├── src/milpcrypt/
│   ├── sbox.py       # DDT, possible/impossible paths, branch number, classes
│   ├── presets.py    # PRESENT, PRINCE, PRINCE inverse, KLEIN S-boxes
│   ├── report.py     # terminal tables, CSV/JSON/text export
│   ├── hull.py       # exact integer convex-hull facets from CSV/TXT files
│   ├── spn.py        # SPN MILP model, S-box cut sets, LP export, active-S-box solve
│   ├── inequalities.py  # reading/writing S-box inequality files
│   ├── lpsolve.py    # solve a user-supplied LP/MPS model with Gurobi
│   ├── characteristic.py  # exact S-box/characteristic probability
│   ├── three_d.py    # cube-based Plotly 3D wiring diagram
│   ├── ui_3d_editor.py  # manual DDT output-selection 3D editor
│   ├── ui_app.py     # Streamlit graphical interface
│   ├── thesis.py     # printed tables + automated consistency checks
│   └── cli.py        # python -m milpcrypt
├── tests/
├── scripts/
│   └── validate_thesis.py
├── docs/
│   ├── thesis.pdf        # original thesis
│   └── thesis_text.txt   # text extraction of the PDF (reference only)
└── results/              # generated exports (git-ignored)
```

## Roadmap

- [x] Arbitrary S-box input, DDT, possible/impossible paths
- [x] Differential branch number and thesis impossible-path classification
- [x] CSV/JSON export of all differential paths
- [x] Bit-vector text report (`Possibles:` / `Impossibles:`) of all differential paths
- [x] Exact integer convex hull of possible paths → inequality set `Hset`
- [x] Sasaki-style MILP set-cover reduction of S-box cuts
- [x] Automated thesis-table and count validation
- [x] Generic bit-permutation SPN MILP model, LP export, characteristic recovery
- [x] PRESENT active-S-box bounds (5-round = 10, 10-round = 20, proven)
- [x] Local graphical UI with one-click launcher
- [x] Input-difference-driven 3D characteristic editor with per-S-box DDT output selection and total probability
- [x] Thesis-filtered reduction on the hull facets (zero-I/O and branch-number impossibles dropped): 18 / 22 / 22 / 20 inequalities, verified exact
- [x] User-supplied S-box inequalities and user-supplied LP/MPS models
- [x] Boura–Coggia extended reduction (candidate inequalities from k-sums): 17 / 19 / 19 / 19, and 15 / 18 / 18 / 18 with the thesis filter — the thesis's counts, on the **correct** DDTs
- [ ] PRINCE / KLEIN non-bit-permutation linear layers
- [ ] Linear (LAT-based) counterpart

## Requirements

* Python ≥ 3.10 (tested on 3.14)
* Core extraction: standard library only
* Convex hull: `scipy` (`python -m pip install -e ".[hull]"`; included in
  the `dev` extra)
* Active-S-box MILP: `gurobipy` + `scipy`
  (`python -m pip install -e ".[milp]"`; `gbTest.py` checks the Gurobi
  installation)
* Graphical UI: `streamlit` + `plotly` (`python -m pip install -e ".[ui]"`;
  the `start_ui.bat` launcher installs them on first use if necessary)
