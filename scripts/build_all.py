#!/usr/bin/env python3
"""Cross-build all PanoBSD RV32 ports using host bmake + share/mk-riscv."""

import argparse
import concurrent.futures
import glob
import io
import os
import shutil
import subprocess
import tarfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from mkindex import build_index

PORTS_ROOT = Path(__file__).resolve().parent.parent


def discover_ports() -> List[Path]:
    ports: List[Path] = []
    for mk in sorted(PORTS_ROOT.glob("*/*/Makefile")):
        rel = mk.parent.relative_to(PORTS_ROOT)
        if rel.parts[0] in ("infrastructure", "packages", "scripts", "build_logs"):
            continue
        ports.append(mk.parent)
    return ports


def verify_ar_package(ar_path: Path) -> Tuple[bool, str]:
    try:
        res_t = subprocess.run(
            ["ar", "t", str(ar_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=True,
        )
        members = res_t.stdout.strip().splitlines()
        if not all(m in members for m in ("debian-binary", "control.tar.gz", "data.tar.gz")):
            return False, f"missing ar members: {members}"

        res_c = subprocess.run(
            ["ar", "p", str(ar_path), "control.tar.gz"],
            stdout=subprocess.PIPE,
            check=True,
        )
        ctrl_txt = ""
        with tarfile.open(fileobj=io.BytesIO(res_c.stdout), mode="r:gz") as tf:
            for m in tf.getmembers():
                if m.name.lstrip("./") == "control" and m.isfile():
                    f = tf.extractfile(m)
                    assert f is not None
                    ctrl_txt = f.read().decode("utf-8", errors="replace")
                    break
        if "Architecture: riscv32" not in ctrl_txt:
            return False, "control missing Architecture: riscv32"

        res_d = subprocess.run(
            ["ar", "p", str(ar_path), "data.tar.gz"],
            stdout=subprocess.PIPE,
            check=True,
        )
        elf_checked = 0
        with tarfile.open(fileobj=io.BytesIO(res_d.stdout), mode="r:gz") as tf:
            for m in tf.getmembers():
                if not m.isfile():
                    continue
                f = tf.extractfile(m)
                if f is None:
                    continue
                head = f.read(20)
                if head[:4] == b"\x7fELF":
                    # EI_CLASS=1 (ELF32), EI_DATA=1 (LSB), e_machine=243 (0x00f3 EM_RISCV)
                    if len(head) < 20 or head[4] != 1 or head[5] != 1 or int.from_bytes(head[18:20], "little") != 243:
                        return False, f"non-RV32 ELF member: {m.name}"
                    elf_checked += 1
        return True, f"ok (elves={elf_checked})"
    except Exception as exc:
        return False, str(exc)


def parse_port_pkg_name(port_dir: Path) -> Optional[str]:
    v = None
    port = None
    for line in (port_dir / "Makefile").read_text(errors="replace").splitlines():
        st = line.strip()
        if st.startswith("V="):
            v = st.split("=", 1)[1].split("#", 1)[0].strip()
        elif st.startswith("PORT="):
            port = st.split("=", 1)[1].split("#", 1)[0].strip()
    if port and v:
        return f"{port}-{v}_riscv32.ar"
    return None


def build_one_port(port_dir: Path, bsdsrc: Path, pkgdir: Path, logdir: Path, clean_after: bool) -> Tuple[str, bool, str]:
    rel = port_dir.relative_to(PORTS_ROOT).as_posix()
    bmake = bsdsrc / "build" / "bmake"
    mk_dir = bsdsrc / "share" / "mk-riscv"
    log_path = logdir / f"{rel.replace('/', '_')}.log"

    env = os.environ.copy()
    env["BSDSRC"] = str(bsdsrc)
    env["PORTSDIR"] = str(PORTS_ROOT)
    env["PKGDIR"] = str(pkgdir)
    env["MAKESYSPATH"] = str(mk_dir)

    cmd_clean = [
        str(bmake), "-C", str(port_dir), "-m", str(mk_dir),
        f"BSDSRC={bsdsrc}", f"PORTSDIR={PORTS_ROOT}", f"PKGDIR={pkgdir}",
        "clean-work",
    ]
    subprocess.run(cmd_clean, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)

    cmd_pkg = [
        str(bmake), "-C", str(port_dir), "-m", str(mk_dir),
        f"BSDSRC={bsdsrc}", f"PORTSDIR={PORTS_ROOT}", f"PKGDIR={pkgdir}",
        "package",
    ]
    res = subprocess.run(cmd_pkg, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    log_path.write_text(res.stdout)

    if res.returncode != 0:
        tail = "\n".join(res.stdout.strip().splitlines()[-12:])
        if clean_after:
            subprocess.run(cmd_clean, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        return rel, False, tail

    pkg_name = parse_port_pkg_name(port_dir)
    ar_path = (pkgdir / pkg_name) if pkg_name else None
    if ar_path is None or not ar_path.exists():
        matches = list(pkgdir.glob(f"{port_dir.name}-*_riscv32.ar"))
        ar_path = matches[0] if matches else None
    if ar_path is None or not ar_path.exists():
        return rel, False, f"expected package {pkg_name} not produced"

    ok, detail = verify_ar_package(ar_path)
    if clean_after:
        subprocess.run(cmd_clean, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    return rel, ok, f"{ar_path.name}: {detail}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bsdsrc", default=str((PORTS_ROOT.parent / "panobsd").resolve()))
    ap.add_argument("--pkgdir", default=str(PORTS_ROOT / "packages"))
    ap.add_argument("--jobs", type=int, default=max(4, os.cpu_count() or 4))
    ap.add_argument("--no-clean", action="store_true")
    ap.add_argument("--only", nargs="*", default=None, help="Optional category/port substrings to filter")
    args = ap.parse_args()

    bsdsrc = Path(args.bsdsrc).resolve()
    pkgdir = Path(args.pkgdir).resolve()
    logdir = PORTS_ROOT / "build_logs"
    pkgdir.mkdir(parents=True, exist_ok=True)
    logdir.mkdir(parents=True, exist_ok=True)

    ports = discover_ports()
    if args.only:
        ports = [p for p in ports if any(tok in p.relative_to(PORTS_ROOT).as_posix() for tok in args.only)]

    passed: List[Tuple[str, str]] = []
    failed: List[Tuple[str, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = [ex.submit(build_one_port, p, bsdsrc, pkgdir, logdir, not args.no_clean) for p in ports]
        for fut in concurrent.futures.as_completed(futs):
            rel, ok, msg = fut.result()
            if ok:
                passed.append((rel, msg))
            else:
                failed.append((rel, msg))

    passed.sort()
    failed.sort()
    build_index(pkgdir)

    summary_lines = [f"PanoBSD Ports Build Summary: {len(passed)}/{len(ports)} succeeded, {len(failed)} failed", ""]
    summary_lines.append("PASSED:")
    for rel, msg in passed:
        summary_lines.append(f"  {rel:28s} {msg}")
    summary_lines.append("")
    summary_lines.append("FAILED:")
    for rel, msg in failed:
        first_err = msg.splitlines()[-1] if msg else "unknown"
        summary_lines.append(f"  {rel:28s} {first_err}")
    (logdir / "SUMMARY.txt").write_text("\n".join(summary_lines) + "\n")

    print(f"Summary: passed={len(passed)}/{len(ports)}, failed={len(failed)}")
    if failed:
        print("Failed ports:")
        for rel, msg in failed:
            last_line = msg.splitlines()[-1] if msg else ""
            print(f"  {rel:28s} -> {last_line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
