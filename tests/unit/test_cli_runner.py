"""Unit tests for LcedaCliRunner envelope parsing and error handling."""

from lceda_art2pcb.bridge.cli_runner import _extract_json_envelope


def test_extract_clean_json_envelope() -> None:
    raw = (
        '{"ok":true,"value":{"endpoint":"JLCEDAPro123","connected":false},'
        '"logs":[],"durationMs":42}\n'
    )
    env = _extract_json_envelope(raw, "", 0)
    assert env.ok is True
    assert env.value["endpoint"] == "JLCEDAPro123"
    assert env.duration_ms == 42


def test_extract_json_envelope_with_leading_electron_noise() -> None:
    raw = (
        "[WARN] GPU fallback enabled\n"
        '{"ok":false,"error":{"code":"INVALID_ARGS","message":"bad args"},'
        '"logs":[],"durationMs":5}\n'
    )
    env = _extract_json_envelope(raw, "", 1)
    assert env.ok is False
    assert env.error["code"] == "INVALID_ARGS"


def test_extract_empty_stdout_fails_gracefully() -> None:
    env = _extract_json_envelope("", "spawn failed", 1)
    assert env.ok is False
    assert "spawn failed" in env.error["message"]
