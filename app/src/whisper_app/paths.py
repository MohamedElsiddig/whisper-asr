"""Path safety for MCP `transcribe(path)`: host paths are mounted read-only at the same location."""
import os


class PathRejected(ValueError):
    pass


def resolve_allowed(path: str, host_home: str, allowed_dirs: list[str]) -> str:
    """Expand ~ to the host home, resolve symlinks, and require the result to be a regular file
    inside one of `allowed_dirs` (also resolved). Raises PathRejected with a user-facing reason."""
    if not isinstance(path, str) or not path.strip():
        raise PathRejected("path is required")
    if "\x00" in path:
        raise PathRejected("path contains a NUL byte")
    p = path.strip()
    if p == "~" or p.startswith("~/"):
        p = host_home.rstrip("/") + p[1:]
    elif p.startswith("~"):
        raise PathRejected("only ~ (the owner's home) can be expanded")
    if not os.path.isabs(p):
        raise PathRejected("path must be absolute or start with ~/")
    real = os.path.realpath(p)
    roots = [os.path.realpath(d) for d in allowed_dirs]
    if not any(real == r or real.startswith(r.rstrip("/") + "/") for r in roots):
        raise PathRejected(f"path is outside the allowed folders ({', '.join(allowed_dirs)})")
    if not os.path.exists(real):
        raise PathRejected(f"file not found: {path}")
    if not os.path.isfile(real):
        raise PathRejected(f"not a regular file: {path}")
    return real
