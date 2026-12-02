"""Bounded reads from the workspace paths selected by the local operator."""

from __future__ import annotations

from contextlib import ExitStack
import errno
import os
from pathlib import Path
import re
import stat


SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}")
SUFFIXES = {".md", ".py", ".js", ".ts", ".css", ".html", ".c", ".h", ".cpp", ".hpp", ".rs"}
DENIED = re.compile(r"secret|credential|password|token|private.?key|\.env", re.IGNORECASE)
MAX_BYTES = 256 * 1024
FILE_LIMIT_ERROR = "Expected a single-link regular file of at most 256 KiB."
LINK_ERROR = "Links and reparse points are not allowed."


def _read_windows(root: Path, parts: tuple[str, ...], *, read: bool) -> bytes:
    import pywintypes
    import win32con
    import win32file

    if not re.fullmatch(r"[A-Za-z]:\\", root.anchor) or win32file.GetDriveType(root.anchor) not in {
        win32con.DRIVE_FIXED,
        win32con.DRIVE_REMOVABLE,
        win32con.DRIVE_RAMDISK,
    }:
        raise ValueError("Choose a workspace on a local drive.")

    def check_file(info):
        attributes, _, _, _, _, high_size, low_size, links, *_ = info
        size = (high_size << 32) | (low_size & 0xFFFFFFFF)
        if attributes & win32con.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(LINK_ERROR)
        if attributes & win32con.FILE_ATTRIBUTE_DIRECTORY or links != 1 or size > MAX_BYTES:
            raise ValueError(FILE_LIMIT_ERROR)

    flags = win32file.FILE_FLAG_OPEN_REPARSE_POINT | win32file.FILE_FLAG_BACKUP_SEMANTICS
    current = Path(root.anchor)
    volume = None
    try:
        with ExitStack() as opened:
            # Open one component at a time so the reparse flag applies to every name.
            # Keep the parents open without write or delete sharing until the read ends.
            names = (*root.parts[1:], *parts)
            for index, name in enumerate(("", *names)):
                current /= name
                expected = "\\\\?\\" + str(current)
                is_directory = not parts or index < len(names)
                handle = win32file.CreateFile(
                    expected, win32con.GENERIC_READ, win32con.FILE_SHARE_READ,
                    None, win32con.OPEN_EXISTING, flags, None,
                )
                opened.callback(handle.Close)
                info = win32file.GetFileInformationByHandle(handle)
                if info[0] & win32con.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError(LINK_ERROR)
                if win32file.GetFileType(handle) != win32file.FILE_TYPE_DISK:
                    raise ValueError(FILE_LIMIT_ERROR)
                if volume is None:
                    volume = info[4]
                actual = win32file.GetFinalPathNameByHandle(handle, 0)
                if info[4] != volume or os.path.normcase(actual) != os.path.normcase(expected):
                    raise ValueError("Opened path does not match the approved path.")
                if is_directory:
                    if not info[0] & win32con.FILE_ATTRIBUTE_DIRECTORY:
                        raise ValueError("Expected a plain directory.")
                    continue
                check_file(info)
                if read:
                    _, data = win32file.ReadFile(handle, MAX_BYTES + 1)
                    check_file(win32file.GetFileInformationByHandle(handle))
                    return data
    except pywintypes.error as exc:
        raise OSError(None, exc.strerror, None, exc.winerror) from exc
    return b""


def _read_posix(root: Path, parts: tuple[str, ...], *, read: bool) -> bytes:
    def check_file(info):
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
            raise ValueError(FILE_LIMIT_ERROR)

    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as opened:
        directory = os.open(root.anchor, directory_flags)
        opened.callback(os.close, directory)
        for name in (*root.parts[1:], *parts[:-1]):
            try:
                directory = os.open(name, directory_flags, dir_fd=directory)
            except OSError as exc:
                if exc.errno in (errno.ENOTDIR, errno.ELOOP):
                    raise ValueError("Expected a plain directory.") from exc
                raise
            opened.callback(os.close, directory)
        if parts:
            try:
                leaf = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise ValueError(LINK_ERROR) from exc
                raise
            opened.callback(os.close, leaf)
            # Check the descriptor used for the read, rather than checking and reopening a path.
            check_file(os.fstat(leaf))
            if read:
                with os.fdopen(leaf, "rb", closefd=False) as stream:
                    data = stream.read(MAX_BYTES + 1)
                check_file(os.fstat(leaf))
                return data
    return b""


_read_approved = _read_windows if os.name == "nt" else _read_posix


class Workspace:
    def __init__(self, root: Path, allow: list[str]):
        self.root = Path(os.path.abspath(root))
        if self.root.parent == self.root or len(allow) > 100:
            raise ValueError("Choose a non-filesystem-root workspace and approve at most 100 files.")
        self.approved = frozenset(allow)
        self._access(())
        for name in self.approved:
            self._access(self._parts(name))

    def _access(self, parts: tuple[str, ...], *, read: bool = False) -> bytes:
        try:
            return _read_approved(self.root, parts, read=read)
        except OSError:
            raise ValueError("Approved file is unavailable." if parts else "Workspace is unavailable.") from None

    def _parts(self, name: str) -> tuple[str, ...]:
        if name not in self.approved:
            raise ValueError("File is not approved.")
        parts = tuple(name.split("/"))
        if (not all(SEGMENT.fullmatch(p) and not p.endswith(".") and not DENIED.search(p)
                    for p in parts) or Path(name).suffix.lower() not in SUFFIXES):
            raise ValueError("Only explicit, non-sensitive source and Markdown paths are supported.")
        return parts

    def list_approved_files(self) -> list[str]:
        return sorted(self.approved)

    def status(self) -> dict:
        self._access(())
        return {"status": "ok", "workspace": self.root.name, "approved_files": self.list_approved_files()}

    def read(self, name: str, start_line: int, line_count: int) -> dict:
        if not 1 <= start_line <= MAX_BYTES or not 1 <= line_count <= 100:
            raise ValueError("Use a positive start line and a count from 1 through 100.")
        data = self._access(self._parts(name), read=True)
        if len(data) > MAX_BYTES or b"\0" in data:
            raise ValueError("Expected a small UTF-8 text file.")
        try:
            lines = data.decode("utf-8-sig").splitlines()
        except UnicodeDecodeError:
            raise ValueError("Expected a small UTF-8 text file.") from None
        if start_line > len(lines) + 1:
            raise ValueError("Start line is outside the file.")
        excerpt = "\n".join(lines[start_line - 1:start_line - 1 + line_count])
        if len(excerpt) > 16000:
            raise ValueError("Excerpt is too long. Request fewer lines.")
        return {"path": name, "start_line": start_line, "total_lines": len(lines), "text": excerpt}
