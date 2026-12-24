#!/usr/bin/env python3
# <wtl> project: kcabi | file: tests/test_objcheck.py | author: watchthelight </wtl>
# SPDX-License-Identifier: ISC
# objcheck.py against small Mach-O objects and export lists that this file writes itself: one kext that must pass and
# one case for every way to fail. Needs no compiler, no Mac and no network.  python3 tests/test_objcheck.py
import contextlib
import io
import os
import plistlib
import struct
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import objcheck  # noqa: E402


def macho(defined, undefined, refs, weak=()):
    """an MH_OBJECT with __text (section 1) and __const (section 2), 64 bytes each.
    defined: {name: (section, address)}, refs: [(section, offset, undefined name)]"""
    names = list(defined) + list(undefined)
    strings, where = b'\0', {}
    for n in names:
        where[n] = len(strings)
        strings += n.encode() + b'\0'
    relocs = {1: [], 2: []}
    for sect, offset, name in refs:
        relocs[sect].append(struct.pack('<iI', offset, names.index(name) | 1 << 27))
    head = 32 + 72 + 2 * 80 + 24
    r1, r2 = b''.join(relocs[1]), b''.join(relocs[2])
    symoff = head + 128 + len(r1) + len(r2)
    table = b''.join(struct.pack('<IBBHQ', where[n], 0x0f, s, 0, a) for n, (s, a) in defined.items())
    table += b''.join(struct.pack('<IBBHQ', where[n], 0x01, 0, 0x40 if n in weak else 0, 0) for n in undefined)
    sect = lambda name, seg, addr, off, reloff, n: struct.pack('<16s16sQQ8I', name, seg, addr, 64, off, 0, reloff, n, 0, 0, 0, 0)
    return (struct.pack('<8I', 0xfeedfacf, 0x01000007, 3, 1, 2, 72 + 160 + 24, 0, 0)
            + struct.pack('<II16sQQQQiiII', 0x19, 72 + 160, b'', 0, 128, head, 128, 7, 7, 2, 0)
            + sect(b'__text', b'__TEXT', 0, head, head + 128, len(relocs[1]))
            + sect(b'__const', b'__DATA', 64, head + 64, head + 128 + len(r1), len(relocs[2]))
            + struct.pack('<6I', 2, 24, symoff, len(names), symoff + len(table), len(strings))
            + b'\0' * 128 + r1 + r2 + table + strings)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as fh:
        fh.write(data)
    return path


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = objcheck.main(list(args))
    return code, out.getvalue() + err.getvalue()


def main():
    fails = []

    def expect(name, result, code, *texts, absent=()):
        ok = result[0] == code and all(t in result[1] for t in texts) and not any(t in result[1] for t in absent)
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print(result[1])

    with tempfile.TemporaryDirectory() as tmp:
        j = lambda *p: os.path.join(tmp, *p)
        for version, tag in objcheck.RELEASES:
            write(j('xnu', 'lists', tag, 'IOKit.exports'), b'_IOLog\n__ZN9IOService5startEPS_\n__ZN8IOFamily*\n'
                  + (b'_old_call\n' if version != '26' else b'') + (b'_new_call\n' if version in ('15', '26') else b''))
            write(j('xnu', 'lists', tag, 'Mach.exports'), b'# comment\n_mach_absolute_time\n_vm_map:_vm_map_external\n')
            write(j('xnu', 'lists', tag, 'Mach.arm64.exports'), b'_arm_only\n')
            write(j('xnu', 'lists', tag, 'Private.exports'), b'_private_only\n_in_both\n')
            write(j('xnu', 'lists', tag, 'Libkern.exports'), b'_in_both\n')
        plist = lambda name, ident='org.example.kext', **libs: write(j(name), plistlib.dumps({
            'CFBundleIdentifier': ident, 'OSBundleLibraries': {k.replace('_', '.'): v for k, v in libs.items()}}))
        both = plist('both.plist', com_apple_kpi_iokit='20.0', com_apple_kpi_mach='20.0')
        family = plist('family.plist', com_apple_kpi_iokit='24.0', com_apple_kpi_mach='24.0', com_apple_iokit_IOThing='1.0')
        lists = ('--lists', j('xnu'))
        own = {'_mine': (1, 0), '__ZTV7MyClass': (2, 64)}
        obj = lambda name, undefined, refs, weak=(): write(j(name), macho(own, undefined, refs, weak))

        good = obj('good.o', ['_IOLog', '_mach_absolute_time', '_vm_map', '__ZN8IOFamily3runEv'],
                   [(1, 0, '_IOLog'), (1, 4, '_mach_absolute_time'), (1, 8, '_vm_map'), (1, 12, '__ZN8IOFamily3runEv')])
        expect('a clean kext passes on every release', run(both, good, *lists), 0, 'macOS 11: ok', 'macOS 26: ok')
        expect('the oldest release comes from the plist', run(family, good, *lists), 0, 'macOS 15: ok', absent=['macOS 14'])

        bad = obj('bad.o', ['_nowhere'], [(1, 0, '_nowhere')])
        expect('a call to nothing fails', run(both, bad, *lists), 1, '_nowhere: missing on 11 12 13 14 15 26')
        expect('an arm64 export does not count', run(both, obj('arm.o', ['_arm_only'], [(1, 0, '_arm_only')]), *lists), 1,
               '_arm_only: missing')
        only = plist('only.plist', com_apple_kpi_iokit='20.0')
        expect('a KPI missing from the plist fails', run(only, good, *lists), 1,
               '_mach_absolute_time: undeclared (com.apple.kpi.mach) on 11')
        priv = obj('priv.o', ['_private_only', '_in_both'], [(1, 0, '_private_only'), (1, 4, '_in_both')])
        expect('a private KPI symbol is its own state', run(both, priv, *lists), 1,
               '_private_only: private on 11 12 13 14 15 26', 'only Apple\'s kexts may declare it',
               absent=['undeclared (com.apple.kpi.private)', 'warning'])
        withpriv = plist('priv.plist', com_apple_kpi_iokit='20.0', com_apple_kpi_private='20.0')
        expect('declaring the private KPI does not help and is warned about', run(withpriv, priv, *lists), 1,
               '_private_only: private on 11', 'warning: ' + withpriv + ' declares com.apple.kpi.private')
        both_lists = obj('both_lists.o', ['_in_both'], [(1, 0, '_in_both')])
        expect('a symbol that a public list also exports is no private one', run(plist('libkern.plist', com_apple_kpi_libkern='20.0'),
               both_lists, *lists), 0, 'macOS 11: ok', absent=['private'])
        expect('and without its public KPI it is undeclared', run(both, both_lists, *lists), 1,
               '_in_both: undeclared (com.apple.kpi.libkern)')
        apple = plist('apple.plist', 'com.apple.driver.Thing', com_apple_kpi_iokit='20.0', com_apple_kpi_private='20.0')
        expect("Apple's own kext may import the private KPI", run(apple, priv, *lists), 1,
               '_in_both: undeclared (com.apple.kpi.libkern)', absent=['_private_only', 'warning'])
        expect('a quiet kext prints no warning', run(both, good, *lists), 0, absent=['warning'])
        gone = obj('gone.o', ['_old_call', '_new_call'], [(1, 0, '_old_call'), (1, 4, '_new_call')])
        expect('a symbol that one release dropped', run(both, gone, *lists), 1, '_old_call: missing on 26\n',
               '_new_call: missing on 11 12 13 14\n')
        expect('the range leaves that release out', run(both, gone, *lists, '--from', '15', '--to', '15'), 0, 'macOS 15: ok')

        slot = '__ZN8IOParent4slotEv'
        expect('a vtable slot alone is no error', run(both, obj('slot.o', [slot], [(2, 16, slot)]), *lists), 0, '1 vtable slots only')
        expect('the same name called from code is', run(both, obj('call.o', [slot], [(2, 16, slot), (1, 0, slot)]), *lists), 1,
               slot + ': missing (IOParent)')
        expect('a weak import may be absent', run(both, obj('weak.o', ['_maybe'], [(1, 0, '_maybe')], ['_maybe']), *lists), 0,
               '1 weak and absent')

        write(j('sdk', 'Headers', 'IOKit', 'pci', 'IOPCIDevice.h'), b'class __exported IOPCIDevice : public IOService {};\nclass IOPCIBridge;\n')
        pci = obj('pci.o', ['__ZN11IOPCIDevice6enableEv'], [(1, 0, '__ZN11IOPCIDevice6enableEv')])
        expect('a family class without its bundle fails', run(both, pci, *lists, '--sdk', j('sdk')), 1,
               'undeclared (com.apple.iokit.IOPCIFamily)')
        withpci = plist('pci.plist', com_apple_kpi_iokit='20.0', com_apple_iokit_IOPCIFamily='1.0')
        expect('and passes with it', run(withpci, pci, *lists, '--sdk', j('sdk')), 0, '1 from family kexts')
        expect('a C symbol of a family is reported, not failed', run(family, obj('c.o', ['_gThing'], [(1, 0, '_gThing')]), *lists), 0,
               '1 unverified: _gThing')

        for build, text in (('24A1', b'0x0\t__ZN9IOPrivate3oldEv\n'), ('25A1', b'0x0\t__ZN9IOPrivate3oldEv\n'),
                            ('25G9', b'0x0\t__ZN9IOPrivate3newEv\n')):
            write(j('abi', build, 'IOPrivate.methods.txt'), text)
        old = obj('old.o', ['__ZN9IOPrivate3oldEv', '__ZTV9IOPrivate'], [(1, 0, '__ZN9IOPrivate3oldEv'), (1, 4, '__ZTV9IOPrivate')])
        expect('a private method that a newer build dropped', run(family, old, *lists, '--abi', j('abi')), 1,
               '__ZN9IOPrivate3oldEv: missing (IOPrivate) on 26\n', absent=['__ZTV'])

        lilu = write(j('lilu.txt'), b'_lilu_call\n')
        plugin = obj('plugin.o', ['_lilu_call'], [(1, 0, '_lilu_call')])
        expect('a kext injected next to it', run(plist('lilu.plist', com_apple_kpi_iokit='20.0', as_vit9696_Lilu='1.0'), plugin,
                                                *lists, '--own', 'as.vit9696.Lilu=' + lilu), 0, '1 from kexts injected next to it')
        expect('and undeclared', run(both, plugin, *lists, '--own', 'as.vit9696.Lilu=' + lilu), 1, 'undeclared (as.vit9696.Lilu)')

        fat = write(j('fat.o'), struct.pack('>7I', 0xcafebabe, 1, 0x01000007, 3, 4096, 0, 12).ljust(4096, b'\0') + open(bad, 'rb').read())
        expect('the x86_64 slice of a fat file', run(both, fat, *lists), 1, '_nowhere: missing')
        expect('no Mach-O file', run(both, write(j('junk.o'), b'hello'), *lists), 2, 'not an x86_64 Mach-O file')
        expect('truncated object', run(both, write(j('short.o'), open(good, 'rb').read()[:200]), *lists), 2, 'objcheck:')
        expect('a plist that is not one', run(write(j('junk.plist'), b'<plist><dict>'), good, *lists), 2, 'objcheck:')
        expect('an --abi folder that is not there', run(both, good, *lists, '--abi', j('nodir')), 2, 'not a folder')
        expect('an --sdk folder that is not one', run(both, good, *lists, '--sdk', j('nodir')), 2, 'no Headers/IOKit')
        expect('--own without a bundle id', run(both, good, *lists, '--own', 'x'), 2, '--own needs BUNDLE_ID=')
        expect('no lists', run(both, good, '--lists', j('none')), 2, 'objcheck.py --fetch')
        expect('unknown version', run(both, good, *lists, '--from', '9'), 2, 'versions are')
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
