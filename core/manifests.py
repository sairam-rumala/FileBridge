"""Validate Windows-safe relative paths and construct bounded manifests."""

import os
import re
import stat
from pathlib import Path, PurePosixPath
from app.config import MAX_FILES
from core.integrity import sha256

_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def folder_name(value):
    """Validate an optional single Windows directory name, never a path."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Enter a folder name, not a path")
    value = value.strip()
    if not value:
        return None
    if len(value) > 100 or "/" in value:
        raise ValueError("Use a folder name of at most 100 characters, without slashes")
    try:
        safe_path(value)
    except ValueError as error:
        raise ValueError("Use a valid Windows folder name without reserved names or special characters") from error
    return value


class IncomingFiles(list):
    """Keep approval callback compatibility while exposing the outer folder."""
    def __init__(self, entries, name):
        super().__init__(entries)
        self.folder_name = name


def safe_path(value):
    if not isinstance(value, str) or not value or len(value) > 230:
        raise ValueError("Invalid relative path")
    parts = value.split("/")
    if any(
        p in ("", ".", "..")
        or p.endswith((" ", "."))
        or re.search(r'[\\:<>"|?*\x00-\x1f]', p)
        or p.split(".")[0].upper() in _RESERVED
        for p in parts
    ):
        raise ValueError("Unsafe path")
    return PurePosixPath(value)


def validate(entries):
    if not isinstance(entries, list) or not 0 < len(entries) <= MAX_FILES:
        raise ValueError("Invalid manifest count")
    names = set()
    for item in entries:
        path = str(safe_path(item["path"]))
        key = path.casefold()
        if key in names or any(
            key.startswith(n + "/") or n.startswith(key + "/") for n in names
        ):
            raise ValueError("Duplicate or overlapping path")
        names.add(key)
        if type(item["size"]) is not int or not 0 <= item["size"] <= 2**50:
            raise ValueError("Invalid file size")
        if not re.fullmatch("[0-9a-f]{64}", item["hash"]):
            raise ValueError("Invalid digest")
    return entries


_MAX_SCAN_ENTRIES = MAX_FILES * 8
_MOUNT_POINT_TAG = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)


def _source_stat(path):
    try:
        info = path.lstat()
    except OSError as error:
        raise OSError(f"Cannot read source '{path}': {error}") from error
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == _MOUNT_POINT_TAG:
        raise ValueError(f"Links and junctions are not supported: {path}")
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        raise ValueError(f"Unsupported source entry: {path}")
    return info


def _fingerprint(info):
    # Directory contents are compared explicitly; access time and directory
    # timestamps can change merely through reading on some filesystems.
    file = stat.S_ISREG(info.st_mode)
    return (info.st_mode, info.st_dev, info.st_ino,
            info.st_size if file else None, info.st_mtime_ns if file else None)


def _roots(paths):
    selected, identities = [], set()
    for value in paths:
        path = Path(value).absolute()
        info = _source_stat(path)
        try:
            identity = os.path.normcase(str(path.resolve(strict=True)))
        except OSError as error:
            raise OSError(f"Cannot resolve source '{path}': {error}") from error
        if identity in identities:
            raise ValueError(f"The same source is selected more than once: {path}")
        identities.add(identity)
        selected.append((path, info, path.name or "Shared folder"))
    reserved = {name.casefold() for _, _, name in selected}
    used, roots = set(), []
    for path, info, original in selected:
        name, number = original, 2
        while name.casefold() in used:
            if stat.S_ISREG(info.st_mode):
                leaf = Path(original)
                candidate = f"{leaf.stem} ({number}){leaf.suffix}"
            else:
                candidate = f"{original} ({number})"
            number += 1
            if candidate.casefold() not in reserved and candidate.casefold() not in used:
                name = candidate
        try:
            safe_path(name)
        except ValueError as error:
            raise ValueError(f"Cannot represent selected source '{path}' safely: {error}") from error
        used.add(name.casefold())
        roots.append((path, name, _fingerprint(info)))
    return roots


def _scan(roots, cancelled=None):
    """Collect everything or raise; scandir errors must never be suppressed."""
    files, inventory, windows_names = [], {}, {}
    scanned = 0
    for root, root_name, root_fingerprint in roots:
        pending = [(root, root_name)]
        while pending:
            if cancelled is not None and cancelled.is_set():
                raise InterruptedError('Cancelled')
            path, relative = pending.pop()
            try:
                safe_path(relative)
            except ValueError as error:
                raise ValueError(f"Cannot represent source '{path}' safely: {error}") from error
            info = _source_stat(path)
            fingerprint = _fingerprint(info)
            if path == root and fingerprint != root_fingerprint:
                raise ValueError(f"Source changed during preparation or transfer: {path}")
            previous = windows_names.get(relative.casefold())
            if previous is not None:
                raise ValueError(f"Conflicting Windows destination paths: {previous} and {relative}")
            windows_names[relative.casefold()] = relative
            inventory[relative] = (path, fingerprint)
            if len(inventory) > _MAX_SCAN_ENTRIES:
                raise ValueError(f"Folder scan exceeds {_MAX_SCAN_ENTRIES} files/directories at: {path}")
            if stat.S_ISREG(info.st_mode):
                files.append((relative, path, info))
                if len(files) > MAX_FILES:
                    raise ValueError(f"Too many files (maximum {MAX_FILES}): {path}")
                continue
            children = []
            try:
                with os.scandir(path) as entries:
                    for entry in entries:
                        if cancelled is not None and cancelled.is_set():
                            raise InterruptedError('Cancelled')
                        scanned += 1
                        if scanned > _MAX_SCAN_ENTRIES:
                            raise ValueError(f"Folder scan exceeds {_MAX_SCAN_ENTRIES} files/directories at: {path}")
                        children.append((Path(entry.path), relative + "/" + entry.name))
            except OSError as error:
                raise OSError(f"Cannot scan source folder '{path}': {error}") from error
            pending.extend(reversed(sorted(children, key=lambda item: (item[1].casefold(), item[1]))))
    return files, inventory


class PreparedSources(list):
    """File list with a complete source inventory for safe publication checks."""

    def __init__(self, paths, roots, inventory):
        super().__init__(paths)
        self._roots = roots
        self._inventory = inventory

    def verify(self, cancelled=None):
        files, current = _scan(self._roots, cancelled)
        if current != self._inventory:
            for relative in sorted(set(current) | set(self._inventory)):
                if current.get(relative) != self._inventory.get(relative):
                    record = current.get(relative) or self._inventory[relative]
                    raise ValueError(f"Source folder contents changed during preparation or transfer: {record[0]}. Keep the source unchanged and try again.")
        if list(self) != [path for _, path, _ in files]:
            raise ValueError("Prepared source file list changed. Prepare the transfer again.")


def scan_selection(paths, cancelled=None):
    roots = _roots(paths)
    files, inventory = _scan(roots, cancelled)
    return roots, files, inventory


def hash_selection(roots, files, inventory, cancelled=None):
    entries, paths = [], []
    for relative, path, info in files:
        try:
            if cancelled is not None and cancelled.is_set():
                raise InterruptedError('Cancelled')
            digest = sha256(path, cancelled) if cancelled is not None else sha256(path)
        except InterruptedError:
            raise
        except OSError as error:
            raise OSError(f"Cannot read source file '{path}': {error}") from error
        entries.append(dict(path=relative, size=info.st_size, hash=digest))
        paths.append(path)
    if not entries:
        raise ValueError("No regular files selected. Empty folders are not transferred.")
    sources = PreparedSources(paths, roots, inventory)
    sources.verify(cancelled)
    return validate(entries), sources


def build(paths):
    return hash_selection(*scan_selection(paths))
