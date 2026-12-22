#!/usr/bin/env python3
# <wtl> project: kcabi | file: tests/test_kextbuild.py | author: watchthelight </wtl>
# SPDX-License-Identifier: ISC
# kextbuild.py on the small kexts in tests/fixtures/kextbuild: one that is fine, one that calls a private symbol, one that
# forgets a KPI, one that calls nothing that exists, one with a vtable slot only. The export lists are written here, so
# no network and no Mac are needed; the compiler is (zig or clang), and without one those tests are skipped.
#   python3 tests/test_kextbuild.py            run
#   python3 tests/test_kextbuild.py --update   write the expected output again, after a change that you checked by hand
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import kextbuild  # noqa: E402

FIX = os.path.join(HERE, 'fixtures', 'kextbuild')
CASES = [('good', 0), ('private', 1), ('forgot-kpi', 1), ('missing', 1), ('vtable', 0)]
LISTS = {'Libkern.exports': '_printf\n_lck_mtx_lock\n', 'Mach.exports': '_thread_call_allocate\n',
         'Private.exports': '_thread_call_cancel_wait\n'}


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = kextbuild.main(list(args))
    return code, out.getvalue() + err.getvalue()


def normal(text):
    """the same text on every compiler and every day: no hashes, no seconds"""
    return re.sub(r'  time: .*\n', '', re.sub(r'\b[0-9a-f]{16}\b', '<hash>', text.replace('\r\n', '\n')))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        fh.write(text)
    return path


def main():
    fails, update = [], '--update' in sys.argv

    def expect(name, result, code, *texts, absent=()):
        ok = result[0] == code and all(t in result[1] for t in texts) and not any(t in result[1] for t in absent)
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print(result[1])

    def check(name, ok, why=''):
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print(why)

    # the description files, which need no compiler
    toml = '# a kext\nname = "t"   # trailing comment\nsources = [\n  "a.c", \'b.c\',   # more\n]\nmin_macos = "11"\n\n[own]\n"as.example.Lib" = ["x.o"]\n'
    want = {'name': 't', 'sources': ['a.c', 'b.c'], 'min_macos': '11', 'own': {'as.example.Lib': ['x.o']}}
    check('the TOML reader reads the subset', kextbuild.parse_toml(toml) == want, kextbuild.parse_toml(toml))
    try:
        import tomllib
        check('and agrees with tomllib', tomllib.loads(toml) == want)
    except ImportError:
        print('skip the comparison with tomllib (Python before 3.11)')
    sys.modules['tomllib'] = None                                   # the reader of this file is used even on Python 3.11
    try:
        check('the reader of this file gives the same', kextbuild.parse_toml(toml) == want, kextbuild.parse_toml(toml))
    finally:
        del sys.modules['tomllib']
    sys.modules['tomllib'] = None
    try:
        kextbuild.parse_toml('name = "open\n')
        bad = False
    except kextbuild.Usage:
        bad = True
    finally:
        del sys.modules['tomllib']
    check('a string that is not closed is an error', bad)

    with tempfile.TemporaryDirectory() as tmp:
        j = lambda *p: os.path.join(tmp, *p).replace('\\', '/')
        for _v, tag in kextbuild.objcheck.RELEASES:
            for name, text in LISTS.items():
                write(j('xnu', 'lists', tag, name), text + ('_gone_in_11\n' if name == 'Mach.exports' and tag in ('xnu-6153.141.1', 'xnu-7195.141.2') else ''))
        lists = ('--lists', j('xnu'))
        desc = lambda case: os.path.join(FIX, case, 'kext.json')

        expect('no description is a usage error', run(*lists), 2, 'need a description file')
        expect('no export lists is a usage error', run(desc('good'), '--lists', j('nowhere')), 2, 'objcheck.py --fetch')
        write(j('d', 'typo.json'), json.dumps({'name': 'x', 'sources': ['a.c'], 'sourcs': []}))
        expect('a misspelled key is an error', run(j('d', 'typo.json'), *lists), 2, 'unknown key "sourcs"')
        write(j('d', 'nosrc.json'), json.dumps({'name': 'x', 'sources': ['nothing/*.c']}))
        expect('a pattern without a file is an error', run(j('d', 'nosrc.json'), *lists), 2, 'no such file')
        write(j('d', 'var.json'), json.dumps({'name': 'x', 'sources': ['${where}/a.c']}))
        expect('an unknown variable is an error', run(j('d', 'var.json'), *lists), 2, 'unknown ${where}')

        try:
            kextbuild.find_compiler(None)
        except kextbuild.Usage as e:
            print('skip the build tests: ' + str(e))
            return 0

        for case, code in CASES:
            result = run(desc(case), *lists, '--out', j('out'), '--imports', '--repro')
            got = normal(result[1])
            path = os.path.join(FIX, 'expected', case + '.txt')
            if update:
                write(path, got)
            with open(path, encoding='utf-8', newline='') as fh:
                check('%s: exit status %d and the expected output' % (case, code), result[0] == code and got == fh.read(),
                      '--- got\n' + got)
        check('a build leaves imports.tsv and report.json', all(os.path.exists(j('out', 'private', f)) for f in ('imports.tsv', 'report.json')))
        with open(j('out', 'private', 'imports.tsv'), encoding='utf-8') as fh:
            check('the table names the KPI of each import and the state of the others',
                  '_thread_call_allocate\tcom.apple.kpi.mach' in fh.read().replace('\r', ''))
        check('the scratch folder of --repro is gone', not os.path.exists(j('out', 'good', 'repro')))

        # the same kext from two folders gives the same bytes: no path, no date in the object
        for where in ('a', 'b' + os.sep + 'deeper'):
            shutil.copytree(os.path.join(FIX, 'good'), j(where, 'good'))
        hashes = []
        for where in ('a', 'b/deeper'):
            run(j(where, 'good', 'kext.json'), *lists, '--out', j('out-' + where.replace('/', '-')))
            with open(j('out-' + where.replace('/', '-'), 'good', 'report.json'), encoding='utf-8') as fh:
                hashes.append(json.load(fh)['objects'])
        check('two checkouts of one kext give identical objects', hashes[0] == hashes[1] and all(hashes[0].values()), hashes)
        data = open(j('out-a', 'good', 'src.c.o'), 'rb').read()
        check('and the path of the source is not in it', b'fixtures' not in data)
        check('nor the date of the build', b'Jan  1 1970 00:00:00' in data)

        # the check for a second build has to see a difference when there is one
        real, count = kextbuild.compile_one, [0]

        def flaky(job):
            res = real(job)
            count[0] += 1
            if count[0] > 1:
                with open(res[1], 'ab') as fh:
                    fh.write(b'\0stamp')
            return res
        kextbuild.compile_one = flaky
        try:
            expect('--repro names an object that differs', run(desc('good'), *lists, '--out', j('flaky'), '--repro'), 3,
                   'not reproducible: src.c.o: 6 bytes', 'not reproducible\n')
        finally:
            kextbuild.compile_one = real

        # a source that does not compile, and the guard of Lilu's headers
        write(j('broken', 'k.json'), json.dumps({'name': 'broken', 'sources': ['k.c']}))
        write(j('broken', 'k.c'), 'int f(void) { return undeclared_name; }\n')
        expect('a source that does not compile fails the build', run(j('broken', 'k.json'), *lists, '--out', j('out')), 1,
               '1 failed', 'undeclared_name', 'FAILED')
        guard = {'name': 'guard', 'sources': [os.path.join(FIX, 'good', 'src.c')], 'libraries': ['com.apple.kpi.libkern', 'com.apple.kpi.mach'],
                 'define': ['__ACIDANTHERA_MAC_SDK=1']}
        write(j('guard', 'k.json'), json.dumps(guard))
        expect('the guard of Lilu defined by hand is warned about', run(j('guard', 'k.json'), *lists, '--out', j('out')), 0,
               'warning: defines __ACIDANTHERA_MAC_SDK by hand')
        write(j('sdk', 'Headers', 'stub.h'), '/* MacKernelSDK */\n')
        expect('with the SDK headers it is quiet', run(j('guard', 'k.json'), *lists, '--out', j('out'), '--sdk', j('sdk')), 0,
               absent=['warning:'])
        guard['define'] = ['OTHER=1']
        write(j('guard', 'k.json'), json.dumps(guard))
        expect('another define is no warning', run(j('guard', 'k.json'), *lists, '--out', j('out')), 0, absent=['warning:'])

        # a relative --sdk has to mean the same for ${sdk} as for the headers
        good = os.path.join(FIX, 'good', 'src.c').replace('\\', '/')
        write(j('rel', 'k', 'k.json'), json.dumps({'name': 'rel', 'sources': [good], 'libraries': ['com.apple.kpi.libkern', 'com.apple.kpi.mach'],
                                                    'include': ['${sdk}/Headers']}))
        here = os.getcwd()
        os.chdir(j('rel'))
        try:
            shutil.copytree(j('sdk'), j('rel', 'sdk'))
            expect('a relative --sdk works in ${sdk}', run('k/k.json', *lists, '--out', j('out'), '--sdk', 'sdk'), 0, 'objects, 0 failed')
        finally:
            os.chdir(here)

        # two sources must not end up in one object file
        for name in ('a_b.c', 'a/b.c'):
            write(j('dup', name), 'int f_%s(void) { return 1; }\n' % re.sub(r'\W', '_', name))
        write(j('dup', 'k.json'), json.dumps({'name': 'dup', 'sources': ['a_b.c', 'a/b.c'], 'libraries': ['com.apple.kpi.libkern']}))
        expect('two sources with one object name', run(j('dup', 'k.json'), *lists, '--out', j('out')), 0, '2 objects')
        with open(j('out', 'dup', 'report.json'), encoding='utf-8') as fh:
            names = sorted(json.load(fh)['objects'])
        check('get two object files', len(names) == 2 and all(os.path.exists(j('out', 'dup', n)) for n in names), names)
        write(j('dup', 'one.json'), json.dumps({'name': 'one', 'sources': ['a_b.c'], 'libraries': ['com.apple.kpi.libkern']}))
        run(j('dup', 'one.json'), *lists, '--out', j('out'))
        check('and a lone source keeps its plain name', os.path.exists(j('out', 'one', 'a_b.c.o')))

        # a second build that fails is not a reproducible build
        real2, count2 = kextbuild.compile_one, [0]

        def breaks(job):
            res = real2(job)
            count2[0] += 1
            return res if count2[0] == 1 else (res[0], res[1], 1, 'k.c:1:1: error: stopped\n', res[4])
        kextbuild.compile_one = breaks
        try:
            expect('--repro reports a failing second build', run(desc('good'), *lists, '--out', j('brk'), '--repro'), 3,
                   'not reproducible: src.c.o: the second build failed', 'stopped')
        finally:
            kextbuild.compile_one = real2

        # check_from as a number
        write(j('num', 'k.json'), '{"name": "num", "sources": ["%s"], "libraries": ["com.apple.kpi.libkern", "com.apple.kpi.mach"], "check_from": 15}' % good)
        expect('check_from may be a number', run(j('num', 'k.json'), *lists, '--out', j('out')), 0, 'macOS 15: ok', absent=['macOS 14'])

        # a TOML description, a kext injected next to it, and the range of versions
        write(j('own', 'k.toml'), 'name = "own"\nsources = ["%s"]\nlibraries = ["com.apple.kpi.libkern", "as.example.Lib"]\ncheck_from = "15"\n'
              '[own]\n"as.example.Lib" = ["lib.txt"]\n' % os.path.join(FIX, 'missing', 'src.c').replace('\\', '/'))
        write(j('own', 'lib.txt'), '_no_such_symbol\n_gone_in_11\n')
        expect('a TOML description and a symbol from an injected kext', run(j('own', 'k.toml'), *lists, '--out', j('out')), 0,
               'macOS 15: ok, macOS 26: ok', '2 from kexts injected next to it', absent=['macOS 14'])
    if fails:
        print('\n%d failed: %s' % (len(fails), ', '.join(fails)))
        return 1
    print('all passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
