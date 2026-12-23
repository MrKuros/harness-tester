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

VERSION = "1.61.1"
SHA256 = {  # from the release page of v1.61.1
    ("Linux", "x86_64"): ("x86_64-unknown-linux-gnu", "f578c76447adf07f561201f1984318accc8f907f53e8bc07c350fe31b9c4264b"),
    ("Linux", "aarch64"): ("aarch64-unknown-linux-gnu", "f1ce19c3358df0b0270c844908bb08f5ca246f64692c5b95aeecbaa783dd925f"),
    ("Darwin", "arm64"): ("aarch64-apple-darwin", "e9e697504fbf0df389ebff883fd12cc675da654239b1d2d9825addcfa373f6c8"),
    ("Darwin", "x86_64"): ("x86_64-apple-darwin", "9e8b22ed662464357f7af6c1cf88863eb4543fe9c68ed1a61194aa48105427c2"),
}
BIN = Path(__file__).resolve().parent / "bin" / "goose"


def install() -> Path:
    if BIN.exists():
        return BIN
    target, digest = SHA256[(platform.system(), platform.machine())]
    url = f"https://github.com/block/goose/releases/download/v{VERSION}/goose-{target}.tar.gz"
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
    return BIN


if __name__ == "__main__":
    print(install())
