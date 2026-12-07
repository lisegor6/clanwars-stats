from __future__ import annotations

import asyncio
import hashlib
import time
from collections import OrderedDict
from pathlib import Path
from zipfile import BadZipFile, ZipFile

_inspection_cache: OrderedDict[tuple, tuple[float, str]] = OrderedDict()


async def inspection_integrity(path: str, checksum: str | None) -> str:
    """Bounded asynchronous verification, cached 60s; never repair from UI.

    Cache labels explicitly distinguish a recently checked file from current stat.
    Worker dispatch continues to use the uncached strong check.
    """
    try:
        stat = await asyncio.to_thread(Path(path).stat)
    except FileNotFoundError:
        return "MISSING"
    except OSError:
        return "UNKNOWN (stat failed)"
    key = (path, checksum, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    cached = _inspection_cache.get(key)
    if cached and time.monotonic() - cached[0] < 60:
        return cached[1]
    try:
        result = await asyncio.wait_for(asyncio.to_thread(report_integrity, path, checksum), 2)
    except TimeoutError:
        return "UNKNOWN (verification timeout)"
    _inspection_cache[key] = (time.monotonic(), result)
    _inspection_cache.move_to_end(key)
    while len(_inspection_cache) > 128:
        _inspection_cache.popitem(last=False)
    return result


def report_integrity(path: str, checksum: str | None) -> str:
    """Bounded read-only check. No repairing, queueing or API calls from a screen."""
    file = Path(path)
    try:
        if not file.is_file():
            return "MISSING"
        if not 0 < file.stat().st_size <= 20 * 1024 * 1024:
            return "CORRUPT"
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        if not checksum or digest != checksum:
            return "CORRUPT"
        with ZipFile(file) as workbook:
            if not {"[Content_Types].xml", "xl/workbook.xml"}.issubset(workbook.namelist()):
                return "CORRUPT"
        return "READY"
    except (OSError, BadZipFile):
        return "CORRUPT"
