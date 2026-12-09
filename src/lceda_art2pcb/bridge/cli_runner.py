"""Robust wrapper around the JLCEDA Pro V4 built-in CLI (`lceda-pro`).

Handles Windows GUI-subsystem stdout piping, executable discovery, JSON envelope
parsing, `--code-file` fallback for large JS snippets, and guaranteed headless
session teardown.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class LcedaCliError(RuntimeError):
    """Raised when invoking `lceda-pro` fails or returns `ok: false`."""

    def __init__(self, message: str, envelope: CliEnvelope | None = None) -> None:
        super().__init__(message)
        self.envelope = envelope


@dataclass
class CliEnvelope:
    """Uniform JSON envelope returned by `lceda-pro` CLI commands."""

    ok: bool
    value: Any = None
    error: Any = None
    logs: list[Any] = field(default_factory=list)
    duration_ms: int | None = None
    raw_stdout: str = ""
    raw_stderr: str = ""
    returncode: int = 0


def find_lceda_executable(explicit_path: str | Path | None = None) -> Path:
    """Locate `lceda-pro.exe` (or `lceda-pro` on POSIX)."""
    if explicit_path is not None:
        exp = Path(explicit_path)
        if exp.is_file():
            return exp
        raise LcedaCliError(f"指定的嘉立创EDA客户端路径不存在：{exp}")

    candidates: list[Path] = []

    env_path = os.environ.get("LCEDA_PRO_BIN")
    if env_path:
        candidates.append(Path(env_path))

    which_hit = shutil.which("lceda-pro") or shutil.which("easyeda-pro")
    if which_hit:
        candidates.append(Path(which_hit))

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Programs" / "lceda-pro" / "lceda-pro.exe")

    candidates.extend(
        [
            Path(r"C:\Program Files\lceda-pro\lceda-pro.exe"),
            Path(r"C:\Program Files\LCEDA-Pro\lceda-pro.exe"),
            Path(r"C:\Program Files\EasyEDA-Pro\easyeda-pro.exe"),
        ]
    )

    for cand in candidates:
        if cand.is_file():
            return cand

    raise LcedaCliError(
        "未找到嘉立创EDA专业版客户端（lceda-pro.exe）。"
        "请安装 V4.1.70 及以上版本，或设置环境变量 LCEDA_PRO_BIN 指向可执行文件。"
    )


def _extract_json_envelope(stdout: str, stderr: str, returncode: int) -> CliEnvelope:
    """Parse the JSON envelope emitted by `lceda-pro` on stdout."""
    stripped = stdout.strip()
    if not stripped:
        return CliEnvelope(
            ok=False,
            error={"message": stderr.strip() or "Empty stdout from lceda-pro"},
            raw_stdout=stdout,
            raw_stderr=stderr,
            returncode=returncode,
        )

    # Sometimes Electron prints warning lines before the JSON line; parse from last '{' line.
    payload: dict[str, Any] | None = None
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        for line in reversed(stripped.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    payload = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue

    if not isinstance(payload, dict) or "ok" not in payload:
        return CliEnvelope(
            ok=False,
            error={"message": f"Non-envelope output from lceda-pro: {stripped[:300]}"},
            raw_stdout=stdout,
            raw_stderr=stderr,
            returncode=returncode,
        )

    return CliEnvelope(
        ok=bool(payload.get("ok")),
        value=payload.get("value"),
        error=payload.get("error"),
        logs=payload.get("logs") or [],
        duration_ms=payload.get("durationMs"),
        raw_stdout=stdout,
        raw_stderr=stderr,
        returncode=returncode,
    )


class LcedaCliRunner:
    """High-level Python driver for JLCEDA Pro V4 CLI."""

    def __init__(self, executable: str | Path | None = None) -> None:
        self.executable: Path = find_lceda_executable(executable)

    def _exec_raw(
        self, args: list[str], timeout_s: float = 90.0
    ) -> subprocess.CompletedProcess[str]:
        cmd = [str(self.executable), *args]
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )

    def run_json(
        self,
        args: list[str],
        *,
        timeout_s: float = 90.0,
        raise_on_error: bool = True,
    ) -> CliEnvelope:
        proc = self._exec_raw(args, timeout_s=timeout_s)
        env = _extract_json_envelope(proc.stdout, proc.stderr, proc.returncode)
        if raise_on_error and not env.ok:
            raise LcedaCliError(
                f"lceda-pro {' '.join(args[:2])} failed: {env.error}",
                envelope=env,
            )
        return env

    def version(self) -> str:
        """Read exact client version from `--help` header."""
        proc = self._exec_raw(["--help"], timeout_s=30.0)
        for line in proc.stdout.splitlines():
            line = line.strip()
            if line:
                m = re.search(r"(JLCEDA Pro|EasyEDA Pro)\s+[\w.\-]+", line)
                if m:
                    return m.group(0)
                return line
        return "unknown"

    def doctor(self) -> CliEnvelope:
        """Probe the local bridge endpoint."""
        return self.run_json(["doctor"], raise_on_error=False)

    def open_session(
        self,
        project_path: str | Path | None = None,
        *,
        headless: bool = True,
        timeout_s: float = 90.0,
        retries: int = 3,
    ) -> str:
        """Open a bare editor or `.eprj3` project and return its session id.

        Automatically retries transient `CONNECTION_CLOSED` bridge restarts that happen when
        a preceding `--headless` session finishes tearing down right before reopen.
        """
        args = ["open"]
        if project_path is not None:
            args.extend(["--path", str(Path(project_path).resolve())])
        if headless:
            args.append("--headless")

        last_err: LcedaCliError | None = None
        for attempt in range(1, max(1, retries) + 1):
            try:
                env = self.run_json(args, timeout_s=timeout_s)
                val = env.value
                if isinstance(val, dict):
                    sid = val.get("sessionId") or val.get("session") or val.get("id")
                    if sid is not None:
                        return str(sid)
                if isinstance(val, (str, int)):
                    return str(val)
                raise LcedaCliError(f"Unexpected session open response: {val}", envelope=env)
            except LcedaCliError as exc:
                last_err = exc
                err_txt = str(exc)
                transient = any(
                    tok in err_txt
                    for tok in ("CONNECTION_CLOSED", "ECONNREFUSED", "connection closed", "socket")
                )
                if transient and attempt < retries:
                    time.sleep(2.0 * attempt)
                    continue
                raise
        assert last_err is not None
        raise last_err

    def list_sessions(self) -> CliEnvelope:
        return self.run_json(["session", "list"], raise_on_error=False)

    def close_session(self, session_id: str, *, destroy: bool = True) -> CliEnvelope:
        args = ["session", "close", "--session", str(session_id)]
        if destroy:
            args.append("--destroy")
        return self.run_json(args, raise_on_error=False)

    def abort_session(self, session_id: str) -> CliEnvelope:
        return self.run_json(
            ["session", "abort", "--session", str(session_id)],
            raise_on_error=False,
        )

    def invoke(
        self,
        session_id: str,
        *,
        code: str | None = None,
        code_file: str | Path | None = None,
        args: dict[str, Any] | None = None,
        fn: str = "run",
        ext_uuid: str = "eda",
        timeout_ms: int = 60000,
        raise_on_error: bool = True,
    ) -> CliEnvelope:
        """Execute JS code inside a running editor session via `lceda-pro invoke`."""
        if (code is None) == (code_file is None):
            raise ValueError("Provide exactly one of `code` or `code_file`.")

        cmd = [
            "invoke",
            "--session",
            str(session_id),
            "--fn",
            fn,
            "--ext-uuid",
            ext_uuid,
            "--timeout",
            str(timeout_ms),
        ]
        if args is not None:
            cmd.extend(["--args", json.dumps(args, ensure_ascii=False)])

        tmp_path: Path | None = None
        try:
            if code_file is not None:
                cmd.extend(["--code-file", str(Path(code_file).resolve())])
            elif code is not None:
                # Always pass multiline or long scripts through --code-file to stay clear
                # of Windows quoting and 32 KB command-line length limits.
                if len(code) > 1000 or "\n" in code:
                    with tempfile.NamedTemporaryFile(
                        mode="w",
                        suffix=".js",
                        encoding="utf-8",
                        delete=False,
                    ) as tf:
                        tf.write(code)
                        tmp_path = Path(tf.name)
                    cmd.extend(["--code-file", str(tmp_path)])
                else:
                    cmd.extend(["--code", code])

            return self.run_json(
                cmd,
                timeout_s=max(30.0, timeout_ms / 1000.0 + 15.0),
                raise_on_error=raise_on_error,
            )
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    def format_validate(
        self,
        file_path: str | Path,
        *,
        lenient: bool = False,
        no_schema: bool = False,
        max_problems: int = 50,
    ) -> CliEnvelope:
        """Validate a complete `.eprj3` source record stream (e.g. `.epcb2`)."""
        cmd = [
            "format",
            "validate",
            "--file",
            str(Path(file_path).resolve()),
            "--max-problems",
            str(max_problems),
        ]
        if lenient:
            cmd.append("--lenient")
        if no_schema:
            cmd.append("--no-schema")
        return self.run_json(cmd, raise_on_error=False)

    def doc_api(self, target: str | None = None, *, search: str | None = None) -> CliEnvelope:
        cmd = ["doc", "api"]
        if target:
            cmd.append(target)
        if search:
            cmd.extend(["--search", search])
        return self.run_json(cmd, raise_on_error=False)

    @contextmanager
    def session(
        self,
        project_path: str | Path | None = None,
        *,
        headless: bool = True,
        destroy_on_exit: bool = True,
    ) -> Iterator[str]:
        """Context manager ensuring a CLI session is always closed cleanly."""
        sid = self.open_session(project_path=project_path, headless=headless)
        try:
            yield sid
        finally:
            res = self.close_session(sid, destroy=destroy_on_exit)
            if not res.ok:
                self.abort_session(sid)
            time.sleep(0.8)
