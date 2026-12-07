"""Phase 0 smoke tests: check that the project layout and dependencies are wired up."""
import importlib


def test_app_package_is_importable() -> None:
    """The tests must be able to import the app package (pytest.ini adds the root to the path)."""
    app_package = importlib.import_module("app")
    assert app_package.__name__ == "app"


def test_dependencies_are_installed() -> None:
    """Every library listed in requirements.txt must be importable in this environment."""
    for library_name in ["fastapi", "uvicorn", "httpx", "pytest"]:
        importlib.import_module(library_name)
