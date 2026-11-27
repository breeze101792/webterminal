"""T-0018 — the first-run bootstrap writes a config that just works."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from werkzeug.security import check_password_hash

from webterminal import config

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "webterminal.example.toml"


@pytest.fixture(autouse=True)
def _no_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WEBTERMINAL_BIND", raising=False)
    monkeypatch.delenv("WEBTERMINAL_PORT", raising=False)


def _bootstrap(target: Path, password: str, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "webterminal",
            "bootstrap",
            "--config",
            str(target),
            "--from",
            str(TEMPLATE),
            "--password-stdin",
            *extra,
        ],
        input=f"{password}\n",
        text=True,
        capture_output=True,
        timeout=60,
    )


def test_bootstrap_writes_a_valid_private_config(tmp_path: Path) -> None:
    target = tmp_path / "webterminal.toml"

    result = _bootstrap(target, "bootstrap-password")

    assert result.returncode == 0, result.stderr
    assert target.exists()
    assert stat.S_IMODE(target.stat().st_mode) == 0o600

    cfg = config.load(target)
    assert cfg.port == 8080
    assert all(host.endswith(":8080") for host in cfg.allowed_hosts)
    assert any(host.startswith("127.0.0.1:") for host in cfg.allowed_hosts)
    assert any(host.startswith("localhost:") for host in cfg.allowed_hosts)
    assert "10.31.0.0/16" in {str(network) for network in cfg.allowed_networks}
    assert cfg.allowed_networks
    assert cfg.targets, "at least one target must survive resolution"
    for entry in cfg.targets:
        assert os.path.isabs(entry.argv[0])
        assert os.access(entry.argv[0], os.X_OK)
        assert entry.cwd == str(Path.home())
    assert check_password_hash(cfg.password_hash, "bootstrap-password")
    assert not check_password_hash(cfg.password_hash, "wrong-password")
    assert len(cfg.secret_key) >= 32


def test_bootstrap_is_idempotent_without_force(tmp_path: Path) -> None:
    target = tmp_path / "webterminal.toml"
    assert _bootstrap(target, "bootstrap-password").returncode == 0
    before = target.read_text()

    again = _bootstrap(target, "another-password")

    assert again.returncode == 0
    assert "already exists" in again.stdout
    assert target.read_text() == before


def test_bootstrap_refuses_without_a_terminal(tmp_path: Path) -> None:
    target = tmp_path / "webterminal.toml"

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "webterminal",
            "bootstrap",
            "--config",
            str(target),
            "--from",
            str(TEMPLATE),
        ],
        input="",
        text=True,
        capture_output=True,
        timeout=60,
    )

    assert result.returncode == 1
    assert "no terminal" in result.stderr
    assert not target.exists()
