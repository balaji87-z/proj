from pathlib import Path

import pytest

from canarychat import db

REPO = Path(__file__).resolve().parent.parent


def _files(folder: Path) -> dict[str, tuple[int, int]]:
    return {str(file): (file.stat().st_size, file.stat().st_mtime_ns) for file in sorted(folder.rglob("*")) if file.is_file()}


@pytest.fixture(scope="session", autouse=True)
def the_data_of_this_checkout_is_left_alone():
    """The commands find their data folder from the place of the code, which is this checkout. No test may reach it."""
    before = _files(REPO / db.DATA_FOLDER)
    yield
    assert _files(REPO / db.DATA_FOLDER) == before, "a test read its way into the data folder of this checkout and changed it"


@pytest.fixture(autouse=True)
def project_folder(tmp_path):
    """Each test, and every program it starts, has its own empty project folder: the data folder is tmp_path/data."""
    # Not the monkeypatch of the test: a test that undoes its own changes must not end up in this checkout.
    with pytest.MonkeyPatch.context() as ours:
        ours.setenv(db.PROJECT_VARIABLE, str(tmp_path))
        yield tmp_path
