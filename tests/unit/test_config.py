"""T-0001 … T-0006 — ``webterminal.toml`` validation (IF-0001, V1 … V16)."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import DELETE, make_config, password_hash, target

from webterminal import config
from webterminal.config import ConfigError

LONG_SECRET = "0123456789abcdef0123456789abcdef"


def _secret_file(tmp_path: Path, mode: int = 0o600) -> Path:
    path = tmp_path / "secret.key"
    path.write_text(LONG_SECRET + "\n", encoding="utf-8")
    path.chmod(mode)
    return path


def _file(tmp_path: Path, name: str, data: bytes = b"x", mode: int = 0o644) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    path.chmod(mode)
    return path


def _unknown_key(tmp_path: Path) -> Path:
    return make_config(tmp_path, server={"mx_session": 4})


def _unknown_table(tmp_path: Path) -> Path:
    return make_config(tmp_path, extra={"note": "typo"})


def _both_secrets(tmp_path: Path) -> Path:
    return make_config(tmp_path, auth={"secret_key_file": str(_secret_file(tmp_path))})


def _no_secret(tmp_path: Path) -> Path:
    return make_config(tmp_path, auth={"secret_key": DELETE})


def _short_secret(tmp_path: Path) -> Path:
    return make_config(tmp_path, auth={"secret_key": "too-short"})


def _writable_secret_file(tmp_path: Path) -> Path:
    return make_config(
        tmp_path,
        auth={"secret_key": DELETE, "secret_key_file": str(_secret_file(tmp_path, 0o666))},
    )


def _hash_prefix(tmp_path: Path) -> Path:
    return make_config(tmp_path, auth={"password_hash": "plaintext-password-hash"})


def _hash_malformed(tmp_path: Path) -> Path:
    return make_config(tmp_path, auth={"password_hash": "scrypt:not-a-real-hash"})


def _clients_empty(tmp_path: Path) -> Path:
    return make_config(tmp_path, allow={"clients": []})


def _clients_host_bits(tmp_path: Path) -> Path:
    return make_config(tmp_path, allow={"clients": ["10.0.0.1/24"]})


def _clients_wide_open(tmp_path: Path) -> Path:
    return make_config(tmp_path, allow={"clients": ["0.0.0.0/0"]})


def _host_uppercase(tmp_path: Path) -> Path:
    return make_config(tmp_path, server={"allowed_hosts": ["Devbox.lan:8080"]})


def _host_scheme(tmp_path: Path) -> Path:
    return make_config(tmp_path, server={"allowed_hosts": ["http://devbox.lan:8080"]})


def _duplicate_id(tmp_path: Path) -> Path:
    return make_config(
        tmp_path,
        target=[target("local", ["/bin/sh", "-i"]), target("local", ["/bin/sh", "-i"])],
    )


def _empty_label(tmp_path: Path) -> Path:
    return make_config(tmp_path, target=[target("local", ["/bin/sh", "-i"], label="")])


def _relative_argv(tmp_path: Path) -> Path:
    return make_config(tmp_path, target=[target("local", ["sh", "-i"])])


def _not_executable(tmp_path: Path) -> Path:
    binary = _file(tmp_path, "target.bin", b"#!/bin/false\n", mode=0o644)
    return make_config(tmp_path, target=[target("local", [str(binary)])])


def _missing_cwd(tmp_path: Path) -> Path:
    return make_config(
        tmp_path, target=[target("local", ["/bin/sh", "-i"], cwd=str(tmp_path / "nowhere"))]
    )


def _env_not_string(tmp_path: Path) -> Path:
    return make_config(tmp_path, target=[target("local", ["/bin/sh", "-i"], env={"FOO": 1})])


def _env_bad_key(tmp_path: Path) -> Path:
    return make_config(tmp_path, target=[target("local", ["/bin/sh", "-i"], env={"1BAD": "x"})])


def _no_sessions(tmp_path: Path) -> Path:
    return make_config(tmp_path, server={"max_sessions": 0})


def _bad_port(tmp_path: Path) -> Path:
    return make_config(tmp_path, server={"port": 0})


def _bad_bind(tmp_path: Path) -> Path:
    return make_config(tmp_path, server={"bind": "localhost"})


def _half_tls(tmp_path: Path) -> Path:
    certificate = _file(tmp_path, "cert.pem")
    return make_config(tmp_path, server={"certfile": str(certificate)})


def _stall_too_short(tmp_path: Path) -> Path:
    return make_config(tmp_path, server={"send_stall_timeout_s": 4})


def _negative_idle(tmp_path: Path) -> Path:
    return make_config(tmp_path, server={"idle_timeout_s": -1})


def _session_hours_zero(tmp_path: Path) -> Path:
    return make_config(tmp_path, auth={"session_hours": 0})


CASES = [
    ("V1-unknown-key", _unknown_key, "ERR-CFG-0003"),
    ("V1-unknown-table", _unknown_table, "ERR-CFG-0003"),
    ("V2-both-secrets", _both_secrets, "ERR-CFG-0003"),
    ("V2-no-secret", _no_secret, "ERR-CFG-0003"),
    ("V3-short-secret", _short_secret, "ERR-CFG-0004"),
    ("V4-writable-secret-file", _writable_secret_file, "ERR-CFG-0004"),
    ("V5-hash-prefix", _hash_prefix, "ERR-CFG-0005"),
    ("V5-hash-malformed", _hash_malformed, "ERR-CFG-0005"),
    ("V6-clients-empty", _clients_empty, "ERR-CFG-0006"),
    ("V6-clients-host-bits", _clients_host_bits, "ERR-CFG-0006"),
    ("V6-clients-wide-open", _clients_wide_open, "ERR-CFG-0006"),
    ("V7-host-uppercase", _host_uppercase, "ERR-CFG-0007"),
    ("V7-host-scheme", _host_scheme, "ERR-CFG-0007"),
    ("V8-duplicate-id", _duplicate_id, "ERR-CFG-0008"),
    ("V8-empty-label", _empty_label, "ERR-CFG-0008"),
    ("V9-relative-argv", _relative_argv, "ERR-CFG-0008"),
    ("V9-not-executable", _not_executable, "ERR-CFG-0008"),
    ("V10-missing-cwd", _missing_cwd, "ERR-CFG-0008"),
    ("V11-env-not-string", _env_not_string, "ERR-CFG-0008"),
    ("V11-env-bad-key", _env_bad_key, "ERR-CFG-0008"),
    ("V12-no-sessions", _no_sessions, "ERR-CFG-0009"),
    ("V13-bad-port", _bad_port, "ERR-CFG-0009"),
    ("V13-bad-bind", _bad_bind, "ERR-CFG-0009"),
    ("V14-half-tls", _half_tls, "ERR-CFG-0010"),
    ("V15-stall-too-short", _stall_too_short, "ERR-CFG-0009"),
    ("V15-negative-idle", _negative_idle, "ERR-CFG-0009"),
    ("V15-session-hours", _session_hours_zero, "ERR-CFG-0009"),
]


@pytest.mark.parametrize(
    ("rule", "build", "code"), CASES, ids=[case[0] for case in CASES]
)
def test_one_rule_is_rejected(tmp_path: Path, rule: str, build, code: str) -> None:
    """T-0001: each rule V1 … V15 fails with its own error code."""

    path = build(tmp_path)
    with pytest.raises(ConfigError) as caught:
        config.load(path)

    message = str(caught.value)
    assert code in message, f"{rule} raised the wrong code: {message}"
    assert str(path) in message, "the problem must name the config file"


def test_file_mode_is_checked(tmp_path: Path) -> None:
    """T-0001 / V16: a config file writable by group or other is refused."""

    path = make_config(tmp_path, mode=0o666)
    with pytest.raises(ConfigError) as caught:
        config.load(path)

    assert "ERR-CFG-0011" in str(caught.value)


def test_valid_config_loads(tmp_path: Path) -> None:
    """The unmutated file loads and derives the documented values."""

    path = make_config(tmp_path)
    loaded = config.load(path)

    assert loaded.threads == 16
    assert loaded.max_sessions == 8
    assert loaded.cookie_secure is False
    assert loaded.expected_origin_scheme == "http"
    assert loaded.cookie_name == "wt_session"
    assert loaded.secret_key == LONG_SECRET.encode()
    assert loaded.password_hash.startswith("scrypt:")
    assert set(loaded.target_by_id) == {"local"}
    assert loaded.target_by_id["local"].argv == ("/bin/sh", "-i")
    assert loaded.limits.input_cap_bytes == 1_048_576


def test_every_problem_is_reported(tmp_path: Path) -> None:
    """T-0002: two broken keys produce two problems in one message."""

    path = make_config(tmp_path, server={"mx_session": 4}, allow={"clients": []})
    with pytest.raises(ConfigError) as caught:
        config.load(path)

    message = str(caught.value)
    assert "server.mx_session" in message
    assert "allow.clients" in message
    assert len(caught.value.problems) >= 2


def test_secrets_never_appear_in_the_message(tmp_path: Path) -> None:
    """T-0003: neither the hash nor the signing key is echoed back."""

    hash_text = "TOPSECRET-HASH-VALUE"
    secret_text = "TOPSECRET-SECRET-VALUE"
    path = make_config(tmp_path, auth={"password_hash": hash_text, "secret_key": secret_text})
    with pytest.raises(ConfigError) as caught:
        config.load(path)

    message = str(caught.value)
    assert hash_text not in message
    assert secret_text not in message
    assert "ERR-CFG-0005" in message
    assert "ERR-CFG-0004" in message


@pytest.mark.parametrize(
    ("max_sessions", "loads"),
    [(5, False), (4, True)],
)
def test_thread_budget_relation(tmp_path: Path, max_sessions: int, loads: bool) -> None:
    """T-0004 / V12: ``max_sessions + 8 <= threads``, with ``threads = 12``.

    ``docs/testing/cases.md`` states the boundary as ``threads=8,
    max_sessions=2`` fails and ``=1`` passes.  V12 is the relation above, so at
    ``threads=8`` both values fail; the case is written against the rule with
    ``threads=12``.
    """

    path = make_config(tmp_path, server={"threads": 12, "max_sessions": max_sessions})
    if loads:
        assert config.load(path).max_sessions == max_sessions
    else:
        with pytest.raises(ConfigError) as caught:
            config.load(path)
        assert "ERR-CFG-0009" in str(caught.value)


def test_tls_pair_and_cookie_secure(tmp_path: Path) -> None:
    """T-0005: TLS derives a secure cookie; half a pair is refused."""

    certificate = _file(tmp_path, "cert.pem")
    key = _file(tmp_path, "key.pem")

    plain = config.load(make_config(tmp_path, name="plain.toml"))
    assert plain.cookie_secure is False
    assert plain.expected_origin_scheme == "http"
    assert plain.certfile is None and plain.keyfile is None

    tls = config.load(
        make_config(
            tmp_path,
            name="tls.toml",
            server={"certfile": str(certificate), "keyfile": str(key)},
        )
    )
    assert tls.cookie_secure is True
    assert tls.expected_origin_scheme == "https"
    assert tls.certfile == certificate and tls.keyfile == key

    with pytest.raises(ConfigError) as caught:
        config.load(
            make_config(tmp_path, name="half.toml", server={"certfile": str(certificate)})
        )
    assert "ERR-CFG-0010" in str(caught.value)


def test_oversized_file_is_refused(tmp_path: Path) -> None:
    """T-0006: a 1.1 MiB config is refused without parsing it."""

    path = make_config(tmp_path)
    path.write_text(path.read_text() + "# " + "x" * (1100 * 1024), encoding="utf-8")
    path.chmod(0o600)
    assert path.stat().st_size > 1024 * 1024

    with pytest.raises(ConfigError) as caught:
        config.load(path)
    assert "ERR-CFG-0001" in str(caught.value)


def test_password_hash_helper_matches() -> None:
    """The generated hash really is a Werkzeug scrypt hash of the fixture password."""

    from werkzeug.security import check_password_hash

    assert check_password_hash(password_hash(), "test-password")
    assert not check_password_hash(password_hash(), "")
