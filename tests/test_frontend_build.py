"""Tests for the frontend build helper behind ``uv run analyzer-web``."""

from __future__ import annotations

from pathlib import Path

import pytest

from analyzer.stocks import frontend
from analyzer.stocks.frontend import ensure_frontend_built


class TestEnsureFrontendBuilt:
    """``ensure_frontend_built`` — build when missing, skip when present."""

    def test_skips_when_build_exists(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(frontend, "BUILD_DIR", tmp_path)
        (tmp_path / "index.html").write_text("<html></html>")
        assert ensure_frontend_built() is False

    def test_builds_when_forced(self, tmp_path: Path, monkeypatch) -> None:
        fake_sources = tmp_path / "frontend"
        (fake_sources / "node_modules").mkdir(parents=True)
        monkeypatch.setattr(frontend, "_FRONTEND_DIR", fake_sources)
        build_dir = tmp_path / "out"
        build_dir.mkdir()
        (build_dir / "index.html").write_text("<html></html>")
        monkeypatch.setattr(frontend, "BUILD_DIR", build_dir)

        calls: list[list[str]] = []
        monkeypatch.setattr(
            frontend, "_run", lambda command, cwd: calls.append(command)
        )
        monkeypatch.setattr(frontend, "_npm_command", lambda: "/usr/bin/npm")

        assert ensure_frontend_built(force=True) is True
        assert calls == [["/usr/bin/npm", "run", "build"]]

    def test_installs_dependencies_when_node_modules_missing(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        fake_sources = tmp_path / "frontend"
        fake_sources.mkdir()
        (fake_sources / "package-lock.json").write_text("{}")
        monkeypatch.setattr(frontend, "_FRONTEND_DIR", fake_sources)
        build_dir = tmp_path / "out"
        build_dir.mkdir()
        (build_dir / "index.html").write_text("<html></html>")
        monkeypatch.setattr(frontend, "BUILD_DIR", build_dir)

        calls: list[list[str]] = []
        monkeypatch.setattr(
            frontend, "_run", lambda command, cwd: calls.append(command)
        )
        monkeypatch.setattr(frontend, "_npm_command", lambda: "/usr/bin/npm")

        assert ensure_frontend_built(force=True) is True
        assert calls[0] == ["/usr/bin/npm", "ci"]

    def test_fails_when_build_output_missing(self, tmp_path: Path, monkeypatch) -> None:
        fake_sources = tmp_path / "frontend"
        fake_sources.mkdir()
        monkeypatch.setattr(frontend, "_FRONTEND_DIR", fake_sources)
        monkeypatch.setattr(frontend, "BUILD_DIR", tmp_path / "out")

        monkeypatch.setattr(frontend, "_run", lambda command, cwd: None)
        monkeypatch.setattr(frontend, "_npm_command", lambda: "/usr/bin/npm")

        with pytest.raises(SystemExit, match="is missing"):
            ensure_frontend_built(force=True)

    def test_fails_when_sources_missing(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(frontend, "_FRONTEND_DIR", tmp_path / "absent")
        with pytest.raises(SystemExit, match="frontend sources not found"):
            ensure_frontend_built(force=True)
