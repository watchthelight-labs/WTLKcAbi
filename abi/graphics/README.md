# Graphics baselines

Made by `gfxdump.py` on a Mac, one folder per build.

The baselines of 20G1443, 21H1320, 22H730, 23J631, 24H32 and 25G241 were made before `kcfile.py` read the cache level of a pointer. In them:

- A vtable slot of a system collection class that points into the boot collection (the `OSObject` slots 4 to 8 and the other kernel virtuals) is a bare `0x...` number or carries the wrong name.
- Only the slot count and the slots that name a method of the class itself can be trusted.
- The method lists and the instance sizes are not affected.

To make them again, on a Mac with that macOS version (the old files are replaced in place, `git diff` shows what moved):

    python3 gfxdump.py --out abi/graphics/<build>

Run it once for each of the six builds. After that no `*.vtable.txt` should name a data symbol such as `_CAIL_...`, and the `OSObject` slots of `IOAccelContext2` should read like those of `IOSurfaceRoot`.
