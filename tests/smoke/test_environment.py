"""Real installed package and platform prerequisites; no model/network calls."""

import importlib.metadata
import sqlite3
import sys
import tomllib
from pathlib import Path

import ada
from langgraph.graph import StateGraph


def test_installed_package_and_framework():
    assert importlib.metadata.version("ada") == "0.1.0"
    assert ada.__file__.endswith("ada/__init__.py")
    assert StateGraph.__module__ == "langgraph.graph.state"


def test_python_version():
    assert sys.version_info[:3] == (3, 12, 13)


def test_sqlite_transaction(tmp_path):
    database = tmp_path / "smoke.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("create table smoke (value text not null)")
        connection.execute("insert into smoke values (?)", ("environment-check",))
    with sqlite3.connect(database) as connection:
        assert connection.execute("select value from smoke").fetchone() == ("environment-check",)


def test_python_configuration_matches_installed_interpreter():
    root = Path(__file__).resolve().parents[2]
    assert (root / ".python-version").read_text().strip() == "3.12.13"
    project = tomllib.loads((root / "pyproject.toml").read_text())
    assert project["project"]["requires-python"] == ">=3.12,<3.13"
    assert project["build-system"]["requires"] == ["setuptools==68.2.2"]


def test_example_has_no_model_or_cloud_default():
    root = Path(__file__).resolve().parents[2]
    configuration = {}
    for line in (root / ".env.example").read_text().splitlines():
        if line and not line.startswith("#"):
            key, value = line.split("=", 1)
            configuration[key] = value
    assert configuration["ADA_MODEL"] == ""
    assert configuration["ADA_ALLOW_PAID_CALLS"] == "false"
    assert configuration["OLLAMA_NO_CLOUD"] == "1"
    assert configuration["OLLAMA_HOST"] == "127.0.0.1:11434"
    assert configuration["LANGSMITH_TRACING"] == "false"
