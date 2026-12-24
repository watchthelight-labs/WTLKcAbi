#!/usr/bin/env python3
# <wtl> project: kcabi | file: tests/test_linkcheck.py | author: watchthelight </wtl>
# linkcheck.main() with the collection, nm and the kext replaced by small stand-ins, to test what it does with
# --own-lib. Needs no Mac and no kernel collection.  python3 tests/test_linkcheck.py
import contextlib
import io
import os
import sys
import plistlib
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import linkcheck  # noqa: E402
from test_objcheck import macho  # noqa: E402

LILU = 'as.vit9696.Lilu'


def main():
    fails = []

    def expect(name, result, code, *texts, absent=()):
        ok = result[0] == code and all(t in result[1] for t in texts) and not any(t in result[1] for t in absent)
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print(result[1])

    with tempfile.TemporaryDirectory() as tmp:
        lilu = os.path.join(tmp, 'lilu.txt')
        with open(lilu, 'w') as fh:
            fh.write('__ZN4Lilu3fooEv\n_lilu_call\n')
        state = {}
        linkcheck.KC = lambda path: None
        linkcheck.exported = lambda kc: {'_IOLog': 'com.apple.kernel.iokit'}
        real_exe_of = linkcheck.exe_of
        linkcheck.exe_of = lambda k: real_exe_of(k) if k.startswith(tmp) else ('exe', {'OSBundleLibraries': state['declared']})
        linkcheck.undefined_of = lambda k: sorted(state['undefined'])

        def run(declared, undefined, *args):
            state['declared'], state['undefined'] = declared, undefined
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = linkcheck.main(['x.kext', *args])
            return code, out.getvalue() + err.getvalue()

        lib = {LILU: '1.0', 'com.apple.kpi.iokit': '20.0'}
        expect('no own library, a missing symbol fails', run({}, ['_IOLog', '_lilu_call']), 1, '_lilu_call', 'link check FAILED')
        expect('a symbol that the own library exports', run(lib, ['_IOLog', '_lilu_call'], '--own-lib', LILU + '=' + lilu), 0,
               'exported by %s, which is not in the collection: 1' % LILU, 'link check ok', absent=['not exported'])
        expect('a typo is not hidden by the own library', run(lib, ['_IOLog', '_lilu_call', '__ZN4Fake3fooEv'], '--own-lib', LILU + '=' + lilu),
               1, '    __ZN4Fake3fooEv', 'link check FAILED', absent=['    _lilu_call'])
        expect('a library the kext does not declare provides nothing', run({}, ['_lilu_call'], '--own-lib', LILU + '=' + lilu), 1,
               '    _lilu_call', 'link check FAILED')
        expect('without a list nothing can be checked, and it says so', run(lib, ['__ZN4Fake3fooEv'], '--own-lib', LILU), 0,
               '1 of them are not checked', 'BUNDLE_ID=PATH', 'link check ok')
        expect('a list for one library leaves the other unchecked', run({LILU: '1.0', 'org.example.Core': '1.0'}, ['_lilu_call', '_core_call'],
                                                                      '--own-lib', LILU + '=' + lilu, 'org.example.Core'), 0,
               '    _core_call', '1 of them are not checked', absent=['    _lilu_call'])
        # the other forms of PATH: a Mach-O file, a .kext folder, a name that is neither, a missing file
        macho_path = os.path.join(tmp, 'Lilu')
        with open(macho_path, 'wb') as fh:
            fh.write(macho({'_lilu_call': (1, 0)}, [], []))
        kext = os.path.join(tmp, 'Lilu.kext')
        os.makedirs(os.path.join(kext, 'Contents', 'MacOS'))
        with open(os.path.join(kext, 'Contents', 'Info.plist'), 'wb') as fh:
            plistlib.dump({'CFBundleExecutable': 'Lilu'}, fh)
        with open(os.path.join(kext, 'Contents', 'MacOS', 'Lilu'), 'wb') as fh:
            fh.write(macho({'_lilu_call': (1, 0)}, [], []))
        junk = os.path.join(tmp, 'exports.lst')
        with open(junk, 'w') as fh:
            fh.write('_lilu_call\n')
        for what, path in (('a Mach-O file', macho_path), ('a .kext folder', kext)):
            expect('PATH is ' + what, run(lib, ['_lilu_call'], '--own-lib', LILU + '=' + path), 0,
                   'exported by %s' % LILU, 'link check ok')
            expect('PATH is %s, a typo still fails' % what, run(lib, ['_lilu_call', '__ZN4Fake3fooEv'], '--own-lib', LILU + '=' + path),
                   1, '    __ZN4Fake3fooEv', 'link check FAILED')
        expect('PATH is no Mach-O and not a .txt: an error, no traceback', run(lib, ['_lilu_call'], '--own-lib', LILU + '=' + junk), 2,
               'not an x86_64 Mach-O', absent=['Traceback'])
        expect('PATH does not exist: an error, no traceback', run(lib, ['_lilu_call'], '--own-lib', LILU + '=' + os.path.join(tmp, 'none.kext')),
               2, 'none.kext', absent=['Traceback'])
        expect('PATH is wrong and nothing is missing: still an error', run(lib, ['_IOLog'], '--own-lib', LILU + '=' + os.path.join(tmp, 'none.kext')),
               2, 'none.kext', absent=['Traceback', 'link check ok'])
        expect('PATH is good and nothing is missing: ok', run(lib, ['_IOLog'], '--own-lib', LILU + '=' + lilu), 0, 'link check ok')
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
