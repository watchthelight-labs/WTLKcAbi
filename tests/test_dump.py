#!/usr/bin/env python3
# <wtl> project: kcabi | file: tests/test_dump.py | author: watchthelight </wtl>
# dump.main() on a tiny collection that tests/test_kcfile.py writes: where the cache goes and what it warns about.
# Needs no Mac and no objdump.  python3 tests/test_dump.py
import contextlib
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
import dump  # noqa: E402
from test_kcfile import BOOT, collection  # noqa: E402


def main():
    fails = []

    def expect(name, ok, shown=''):
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print(shown)

    with tempfile.TemporaryDirectory() as tmp:
        j = lambda *p: os.path.join(tmp, *p)
        paths = []
        for name, symbols in (('a.kc', {'__Zone': 0x300}), ('b.kc', {'__Ztwo': 0x300})):   # same size, same header
            paths.append(j(name))
            with open(paths[-1], 'wb') as fh:
                fh.write(collection(BOOT, symbols))
        os.environ['KCABI_CACHE'] = j('cache')

        def run(*args):
            err = io.StringIO()
            sys.argv = ['dump.py', *args]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                dump.main()
            return err.getvalue()

        warn_a = run('--kc', paths[0], '--out', j('out-a'))
        run('--kc', paths[1], '--out', j('out-b'), '--root', j('no-root'))
        caches = sorted(os.listdir(j('cache')))
        expect('two collections get two cache folders', len(caches) == 2, caches)
        sha = json.load(open(j('out-a', 'source.json')))['sha256']
        expect('the folder name has the hash of the collection', any(sha[:12] in c for c in caches), (sha, caches))
        expect('--kc without --root warns', 'warning: --kc without --root' in warn_a, warn_a)
        expect('--kc with --root does not', 'warning' not in run('--kc', paths[1], '--out', j('out-c'), '--root', j('no-root')))
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
