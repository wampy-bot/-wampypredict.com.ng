from pathlib import Path

from fpred.config import PROJECT_ROOT, get_paths


def test_project_root_is_the_folder_holding_pyproject() -> None:
    assert (PROJECT_ROOT / "pyproject.toml").is_file()


def test_paths_live_under_the_data_folder(tmp_path: Path) -> None:
    paths = get_paths(tmp_path)

    assert paths.data == tmp_path / "data"
    assert paths.raw == tmp_path / "data" / "raw"
    assert paths.db == tmp_path / "data" / "football.db"
    assert paths.reports == tmp_path / "reports"
    assert paths.goals_settings("E0") == tmp_path / "data" / "goals_settings_E0.json"


def test_ensure_creates_the_raw_folder(tmp_path: Path) -> None:
    paths = get_paths(tmp_path)

    paths.ensure()

    assert paths.raw.is_dir()
    assert paths.reports.is_dir()


def test_default_root_is_the_project_root() -> None:
    assert get_paths().root == PROJECT_ROOT
