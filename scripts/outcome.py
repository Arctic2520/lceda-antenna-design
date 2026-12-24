"""Record CLI outcomes without modifying a pre-existing output tree."""

import json
import sys
from contextlib import contextmanager
from pathlib import Path
from contextvars import ContextVar

_notices = ContextVar("notices", default=None)


def notice(message):
    warnings = _notices.get()
    if warnings is not None and message not in warnings:
        warnings.append(message)


@contextmanager
def outcome(directory):
    root = Path(directory) if directory else None
    fresh = root and not root.exists() and not root.is_symlink()
    warnings = []
    token = _notices.set(warnings)
    code = 0
    status = "ok"
    message = "Completed"
    try:
        yield
    except BaseException as exc:
        code = (
            exc.code if isinstance(exc, SystemExit) and isinstance(exc.code, int) else 1
        )
        reason = (
            exc.__context__ if isinstance(exc, SystemExit) and exc.__context__ else exc
        )
        message = str(reason) if code else "Completed"
        if code in (3, 4):
            status = "conflict"
            message = (
                "No passing geometry"
                if code == 3
                else "Feed or convergence review required"
            )
        elif code:
            status = (
                "missing_input"
                if isinstance(reason, (ValueError, FileNotFoundError, KeyError))
                else "tool_error"
            )
            if root and (root / "conflicts").exists():
                status = "conflict"
        raise
    finally:
        _notices.reset(token)
        if fresh:
            evidence = (
                sorted(p.name for p in root.iterdir() if p.is_file())
                if root.is_dir()
                else []
            )
            payload = json.dumps(
                dict(
                    status=status,
                    exit_code=code,
                    message=message,
                    evidence=evidence,
                    **({"warnings": warnings} if warnings else {}),
                ),
                ensure_ascii=False,
            )
            if root.is_dir() and not root.is_symlink():
                with (root / "status.json").open("x", encoding="utf8") as f:
                    f.write(payload)
            elif code:
                print(payload, file=sys.stderr)
