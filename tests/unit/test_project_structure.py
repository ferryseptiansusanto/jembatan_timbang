"""Unit tests for the MVVC project scaffold created by Task 0.1.1.

Ensures the modular directory layout required by
``.cline/rules/02-architecture-mvvc.md`` and ``20-1-app-blueprint.md`` stays in
place, and that the Alembic scaffold is present.
"""

from __future__ import annotations

from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]

REQUIRED_PACKAGES = ("core", "hardware", "hardware/plugins", "models")
REQUIRED_MODULES = (
    "auth",
    "dashboard",
    "weighing",
    "master_data",
    "history",
    "settings",
)
REQUIRED_TEST_DIRECTORIES = ("unit", "integration", "e2e")
REQUIRED_CORE_FILES = (
    "app_coordinator.py",
    "base_logic.py",
    "config.py",
    "database.py",
    "exceptions.py",
    "permissions.py",
    "seeder.py",
    "security.py",
    "shell_state.py",
    "theme.py",
)
REQUIRED_MODEL_FILES = ("base.py", "auth.py", "master.py", "transaction.py")
REQUIRED_AUTH_LAYERS = (
    "auth_state.py",
    "auth_logic.py",
    "auth_view.py",
    "auth_coordinator.py",
)
REQUIRED_SETTINGS_LAYERS = (
    "settings_state.py",
    "settings_logic.py",
    "settings_view.py",
    "settings_coordinator.py",
)



@pytest.mark.parametrize("package", REQUIRED_PACKAGES)
def test_required_packages_exist_with_init_file(package: str) -> None:
    package_directory = PROJECT_ROOT / package

    assert package_directory.is_dir(), f"Direktori {package}/ belum dibuat"
    init_file = package_directory / "__init__.py"
    assert init_file.is_file(), f"{package}/__init__.py hilang"


@pytest.mark.parametrize("module_name", REQUIRED_MODULES)
def test_feature_modules_are_initialised(module_name: str) -> None:
    module_directory = PROJECT_ROOT / "modules" / module_name

    assert module_directory.is_dir(), f"modules/{module_name}/ belum dibuat"
    assert (module_directory / "__init__.py").is_file()


@pytest.mark.parametrize("directory", REQUIRED_TEST_DIRECTORIES)
def test_test_directories_exist(directory: str) -> None:
    assert (PROJECT_ROOT / "tests" / directory).is_dir()


@pytest.mark.parametrize("file_name", REQUIRED_CORE_FILES)
def test_core_files_exist(file_name: str) -> None:
    assert (PROJECT_ROOT / "core" / file_name).is_file()


@pytest.mark.parametrize("file_name", REQUIRED_MODEL_FILES)
def test_model_files_exist(file_name: str) -> None:
    assert (PROJECT_ROOT / "models" / file_name).is_file()


def test_alembic_scaffold_exists() -> None:
    assert (PROJECT_ROOT / "alembic.ini").is_file()
    assert (PROJECT_ROOT / "alembic" / "env.py").is_file()
    assert (PROJECT_ROOT / "alembic" / "script.py.mako").is_file()
    assert (PROJECT_ROOT / "alembic" / "versions").is_dir()


@pytest.mark.parametrize("file_name", REQUIRED_AUTH_LAYERS)
def test_auth_module_has_the_four_mvvc_layers(file_name: str) -> None:
    module_directory = PROJECT_ROOT / "modules" / "auth"

    assert (module_directory / file_name).is_file(), f"auth/{file_name} hilang"


@pytest.mark.parametrize("file_name", REQUIRED_SETTINGS_LAYERS)
def test_settings_module_has_the_four_mvvc_layers(file_name: str) -> None:
    module_directory = PROJECT_ROOT / "modules" / "settings"

    assert (module_directory / file_name).is_file(), (
        f"settings/{file_name} hilang"
    )


def test_application_entry_point_exists() -> None:
    entry_point = PROJECT_ROOT / "main.py"

    assert entry_point.is_file()
    assert "ft.run(main)" in entry_point.read_text(encoding="utf-8")


def test_environment_template_exists() -> None:
    assert (PROJECT_ROOT / ".env.example").is_file()
