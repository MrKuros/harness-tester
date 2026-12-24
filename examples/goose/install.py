"""Download the pinned goose CLI release into examples/goose/bin/goose (stdlib only).

The archive's sha256 must match the one below, or nothing is installed.
Run it once by hand before testing (the matrix row runs it as its `setup`).
"""
import hashlib
import io
import os
import platform
import sys
import tarfile
import urllib.request
from pathlib import Path

VERSION = "1.64.0"
SHA256 = {  # from the release page of v1.64.0
    ("Linux", "x86_64"): ("x86_64-unknown-linux-gnu", "a0a1f491f9adf74ed78ba81c0b75465aac3d7ff41dade4ff38c818336ad36b00"),
    ("Linux", "aarch64"): ("aarch64-unknown-linux-gnu", "a07eded07570c758fa02942dadbdb86a2496c9361fad800a51eeae352fe657e3"),
    ("Darwin", "arm64"): ("aarch64-apple-darwin", "ac65eeffd92a30e0efe35bcf49455ca62335d3e3b4c0e599ed985c4ee1889568"),
    ("Darwin", "x86_64"): ("x86_64-apple-darwin", "431ab2fd814a02ea1d238618689edf884691c5e781766d627e5695f0f7bb8312"),
}
BIN = Path(__file__).resolve().parent / "bin" / "goose"
INSTALLED = BIN.with_name("VERSION")  # which version bin/goose is


def install() -> Path:
    if BIN.exists() and INSTALLED.exists() and INSTALLED.read_text() == VERSION:
        return BIN
    target, digest = SHA256[(platform.system(), platform.machine())]
    url = f"https://github.com/aaif-goose/goose/releases/download/v{VERSION}/goose-{target}.tar.gz"
    print(f"downloading {url}", file=sys.stderr)
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != digest:
        sys.exit(f"sha256 mismatch for {url}")
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        member = tar.extractfile("./goose")
        BIN.parent.mkdir(exist_ok=True)
        tmp = BIN.with_suffix(f".tmp{os.getpid()}")
        tmp.write_bytes(member.read())
    tmp.chmod(0o755)
    os.replace(tmp, BIN)  # two installs at once: the last rename wins, both files are the same
    INSTALLED.write_text(VERSION)
    return BIN


if __name__ == "__main__":
    print(install())
