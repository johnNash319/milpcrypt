from pathlib import Path

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]


def test_ui_loads():
    app = AppTest.from_file(
        str(ROOT / "src" / "milpcrypt" / "ui_app.py"),
        default_timeout=120,
    ).run()
    assert not app.exception
    assert app.title[0].value == "milpcrypt UI"


def _widget(app, kind, key):
    return next(item for item in getattr(app, kind) if item.key == key)


def test_gurobi_tab_solves_with_thesis_inequalities():
    pytest.importorskip("scipy")
    pytest.importorskip("gurobipy")
    app = AppTest.from_file(
        str(ROOT / "src" / "milpcrypt" / "ui_app.py"),
        default_timeout=300,
    ).run()
    _widget(app, "number_input", "spn_rounds").set_value(3)
    _widget(app, "radio", "spn_inequality_source").set_value("hull_other")
    app.run()

    _widget(app, "button", "spn_cuts_button").click()
    app.run()
    assert not app.exception
    stats = [item.value for item in app.code if "S-box inequality set" in item.value]
    assert stats and "Selected inequalities     : 18" in stats[0]

    # Extended reduction (Boura and Coggia) on top of the thesis filter.
    _widget(app, "radio", "spn_inequalities").set_value("extended")
    app.run()
    _widget(app, "button", "spn_cuts_button").click()
    app.run()
    assert not app.exception
    stats = [item.value for item in app.code if "S-box inequality set" in item.value]
    assert stats and "Selected inequalities     : 15" in stats[0]

    _widget(app, "button", "spn_solve").click()
    app.run()
    assert not app.exception
    assert not app.error
    assert any("4 active S-boxes" in item.value for item in app.success)

    # A custom inequality that removes a possible path is refused.
    _widget(app, "radio", "spn_inequality_source").set_value("custom")
    app.run()
    _widget(app, "text_area", "spn_inequality_text").set_value("x0 + x1 >= 1")
    app.run()
    _widget(app, "button", "spn_solve").click()
    app.run()
    assert any("removes the possible path" in item.value for item in app.error)

    # The LP-file mode renders.
    _widget(app, "radio", "spn_mode").set_value("My own LP file")
    app.run()
    assert not app.exception
    assert _widget(app, "button", "lp_solve").disabled
