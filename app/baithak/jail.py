"""Per-task directory jail for BaithakOS worker artefacts.

A ``TaskJail`` is one directory owned by one task attempt.  Workers may
*write* and *delete* only the output paths declared for their task, and may
*read* only files inside the jail (so inputs copied in by the boss can be
read, but nothing outside the directory can be reached through this API).

What this stops, for any caller that goes through this API:

- path traversal (``../`` components, absolute paths) escaping the jail;
- symlink escapes: any symlink component in a target path -- a symlinked
  directory inside the jail, or the target file itself being a symlink to
  somewhere outside -- is refused outright, even if it happens to point
  back inside;
- writes/deletes to undeclared paths inside the jail;
- deletes of anything outside the jail, and recursive directory deletes
  (there is no such operation here at all);
- unbounded output: a per-file byte cap and a total jail byte cap are
  checked *before* writing, so a refused write leaves prior content intact.

Honest limits -- read this before trusting the word "sandbox":

This is a *path jail*, not VM or OS isolation.  It constrains callers that
use this API; it does not constrain a process.  Worker code running with a
shell, or arbitrary Python in the same process, can ignore this module and
touch the whole filesystem with the user's permissions.  There is also a
check-then-open race (TOCTOU): a hostile process swapping a directory for
a symlink between the check and the write is not defended against.  Real
isolation for untrusted code needs OS mechanisms (separate user,
containers, namespaces) which are out of scope for the stdlib-only core;
the boss must therefore treat worker *output* as untrusted and re-run its
own gates, and must never hand a worker a shell on the strength of this
module alone.

Stdlib only.  No network, no subprocess.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Iterable, Union

__all__ = [
    "JailError",
    "JailEscapeError",
    "UndeclaredOutputError",
    "OutputTooLargeError",
    "TaskJail",
    "validate_declared_outputs",
]

PathLike = Union[str, os.PathLike]

DEFAULT_MAX_FILE_BYTES = 1_000_000        # 1 MB per artefact
DEFAULT_MAX_TOTAL_BYTES = 10_000_000      # 10 MB per task jail


class JailError(Exception):
    """Base class for every jail refusal."""


class JailEscapeError(JailError):
    """The path would leave the jail (traversal, absolute, or symlink)."""


class UndeclaredOutputError(JailError):
    """Write/delete attempted on a path not declared for this task."""


class OutputTooLargeError(JailError):
    """A write would exceed the per-file or total byte cap."""


def _validate_relative(rel: object) -> str:
    """Return ``rel`` as a normalised POSIX-style relative path, or raise.

    Strict on purpose: ``..`` is refused even when it would stay inside
    (``sub/../file``), because declared outputs never need it and refusing
    keeps the rule auditable.
    """
    if isinstance(rel, os.PathLike):
        rel = os.fspath(rel)
    if not isinstance(rel, str) or not rel.strip():
        raise JailEscapeError(f"empty or non-string path: {rel!r}")
    if "\x00" in rel:
        raise JailEscapeError(f"NUL byte in path: {rel!r}")
    # Reject absolute paths in both POSIX and Windows spellings, so a path
    # crafted on one OS cannot escape when the jail is used on another.
    if PurePosixPath(rel).is_absolute() or PureWindowsPath(rel).is_absolute():
        raise JailEscapeError(f"absolute path refused: {rel!r}")
    if PureWindowsPath(rel).drive:
        raise JailEscapeError(f"drive-qualified path refused: {rel!r}")
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts:
        raise JailEscapeError(f"path names no file: {rel!r}")
    if any(p == ".." for p in parts):
        raise JailEscapeError(f"path traversal refused: {rel!r}")
    return "/".join(parts)


def validate_declared_outputs(outputs: Iterable[PathLike]) -> tuple[str, ...]:
    """Validate a task's declared output list; return normalised paths."""
    if isinstance(outputs, (str, os.PathLike)):
        raise JailError("declared outputs must be a list of paths, not one string")
    normalised: list[str] = []
    seen: set[str] = set()
    for raw in outputs:
        rel = _validate_relative(raw)
        if rel in seen:
            raise JailError(f"duplicate declared output: {rel!r}")
        seen.add(rel)
        normalised.append(rel)
    if not normalised:
        raise JailError("a task must declare at least one output path")
    return tuple(normalised)


class TaskJail:
    """One task attempt's directory, with declared-outputs-only writes."""

    def __init__(
        self,
        root: PathLike,
        declared_outputs: Iterable[PathLike],
        *,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
    ) -> None:
        if max_file_bytes <= 0 or max_total_bytes <= 0:
            raise JailError("byte caps must be positive")
        if max_file_bytes > max_total_bytes:
            raise JailError("per-file cap cannot exceed total cap")
        self.declared_outputs = validate_declared_outputs(declared_outputs)
        self._declared = frozenset(self.declared_outputs)
        self.max_file_bytes = max_file_bytes
        self.max_total_bytes = max_total_bytes

        root_path = Path(root)
        # Refuse a jail root that is itself a symlink: the boss picks the
        # real directory, and every later check anchors on its resolution.
        if root_path.is_symlink():
            raise JailEscapeError(f"jail root is a symlink: {root!r}")
        root_path.mkdir(parents=True, exist_ok=True)
        if not root_path.is_dir():
            raise JailError(f"jail root is not a directory: {root!r}")
        self.root = root_path.resolve()

    # -- path resolution -------------------------------------------------

    def _resolve_inside(self, rel: PathLike) -> tuple[str, Path]:
        """Normalise ``rel`` and prove it stays inside, symlinks included."""
        normalised = _validate_relative(rel)
        parts = normalised.split("/")

        # Walk existing components: refuse any symlink, directory or file.
        cursor = self.root
        for part in parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise JailEscapeError(
                    f"symlink component refused in jail path: {normalised!r}"
                )
            if not cursor.exists():
                break  # deeper components cannot exist yet either

        target = self.root.joinpath(*parts)
        # Belt and braces: lexical containment of the unresolved target,
        # and resolved containment for the part that already exists.
        if not target.is_relative_to(self.root):
            raise JailEscapeError(f"path escapes jail: {normalised!r}")
        existing = target
        while not existing.exists() and existing != self.root:
            existing = existing.parent
        if not existing.resolve().is_relative_to(self.root):
            raise JailEscapeError(f"path resolves outside jail: {normalised!r}")
        return normalised, target

    def _resolve_declared(self, rel: PathLike) -> tuple[str, Path]:
        normalised, target = self._resolve_inside(rel)
        if normalised not in self._declared:
            raise UndeclaredOutputError(
                f"path not declared for this task: {normalised!r} "
                f"(declared: {sorted(self._declared)})"
            )
        return normalised, target

    # -- accounting ------------------------------------------------------

    def total_bytes(self) -> int:
        """Bytes currently held by existing declared outputs."""
        total = 0
        for rel in self.declared_outputs:
            path = self.root.joinpath(*rel.split("/"))
            if path.is_file() and not path.is_symlink():
                total += path.stat().st_size
        return total

    def list_outputs(self) -> list[dict]:
        """Existing declared outputs as ``[{path, size_bytes}, ...]``."""
        found = []
        for rel in self.declared_outputs:
            path = self.root.joinpath(*rel.split("/"))
            if path.is_file() and not path.is_symlink():
                found.append({"path": rel, "size_bytes": path.stat().st_size})
        return found

    def exists(self, rel: PathLike) -> bool:
        _, target = self._resolve_inside(rel)
        return target.is_file()

    # -- writes ----------------------------------------------------------

    def write_bytes(self, rel: PathLike, data: bytes) -> Path:
        """Write ``data`` to a declared output; return its absolute path.

        Caps are checked before anything is touched, and the write goes
        through a temporary file in the same directory plus ``os.replace``,
        so a refused or interrupted write never leaves a truncated artefact
        where a good one stood.
        """
        if not isinstance(data, (bytes, bytearray)):
            raise JailError(f"write_bytes needs bytes, got {type(data).__name__}")
        data = bytes(data)
        normalised, target = self._resolve_declared(rel)

        if len(data) > self.max_file_bytes:
            raise OutputTooLargeError(
                f"{normalised!r} is {len(data)} bytes, "
                f"per-file cap is {self.max_file_bytes}"
            )
        existing_size = target.stat().st_size if target.is_file() else 0
        new_total = self.total_bytes() - existing_size + len(data)
        if new_total > self.max_total_bytes:
            raise OutputTooLargeError(
                f"writing {normalised!r} would take jail to {new_total} "
                f"bytes, total cap is {self.max_total_bytes}"
            )
        if target.exists() and not target.is_file():
            raise JailError(f"declared output exists and is not a file: {normalised!r}")

        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-check after creating parents: nothing created above may be a
        # symlink, and the final component must still not be one.
        _, target = self._resolve_declared(normalised)

        tmp = target.parent / f".baithak-tmp-{secrets.token_hex(8)}"
        try:
            with open(tmp, "xb") as handle:
                handle.write(data)
            os.replace(tmp, target)
        finally:
            if tmp.exists() or tmp.is_symlink():
                tmp.unlink()
        return target

    def write_text(self, rel: PathLike, text: str, *, encoding: str = "utf-8") -> Path:
        if not isinstance(text, str):
            raise JailError(f"write_text needs str, got {type(text).__name__}")
        return self.write_bytes(rel, text.encode(encoding))

    # -- reads -----------------------------------------------------------

    def read_bytes(self, rel: PathLike) -> bytes:
        """Read a file inside the jail (declared output or copied-in input).

        Reads are jail-contained but not declaration-limited; the size cap
        still applies so a worker cannot pull an unbounded blob into memory
        through this API.
        """
        normalised, target = self._resolve_inside(rel)
        if not target.is_file():
            raise JailError(f"no such file in jail: {normalised!r}")
        size = target.stat().st_size
        if size > self.max_total_bytes:
            raise OutputTooLargeError(
                f"{normalised!r} is {size} bytes, over the {self.max_total_bytes} cap"
            )
        return target.read_bytes()

    def read_text(self, rel: PathLike, *, encoding: str = "utf-8") -> str:
        return self.read_bytes(rel).decode(encoding)

    # -- deletes ---------------------------------------------------------

    def delete(self, rel: PathLike) -> None:
        """Delete one declared output file.  Nothing else can be deleted:
        undeclared paths, directories, and anything outside the jail are
        all refused, and there is no recursive delete."""
        normalised, target = self._resolve_declared(rel)
        if target.is_dir():
            raise JailError(f"refusing to delete a directory: {normalised!r}")
        if not target.exists():
            raise JailError(f"no such file in jail: {normalised!r}")
        target.unlink()
