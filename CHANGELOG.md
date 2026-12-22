# Changelog

## Unreleased

- `dump.py`: the folder for the carved copies is named after the build and the first 12 digits of the collection's SHA-256, so a second collection of the same size and header (or one dumped under another system's build label) is never read from a stale carve. `--kc` without `--root` prints a warning, because the build label and the kext versions then come from the running system. Tests in `tests/test_dump.py`.
- `linkcheck.py --own-lib BUNDLE_ID=PATH`: the symbols of an injected library (Lilu, your own core kext) are checked against its own exports. Before, declaring such a library turned every missing symbol into a note, so a typo or a removed Apple symbol passed. A bare `--own-lib BUNDLE_ID` still lists everything and now prints how many symbols were not checked. Tests in `tests/test_linkcheck.py`.
- `compare.py`: instance sizes also come from the `sizes.txt` of each dump, not only from the disassembled MetaClass constructors, and a class that has a size in one dump only is listed (`missing in the new dump`). Before, such a class was skipped, so `refresh.py` said `unchanged` for a guarded class that one dump had lost. Functions that are only in the new dump are listed as `new-only` in `functions.txt`. Tests in `tests/test_compare.py`.
- `refresh.py`: the three `start()` entries of `WATCH_FUNCTIONS` (`IO80211Controller::start` and two more) never matched, because `compare.py` writes mangled names; a changed `start()` was reported as `unchanged` or `relayout`, not `review`. They now match as `17IO80211Controller5start`. A watched function that is missing from one dump, for example because its mangled name changed, now gives `review` too. Tests in `tests/test_refresh.py`.
- `genhdr.py`: a virtual that takes a block no longer gives an invalid parameter (`void ( block_pointer)(int) a1`) when the demangler is GNU c++filt; a block spelling it does not know no longer raises `AttributeError`. `KERNEL_HEADERS` names the kernel headers (for example MacKernelSDK) on a host without `xcrun`. Tests in `tests/test_genhdr.py`.
- `objcheck.py`: a symbol that only `Private.exports` lists gets its own state, `private`, and fails, with the advice to call a public function or to resolve it at run time. It used to be printed as `undeclared (com.apple.kpi.private)`, which a third-party kext cannot fix, because the kernel lets only Apple's kexts declare that bundle. A plist that is not Apple's and declares it gets a warning. Tests in `tests/test_objcheck.py`.
- `kcfile.py`: `KC.ptr()` reads the cache level (bits 30 and 31) and decodes a pointer against the collection that level names. `KC(path, below=[boot_kc])` takes the collections below; `gfxdump.py` passes the boot collection when it reads the system one. Before, every vtable slot of a system collection class that points into the boot collection (OSObject and the other kernel virtuals) was a bare number or the wrong name. Tested on small synthetic collections in `tests/test_kcfile.py`; not run on a real collection. The six baselines in `abi/graphics` have to be made again on a Mac.
- `objcheck.py`: import check of a kext's object files on any computer, against xnu's published export lists for macOS 10.15 to 26 and the class dumps in `abi/`. Tests in `tests/test_objcheck.py` (2026-12-22).
- `gfxdump.py`: graphics family ABI (IOAcceleratorFamily2, IOGraphicsFamily, IOSurface) from both kernel collections, in `dump.py`'s layout. Baselines in `abi/graphics/` for 20G1443, 21H1320, 22H730, 23J631, 24H32 and 25G241 (2026-10-21).

## 0.1.0 (2026-10-19)

- First release as its own repo. The tools were written for the MT7925 native Wi-Fi driver and lived in its `tools/kcabi`.
- `linkcheck.py`, `kcfile.py`, `disasm.py`, `dump.py`, `compare.py`, `genhdr.py`, `refresh.py`, `functions-extra.txt`.
- Default paths can be changed: `KCABI_KC`, `KCABI_CACHE`, `KCABI_REF`, `KCABI_DUMPS`, `KCABI_ROOT`, `LLVM_OBJDUMP`. `dump.py` writes to `./dumps/<build>` by default and runs without a reference dump.
- `refresh.py` no longer builds one particular kext: it prints the verdict, sets its exit status (0, 3, 4) and runs the build command given after `--`.
- `linkcheck.py --help`.
- Tested on macOS 26.7.1 (25G241), x86_64.
