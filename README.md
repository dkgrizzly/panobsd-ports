PanoBSD Ports
=============
The PanoBSD ports tree is a collection of third-party software cross-compiled for
PanoBSD (`riscv32`, RV32IMAC_Zba_Zbb_Zbs `ilp32` static ELF) and packaged into
`opkg(1)` `.ar` archives.

Usage
-----
First build the PanoBSD userland sysroot and host `bmake` in `panobsd`:
```
$ make -C ../panobsd -f Makefile.pano bmake userland-full
```

To build a single port package:
```
$ ../panobsd/build/bmake -C textproc/dos2unix \
    -m /path/to/panobsd/share/mk-riscv \
    BSDSRC=/path/to/panobsd PORTSDIR=$(pwd) package
```

To cross-build all ports and generate the `opkg` repository index (`packages/Packages`
and `packages/Packages.gz`):
```
$ python3 scripts/build_all.py --bsdsrc ../panobsd
```

The resulting `*_riscv32.ar` packages and index files are written to `packages/`.
On PanoBSD, install packages locally or from an HTTP mirror with:
```
# opkg install <package>_riscv32.ar
```

Build Status
------------
Cross-builds **86/90** ports for PanoBSD `riscv32` (`4` ports are currently excluded: `devel/gmake`, `lang/lcc`, `sysutils/file`, `www/links`).

License
-------
All included software carries its own license. Please see each
individual port for its license terms.

Infrastructure scripts and templates in this repository follow the original
LiteBSD Ports public domain / MIT terms (`Copyright (c) 2015-2016 Brian Callahan <bcallah@devio.us>`).
