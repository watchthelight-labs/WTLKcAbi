# WTLKcAbi

Renamed from `kcabi` on 2026-10-31; the command is still `kcabi`. Old links redirect here.

Read-only Python tools for the x86_64 kernel collections of macOS 11 and later (`BootKernelExtensions.kc`, a Mach-O `MH_FILESET`). They answer the questions you hit when you write a kext for a Hackintosh against private Apple classes: will this kext link, what are the vtable slots and instance sizes of an Apple class on this build, and what changed in them after a macOS update.

Nothing here writes to the system. The collection is opened read-only with `mmap`; the only files written are the outputs you name and a cache of carved Mach-O copies.

## The tools

| File | What it does |
|---|---|
| `linkcheck.py` | Checks a built kext's undefined symbols against the collection: each one must be exported by the kernel or by a bundle the kext lists in `OSBundleLibraries`. |
| `objcheck.py` | The same question without a Mac: checks the object files of a kext against the export lists Apple publishes with every xnu release, macOS 10.15 to 26 in one run, and against the class dumps in `abi/`. |
| `kextbuild.py` | Builds a kext's object files without a Mac from a small JSON or TOML description (clang or zig, MacKernelSDK), builds them a second time to prove that the bytes are the same, and runs the `objcheck.py` check on them: which KPI provides each import, and what is missing, undeclared or private, per macOS version. |
| `kcfile.py` | The reader the others are built on: fileset entries, symbols, vtables, chained pointers, MetaClass instance sizes, carving one entry out for `llvm-objdump`. |
| `disasm.py` | Intel-syntax disassembly of one function through `llvm-objdump`, with symbol names and C strings added as notes, plus a normaliser so two builds can be diffed. |
| `dump.py` | Writes the ABI facts of IO80211Family, IOSkywalkFamily, corecapture and the Broadcom Wi-Fi kexts for one build: vtables, method lists, instance sizes, the apple80211 GET/SET request tables, the WCL event subscriber tables and the disassembly of a list of functions. |
| `compare.py` | Diffs two dumps: size changes, vtable slots that moved, request IDs whose handler changed, and which functions changed (with the field offsets, virtual-call slots and callees that differ). |
| `genhdr.py` | Turns a dump into slot-exact C++ headers for the private IO80211 / IOSkywalk classes a native Wi-Fi driver subclasses, and checks them by compiling a probe subclass with clang and comparing its vtable layout slot by slot with Apple's. |
| `refresh.py` | The after-update command: dump the new build, compare it with the build your kext was verified on, print a verdict (unchanged, relayout, review), optionally run your build script. |
| `gfxdump.py` | The graphics-side ABI of one build (IOAcceleratorFamily2, IOGraphicsFamily, IOSurface): vtables, method lists and instance sizes from both kernel collections, in `dump.py`'s layout so `compare.py` diffs builds. Baselines in `abi/graphics/<build>`; those made before the cache level was read (up to 2026-12-22) have unresolved or wrong names in the inherited slots, see `abi/graphics/README.md`. |
| `functions-extra.txt` | Extra functions `dump.py` disassembles on every build (mangled names, a trailing `*` is a prefix). |

`linkcheck.py`, `objcheck.py`, `kextbuild.py`, `kcfile.py` and `disasm.py` are general. `dump.py`, `compare.py`, `genhdr.py` and `refresh.py` were written for a native IO80211 front end (the Wi-Fi menu part of the MT7925 driver [WTLWireless](https://github.com/watchthelight-labs/WTLWireless)); their class lists are at the top of each file and are easy to change for other families.

## Examples

### Will my kext link?

```
python3 linkcheck.py out/MyDriver.kext
python3 linkcheck.py out/MyPlugin.kext --own-lib as.vit9696.Lilu=Lilu.kext
```

Output for a Lilu plugin. The lines up to `com.apple.kernel` were captured on macOS 26.7.1; the `exported by` line is the shape the current code prints, taken from `tests/test_linkcheck.py`, not captured on a Mac:

```
LegionCpuPower.kext: 327 undefined symbols, collection BootKernelExtensions.kc
  com.apple.iokit.IOACPIFamily                    1  ok
  com.apple.iokit.IOPCIFamily                     2  ok
  com.apple.kernel                              316  ok
  exported by as.vit9696.Lilu, which is not in the collection: 8
link check ok
```

Exit status 1 when a symbol is exported by nobody, or by a bundle the kext does not declare (that line says `NOT IN OSBundleLibraries`). Exit status 2 when an `--own-lib` PATH cannot be read. Lilu and other kexts OpenCore injects next to yours are not in the collection, so name them with `--own-lib BUNDLE_ID=PATH`, where PATH is the library's `.kext`, its Mach-O file or a `.txt` file of its exported names, one per line: the symbols it exports are listed, and any other missing symbol still fails the check. A bare `--own-lib BUNDLE_ID` has nothing to check against, so every missing symbol is listed instead of failing, and the count is printed. `--baseline OTHER.kext` takes a kext you know loads; symbols it lacks too are reported as expected. `--kc PATH` checks against another collection, for example one copied from a different macOS build.

### Will it link on the other macOS versions?

`objcheck.py` runs on Linux, Windows and macOS. It needs the object files, not a finished kext, so a clang that can only compile for macOS is enough (`clang -target x86_64-apple-macos11 -mkernel ...` or `zig cc -target x86_64-macos.11`, with [MacKernelSDK](https://github.com/acidanthera/MacKernelSDK) for the headers).

```
python3 objcheck.py --fetch
python3 objcheck.py kext/Info.plist out/obj/*.o --sdk MacKernelSDK --abi abi/graphics
```

Output for a kext that forgot one line in its `Info.plist`:

```
439 imports, macOS 15: 6, macOS 26: 6
   146 found in the class dumps: IOFramebuffer, IONDRVFramebuffer
     2 from family kexts, by their SDK header: com.apple.iokit.IOPCIFamily
  _absolutetime_to_nanoseconds: undeclared (com.apple.kpi.mach) on 15 26
  ...
import check FAILED
```

`missing` is the serious one: nothing exports the symbol on that macOS version. `undeclared` stops `kmutil`; OpenCore ignores `com.apple.kpi` entries when it links into a kernel collection and loads such a kext anyway. `private` means that only `com.apple.kpi.private` exports the symbol. The kernel accepts that bundle from Apple's own kexts only, so declaring it does not help (objcheck warns about it): call a public function, or look the address up at run time, in a Lilu plugin with `patcher.solveSymbol`. A symbol that only a vtable refers to is no error, because the loader fills that slot from the parent class. C symbols of family kexts are in no list and are printed as `unverified`: run `linkcheck.py` on a Mac for those. `python3 tests/test_objcheck.py` tests it.

### Build a kext and check it, without a Mac

`kextbuild.py` does the compile step for you. One file per kext says which sources, flags and `Info.plist` belong to it (JSON, or TOML with the same keys):

```json
{
  "name": "LegionHybrid",
  "info_plist": "kext/Info.plist",
  "sources": ["kext/legionhybrid.cpp"],
  "min_macos": "11.0",
  "flags": ["-Wno-overloaded-virtual", "-Werror"]
}
```

```
python3 objcheck.py --fetch --lists xnu
git clone https://github.com/acidanthera/MacKernelSDK
python3 kextbuild.py legionhybrid.json --sdk MacKernelSDK --lists xnu --abi abi/graphics --imports --repro
```

It downloads nothing itself. The export lists come from `objcheck.py --fetch`, MacKernelSDK from its repository, and the compiler is `zig` (`zig cc`) or `clang`, whichever is on `PATH`; `--cc` picks one. The objects, `imports.tsv` (every import, and for each macOS version the KPI that provides it or the state) and `report.json` go to `kextbuild-out/<name>/`. A description may list other kexts that are loaded next to this one (`own`), a deployment target, include folders and defines; `python3 kextbuild.py --help` lists the keys. A pattern or a variable that names nothing is an error.

A kext that calls a private symbol, and one that forgets a KPI in its `Info.plist`:

```
== private: 1 objects, 0 failed, 0 warnings
  2 imports, macOS 10.15: 1, macOS 11: 1, ... macOS 26: 1
  _thread_call_cancel_wait: private on 10.15 11 12 13 14 15 26
import check FAILED
== forgot-kpi: 1 objects, 0 failed, 0 warnings
  _thread_call_allocate: undeclared (com.apple.kpi.mach) on 10.15 11 12 13 14 15 26
import check FAILED
```

`--repro` builds every object a second time and compares the bytes. They are the same from any folder: the compiler runs in the folder of the description with relative paths and `-ffile-prefix-map`, and `__DATE__`, `__TIME__` and `__TIMESTAMP__` are fixed, because Lilu's headers read them. Keep the description in the folder that holds the sources. Without these flags the same source built in two folders differs in the `__FILE__` string. An object that differs is named, with the first byte that differs and the text around it. Exit status 3.

One thing it warns about: `-D__ACIDANTHERA_MAC_SDK=1` without `--sdk`. That define is the guard in Lilu's headers, and it is meant to stop a build against headers other than MacKernelSDK's.

What it cannot see: a vtable slot that is in the wrong place. `objcheck.py` knows only which symbols a vtable refers to, not their order, so a header that misses a virtual passes. Only the loader on a Mac, or a comparison with a `kmutil` auxiliary collection, shows that.

### Look at a class

```python
import sys; sys.path.insert(0, '/path/to/kcabi')
from kcfile import KC
from disasm import Disassembler

kc = KC('/System/Library/KernelCollections/BootKernelExtensions.kc')
hex(kc.metaclass_size('IO80211Controller'))       # '0x128' on 25G241
for slot, raw, target, name in kc.vtable('IO80211Controller')[:12]:
    print(slot, name)

dis = Disassembler(kc, '/tmp/kcabi-cache')
print('\n'.join(dis.function(kc.find('__ZN17IO80211Controller5startEP9IOService'))))
```

### Dump one build, compare two

```
python3 dump.py                                   # -> ./dumps/<build>
python3 dump.py --ref ~/src/ga403wm-hackintosh/abi/native-wifi/24H32 --out dumps/25G241
python3 compare.py dumps/24H32 dumps/25G241       # -> dumps/25G241/compare/summary.txt
```

A dump of 25G241 takes about 8 seconds and is 4 MB. `--ref` points at an older dump whose disassembled functions are dumped again under the same names (renamed ones are matched by their qualified name); without it only `functions-extra.txt` and the MetaClass constructors are disassembled.

### Headers and the update check

```
python3 genhdr.py gen   dumps/25G241 include/abi --iface-class MyWlanIf --impl src/MyWlanIf.cpp
python3 genhdr.py check dumps/25G241 include/abi
python3 genhdr.py check-native dumps/25G241 MyWlanIf AppleBCMWLANSkywalkInterface src/MyWlanIf.cpp -- <your clang flags>
python3 refresh.py --old 25G241 -- ./build.sh    # after a macOS update, on the updated system
```

`check` prints one line per class (`slots apple=... clang=... mismatches=0`) and ends with `headers verified`. `refresh.py` exits 0 when the ABI is unchanged, 3 when slots or sizes moved, 4 when the request tables or a watched function changed. The stub file `genhdr.py gen` writes (`iface_stubs.inc`) uses the `MTK_IFACE_DECLS` / `MTK_IFACE_DEFS` macros and the `nativeCall` hook of the MT7925 driver; change `render_stubs()` if your driver routes requests differently.

## Requirements

- Python 3.9 or later (the one in the Xcode Command Line Tools is fine). Standard library only.
- The Command Line Tools for `nm` (link check), `clang++`, `c++filt` and the Kernel.framework headers (genhdr).
- `llvm-objdump` for `disasm.py`, `dump.py` and `refresh.py`. It is looked up in `$LLVM_OBJDUMP`, then the MacPorts llvm-20 paths `/opt/local/libexec/llvm-20/bin/llvm-objdump` and `/opt/local/bin/llvm-objdump-mp-20`. Other LLVM builds should work if you point `LLVM_OBJDUMP` at them; only MacPorts llvm 20 has been tested.
- x86_64 collections only. Apple Silicon kernel caches use a different pointer format and are not handled.

Environment variables, all optional:

| Variable | Used by | Default |
|---|---|---|
| `KCABI_KC` | linkcheck.py | `/System/Library/KernelCollections/BootKernelExtensions.kc` |
| `LLVM_OBJDUMP` | disasm.py | the MacPorts paths above |
| `KCABI_CACHE` | dump.py | `~/.cache/kcabi` (carved copies, about 320 MB for one build) |
| `KCABI_REF` | dump.py | none |
| `KCABI_DUMPS` | refresh.py | `./dumps` |
| `KCABI_ROOT` | genhdr.py | the current directory (generated headers name their dump relative to it) |

## Status

Tested on macOS 26.7.1 (25G241), x86_64, on a Hackintosh (Lenovo Legion 5 15IAX10, OpenCore 1.0.8), Python 3.9.6, MacPorts llvm 20:

- `linkcheck.py` on a Lilu plugin: passes with `--own-lib as.vit9696.Lilu` (the bare form), fails without it on the 8 Lilu symbols, as it should.
- `dump.py` of 25G241: 48 vtables, 329 instance sizes, 417 functions. Comparing it with an earlier dump of the same build gives 418 identical functions and no differences.
- `genhdr.py gen` and `check` on that dump: the 9 headers verify, and they match the headers the MT7925 native driver builds against.
- `refresh.py` from a macOS 15 (24H32) dump to 25G241: verdict review (request tables grew from 561 to 586 IDs, Skywalk classes grew by 0x10 bytes).
- `dump.py` and `compare.py` on macOS 26.7.2 (25G332), on a boot kernel collection rebuilt from Apple's delta OTA before the update was installed: instance sizes, vtables and the ioctl dispatch tables unchanged from 25G241. The MT7925 native driver built on that result came up on the real 25G332 on 2026-10-28.

`kextbuild.py` ran on Windows with zig 0.16 as the compiler and MacKernelSDK 3f75008, against the export lists of xnu 6153 to 12377. It builds a kext in 0.2 to 0.7 s (18 objects of WTLWireless: 1.8 s) and gave identical objects from two folders. Of four import errors that were found in the Legion kexts by hand, it names all four from the old sources: `_strnstr` and `_thread_call_cancel_wait` (private only), `com.apple.kpi.mach` missing in one `Info.plist` and `com.apple.kpi.unsupported` in another. The clang command line was not run (only zig was available), and no kext built here has been loaded on a Mac.

The `--own-lib BUNDLE_ID=PATH` form, the `private` state of `objcheck.py` and the cache level in `kcfile.py` are tested only against synthetic files (`tests/`), not on a Mac.

Only one machine and three builds have been through it. Reports from other builds are welcome (see CONTRIBUTING.md).

## How it works

How the collection is parsed, how vtables and sizes are read, and how the link check decides: [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md).

## Credits

- **ga403wm-hackintosh** (thanhnndev and contributors, BSD-3-Clause-Clear): the method of reading a kernel collection (`tools/kc.py`, `docs/IO80211-ABI-2.md`), the link check idea (`tools/check_kext_links.py`), and the header generation method and return type tables in `genhdr.py` (`tools/io80211_abi.py`, `gen_io80211_header.py`, `io80211_check.py`, `gen_native_iface.py`, `check_native_slots.py`). See [NOTICE.md](NOTICE.md).

## Licence

ISC, see [LICENSE](LICENSE). `genhdr.py` adapts code from ga403wm-hackintosh, which is BSD-3-Clause-Clear; that licence is in `LICENSES/` and applies to the adapted parts as well.
