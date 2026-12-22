#!/usr/bin/env python3
# <wtl> project: kcabi | file: tests/test_kcfile.py | author: watchthelight </wtl>
# SPDX-License-Identifier: ISC
# kcfile.py against two tiny collections that this file writes itself: a boot one (level 0) and a system one (level 1)
# whose vtable points into both. Needs no Mac and no kernel collection.  python3 tests/test_kcfile.py
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from kcfile import KC  # noqa: E402

BOOT, SYSTEM = 0xffffff8000200000, 0xffffff8002000000


def collection(base, symbols, words=()):
    """a fileset header with one segment that maps the whole file at base, a symbol table, and 8-byte words at 0x100.
    symbols: {name: offset from base}"""
    strings, table = b'\0', b''
    for name, off in symbols.items():
        table += struct.pack('<IBBHQ', len(strings), 0x0f, 1, 0, base + off)
        strings += name.encode() + b'\0'
    symoff = 0x200
    size = symoff + len(table) + len(strings)
    head = struct.pack('<8I', 0xfeedfacf, 0x01000007, 3, 12, 2, 72 + 24, 0, 0)
    head += struct.pack('<II16sQQQQiiII', 0x19, 72, b'__TEXT', base, size, 0, size, 7, 5, 0, 0)
    head += struct.pack('<6I', 2, 24, symoff, len(symbols), symoff + len(table), len(strings))
    data = head.ljust(0x100, b'\0') + b''.join(struct.pack('<Q', w) for w in words)
    return data.ljust(symoff, b'\0') + table + strings


def main():
    fails = []

    def expect(name, got, want):
        ok = got == want
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print('  got  %r\n  want %r' % (got, want))

    with tempfile.TemporaryDirectory() as tmp:
        def write(name, data):
            path = os.path.join(tmp, name)
            with open(path, 'wb') as fh:
                fh.write(data)
            return path

        boot = KC(write('boot.kc', collection(BOOT, {'__ZN8OSObject7releaseEi': 0x3000, '__Zother': 0x4000})))
        # a vtable at 0x100 of the system collection: a boot slot, its own slot, a level 2 word, an absolute pointer
        words = [0, 0, 0x3000, 1 << 30 | 0x400, 2 << 30 | 0x500, BOOT + 0x4000]
        raw = collection(SYSTEM, {'__ZTV3Sys': 0x100, '__ZN3Sys3runEv': 0x400, '__Zend': 0x100 + 8 * len(words)}, words)
        alone = KC(write('system-alone.kc', raw))
        system = KC(write('system.kc', raw), below=[boot])
        try:
            expect('boot base', boot.base, BOOT)
            expect('a collection alone reads every level against its own base', alone.ptr(0x3000), SYSTEM + 0x3000)
            expect('level 0 points into the boot collection', system.ptr(0x3000), BOOT + 0x3000)
            expect('level 1 stays in the system collection', system.ptr(1 << 30 | 0x400), SYSTEM + 0x400)
            expect('a level without a collection below is the collection itself', system.ptr(2 << 30 | 0x500), SYSTEM + 0x500)
            expect('only the low 30 bits are the offset', system.ptr(1 << 30 | 0x3fffffff), SYSTEM + 0x3fffffff)
            expect('an absolute address is kept', system.ptr(BOOT + 0x4000), BOOT + 0x4000)
            expect('zero stays zero', system.ptr(0), 0)
            vt = system.vtable('Sys')
            expect('vtable slot names', [(i, nm) for i, _raw, _t, nm in vt],
                   [(0, '-'), (1, '-'), (2, '__ZN8OSObject7releaseEi'), (3, '__ZN3Sys3runEv'),
                    (4, '%#x' % (SYSTEM + 0x500)), (5, '__Zother')])
            expect('without the boot collection the slot is named wrongly', [nm for *_x, nm in KC(
                write('s2.kc', raw)).vtable('Sys')][2], '%#x' % (SYSTEM + 0x3000))
        finally:
            for kc in (boot, alone, system):
                kc.d.close()
                kc._f.close()
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
