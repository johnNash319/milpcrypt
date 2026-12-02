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
