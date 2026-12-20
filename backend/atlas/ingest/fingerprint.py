"""Detect whether an integration needs reading again."""

from hashlib import sha256

from atlas.ingest.discover import Unit

EXTRACTOR_VERSION = "2"  # bump when extraction logic or prompts change


def fingerprint(unit: Unit, profile_hash: str, layer: str) -> str:
    h = sha256()
    for path in sorted(f for files in unit.files.values() for f in files):
        content = sha256((unit.unit_dir / path).read_bytes()).hexdigest()
        h.update(f"{path}:{content}\n".encode())
    h.update(f"{profile_hash}|{layer}|{EXTRACTOR_VERSION}".encode())
    return h.hexdigest()
