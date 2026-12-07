"""Validate archive without extraction; findings never print secret values."""

import hashlib
import pathlib
import re
import sys
import tarfile

path = pathlib.Path(sys.argv[1])
forbidden = {
    ".env",
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "reports",
    "outputs",
    "work",
    "data",
}
secrets = re.compile(
    rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|[0-9]{7,}:[A-Za-z0-9_-]{30,}|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}"
)
files = {}
with tarfile.open(path) as archive:
    roots = set()
    for entry in archive.getmembers():
        name = pathlib.PurePosixPath(entry.name)
        assert not name.is_absolute() and ".." not in name.parts
        assert entry.isfile() or entry.isdir(), "Links/special files forbidden"
        relative = pathlib.PurePosixPath(*name.parts[1:])
        packaged_catalogue = str(relative) in {
            "app/village/data",
            "app/village/data/catalogue.json",
            "app/village/data/catalogue.sha256",
            "app/village/data/level-review.json",
        }
        assert not (forbidden - ({"data"} if packaged_catalogue else set())).intersection(
            name.parts
        )
        assert not name.name.endswith((".pyc", ".dump", ".xlsx"))
        assert not name.name.startswith(".coverage")
        roots.add(name.parts[0])
        if entry.isfile():
            stream = archive.extractfile(entry)
            assert stream is not None
            content = stream.read()
            assert not secrets.search(content), (
                f"Potential secret in {entry.name}; value suppressed"
            )
            files[str(pathlib.PurePosixPath(*name.parts[1:]))] = content
    assert len(roots) == 1
manifest = files.pop("MANIFEST.sha256").decode().splitlines()
expected = {}
for line in manifest:
    digest, name = line.split("  ", 1)
    expected[name.removeprefix("./")] = digest
assert expected.keys() == files.keys(), "Manifest inventory mismatch"
assert all(hashlib.sha256(content).hexdigest() == expected[name] for name, content in files.items())
print(f"Archive safety, bounded secret-pattern scan and {len(files)} manifest entries: PASS")
