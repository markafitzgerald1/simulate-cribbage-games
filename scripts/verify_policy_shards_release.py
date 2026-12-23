"""Verify the index and shard bytes inside an approved export ZIP."""

import gzip
import hashlib
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

# The payload magic each index schema promises. Version 1 has no play values.
# The committed pins name a version-1 export until a version-2 one is approved.
SCHEMAS = {
    "pegging-policy-shards.v1": b"CPS1",
    "pegging-policy-shards.v2": b"CPS2",
}


def verify(archive_path: Path, index_digest: str) -> int:
    """Check the exact archive inventory and every indexed gzip digest."""
    with ZipFile(archive_path) as archive:
        index_bytes = archive.read("shards.json")
        if hashlib.sha256(index_bytes).hexdigest() != index_digest:
            raise ValueError("shards.json SHA-256 mismatch")
        index = json.loads(index_bytes)
        if index["schema"] not in SCHEMAS or not index["shards"]:
            raise ValueError("Expected a nonempty pegging-policy-shards index")

        expected = {"shards.json"}
        for shard in index["shards"]:
            name = shard["file"]
            if not re.fullmatch(
                r"(pone|dealer)/[A2-9TJQK](?:_[A2-9TJQK]){3}\.bin\.gz", name
            ):
                raise ValueError(f"Invalid shard path: {name}")
            if name in expected:
                raise ValueError(f"Duplicate index entry: {name}")
            expected.add(name)
        if sorted(archive.namelist()) != sorted(expected):
            raise ValueError("ZIP members do not match the shard index")
        for shard in index["shards"]:
            data = archive.read(shard["file"])
            if hashlib.sha256(data).hexdigest() != shard["sha256"]:
                raise ValueError(f"Shard SHA-256 mismatch: {shard['file']}")
            if gzip.decompress(data)[:4] != SCHEMAS[index["schema"]]:
                raise ValueError(
                    f"Shard is not of the index's version: {shard['file']}"
                )
        return len(index["shards"])


if __name__ == "__main__":
    print(f"Verified shards.json and {verify(Path(sys.argv[1]), sys.argv[2]):,} shards")
