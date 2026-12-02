import csv
import json

import pytest

pytest.importorskip("numpy")
pytest.importorskip("scipy")

from milpcrypt import get_preset
from milpcrypt.cli import main
from milpcrypt.hull import (
    compute_convex_hull,
    compute_convex_hull_from_file,
    read_differential_file,
    write_hull_csv,
    write_hull_json,
    write_hull_report,
)
from milpcrypt.report import (
    write_differential_report,
    write_differentials_csv,
)


@pytest.fixture(scope="module")
def present_files(tmp_path_factory):
    directory = tmp_path_factory.mktemp("hull_inputs")
    sbox = get_preset("present")
    txt_path = write_differential_report(directory / "present.txt", sbox)

    classes = sbox.classify_impossible()
    all_paths = list(sbox.possible_differentials()) + list(
        sbox.impossible_differentials()
    )
    csv_path = write_differentials_csv(
        directory / "present.csv", sbox, all_paths, classes
    )
    return txt_path, csv_path


@pytest.fixture(scope="module")
def present_hull(present_files):
    return compute_convex_hull_from_file(present_files[0])


def _point(differential):
    return tuple(
        int(bit)
        for bit in differential.delta_in_bin + differential.delta_out_bin
    )


def test_read_report_txt(present_files):
    data = read_differential_file(present_files[0])
    assert data.bits == 4
    assert len(data.possibles) == 97
    assert len(data.impossibles) == 159


def test_read_differentials_csv(present_files):
    data = read_differential_file(present_files[1])
    assert data.bits == 4
    assert len(data.possibles) == 97
    assert len(data.impossibles) == 159


def test_read_csv_without_binary_columns(tmp_path):
    path = tmp_path / "simple.csv"
    path.write_text(
        "delta_in,delta_out,possible\n"
        "0,0,1\n"
        "0,1,0\n"
        "1,3,1\n",
        encoding="utf-8",
    )
    data = read_differential_file(path, bits=4)
    assert data.bits == 4
    assert len(data.possibles) == 2
    assert len(data.impossibles) == 1
    assert data.possibles[0] == (0, 0, 0, 0, 0, 0, 0, 0)
    assert data.possibles[1] == (0, 0, 0, 1, 0, 0, 1, 1)
    assert data.impossibles[0] == (0, 0, 0, 0, 0, 0, 0, 1)


def test_csv_input_hull_counts(present_files):
    result = compute_convex_hull_from_file(present_files[1])
    assert result.num_points == 97
    assert result.num_test_points == 159
    assert result.num_inequalities == 327
    assert result.num_cutting_inequalities == 311


def test_read_plain_vectors_without_headings(tmp_path):
    path = tmp_path / "plain.txt"
    path.write_text(
        "(0,0,0,0,0,0,0,0)\n"
        "(0,0,0,1,0,0,1,1)\n"
        "(0,0,1,0,0,0,0,1)\n",
        encoding="utf-8",
    )
    data = read_differential_file(path)
    assert data.bits == 4
    assert len(data.possibles) == 3
    assert data.impossibles == ()


def test_present_hull_counts(present_hull):
    assert present_hull.num_points == 97
    assert present_hull.num_test_points == 159
    assert present_hull.dimension == 8
    assert present_hull.num_inequalities == 327
    assert present_hull.raw_facet_count > 327
    assert present_hull.num_cutting_inequalities == 311
    assert present_hull.num_uncovered_test_points == 0


def test_present_hull_inequalities_are_valid(present_hull):
    for inequality in present_hull.inequalities:
        values = [
            inequality.evaluate(point) for point in present_hull.hull_points
        ]
        assert min(values) == 0
        assert max(values) > 0
        for index in inequality.eliminated:
            assert inequality.evaluate(present_hull.test_points[index]) < 0

    covered = {
        index
        for inequality in present_hull.inequalities
        for index in inequality.eliminated
    }
    assert covered == set(range(present_hull.num_test_points))


@pytest.mark.parametrize(
    ("key", "facets", "cutting"),
    [("prince", 300, 284), ("klein", 311, 295)],
)
def test_other_presets_hull_counts(key, facets, cutting):
    sbox = get_preset(key)
    result = compute_convex_hull(
        [_point(path) for path in sbox.possible_differentials()],
        test_points=[
            _point(path) for path in sbox.impossible_differentials()
        ],
        bits=4,
        source=key,
    )
    assert result.num_inequalities == facets
    assert result.num_cutting_inequalities == cutting
    assert result.num_uncovered_test_points == 0


def test_hull_exports(present_hull, tmp_path):
    report = write_hull_report(tmp_path / "hull.txt", present_hull)
    text = report.read_text(encoding="utf-8")
    assert "Unique facets     : 327" in text
    assert "a=(" in text

    csv_path = write_hull_csv(tmp_path / "hull.csv", present_hull)
    with csv_path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 327
    assert set(rows[0]) >= {"facet_id", "a0", "a7", "constant", "num_cuts"}

    json_path = write_hull_json(tmp_path / "hull.json", present_hull)
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["bits"] == 4
    assert payload["num_inequalities"] == 327
    assert payload["num_cutting_inequalities"] == 311
    assert payload["num_test_points"] == 159
    assert payload["uncovered_test_point_indices"] == []
    assert payload["inequalities"][0]["expression"].endswith(">= 0")


def test_cli_hull(present_files, tmp_path, capsys):
    output = tmp_path / "present_hull.txt"
    code = main(
        [
            "hull",
            str(present_files[0]),
            "--output",
            str(output),
        ]
    )
    assert code == 0
    printed = capsys.readouterr().out
    assert "Unique facets     : 327" in printed
    assert "Wrote:" in printed
    assert output.exists()


def test_hull_rejects_degenerate_input():
    with pytest.raises(ValueError, match="at least"):
        compute_convex_hull([(0, 0, 0, 0, 0, 0, 0, 0)], bits=4)

    with pytest.raises(ValueError, match="spans only"):
        compute_convex_hull(
            [
                (0, 0, 0, 0, 0, 0, 0, 0),
                (0, 0, 0, 1, 0, 0, 0, 1),
                (0, 0, 1, 0, 0, 0, 1, 0),
                (0, 0, 1, 1, 0, 0, 1, 1),
                (0, 1, 0, 0, 0, 1, 0, 0),
                (0, 1, 0, 1, 0, 1, 0, 1),
                (0, 1, 1, 0, 0, 1, 1, 0),
                (0, 1, 1, 1, 0, 1, 1, 1),
                (1, 0, 0, 0, 1, 0, 0, 0),
            ],
            bits=4,
        )
