#!/usr/bin/env python3
"""Generate opkg Packages and Packages.gz repository index for packages/*_riscv32.ar."""

import argparse
import gzip
import hashlib
import io
import os
import subprocess
import tarfile
from pathlib import Path
from typing import Dict, List


def extract_control(ar_path: Path) -> str:
    res = subprocess.run(
        ["ar", "p", str(ar_path), "control.tar.gz"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    with tarfile.open(fileobj=io.BytesIO(res.stdout), mode="r:gz") as tf:
        for member in tf.getmembers():
            name = member.name.lstrip("./")
            if name == "control" and member.isfile():
                f = tf.extractfile(member)
                assert f is not None
                return f.read().decode("utf-8", errors="replace").strip()
    raise RuntimeError(f"missing control inside {ar_path}")


def build_index(pkg_dir: Path) -> int:
    ar_files = sorted(pkg_dir.glob("*_riscv32.ar"))
    stanzas: List[str] = []

    for ar_path in ar_files:
        raw = ar_path.read_bytes()
        ctrl = extract_control(ar_path)
        md5_hex = hashlib.md5(raw).hexdigest()
        sha256_hex = hashlib.sha256(raw).hexdigest()
        lines = [ln for ln in ctrl.splitlines() if ln.strip() != ""]
        # Strip any pre-existing index fields if re-indexed
        filtered = [
            ln for ln in lines
            if not ln.startswith(("Filename:", "Size:", "MD5Sum:", "SHA256sum:"))
        ]
        filtered.append(f"Filename: {ar_path.name}")
        filtered.append(f"Size: {len(raw)}")
        filtered.append(f"MD5Sum: {md5_hex}")
        filtered.append(f"SHA256sum: {sha256_hex}")
        stanzas.append("\n".join(filtered))

    pkg_index_txt = "\n\n".join(stanzas) + ("\n" if stanzas else "")
    (pkg_dir / "Packages").write_text(pkg_index_txt)
    with gzip.open(pkg_dir / "Packages.gz", "wb") as gz:
        gz.write(pkg_index_txt.encode("utf-8"))
    print(f"Indexed {len(ar_files)} riscv32 packages -> {pkg_dir / 'Packages'}(.gz)")
    return len(ar_files)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkgdir", default=str(Path(__file__).resolve().parent.parent / "packages"))
    args = ap.parse_args()
    build_index(Path(args.pkgdir).resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
