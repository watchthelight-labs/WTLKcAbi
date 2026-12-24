#!/usr/bin/env python3
# <wtl> project: kcabi | file: tests/test_compare.py | author: watchthelight </wtl>
# SPDX-License-Identifier: ISC
# compare.py and refresh.verdict() on two small dumps that this file writes itself. Needs no Mac and no objdump.
#   python3 tests/test_compare.py
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import refresh  # noqa: E402


def dump(root, asm=None, sizes=None, functions=()):
    """asm: {class: size} written as MetaClass constructors, sizes: {class: size or '?'} as sizes.txt,
    functions: {symbol: first operand} written as small functions"""
    os.makedirs(os.path.join(root, 'asm'))
    for cls, size in (asm or {}).items():
        sym = '__ZN%d%s9MetaClassC2Ev' % (len(cls), cls)
        with open(os.path.join(root, 'asm', sym + '.asm.txt'), 'w') as fh:
            fh.write('# 0x1000 %s\n1000:  mov ecx, %#x\n1005:  call  0x2000  ; __ZN11OSMetaClassC2EPKcPKS_j\n' % (sym, size))
    for sym, operand in dict(functions).items():
        with open(os.path.join(root, 'asm', sym + '.asm.txt'), 'w') as fh:
            fh.write('# 0x3000 %s\n3000:  mov eax, %s\n3005:  ret\n' % (sym, operand))
    if sizes is not None:
        with open(os.path.join(root, 'sizes.txt'), 'w') as fh:
            fh.write('# class\tinstance size\towner\n')
            for cls, size in sizes.items():
                fh.write('%s\t%s\towner\n' % (cls, size if size == '?' else '%#x' % size))


def main():
    fails = []

    def expect(name, text, *want, absent=()):
        ok = all(w in text for w in want) and not any(w in text for w in absent)
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print(text)

    with tempfile.TemporaryDirectory() as tmp:
        n = [0]

        def compare(old, new):
            n[0] += 1
            o, w = os.path.join(tmp, 'old%d' % n[0]), os.path.join(tmp, 'new%d' % n[0])
            dump(o, **old)
            dump(w, **new)
            r = subprocess.run([sys.executable, os.path.join(HERE, '..', 'compare.py'), o, w], capture_output=True, text=True)
            out = os.path.join(w, 'compare')
            return r.stdout + r.stderr, refresh.verdict(out)[0]

        text, kind = compare({'asm': {'IO80211Controller': 0x100}, 'sizes': {'IO80211Controller': 0x100}},
                             {'asm': {'IO80211Controller': 0x100}, 'sizes': {'IO80211Controller': 0x100}})
        expect('identical dumps', text, 'all unchanged', absent=['missing'])
        expect('identical dumps: verdict', kind, 'unchanged')

        text, kind = compare({'asm': {'IO80211Controller': 0x100}}, {'asm': {'IO80211Controller': 0x108}})
        expect('a moved size from the disassembly', text, 'IO80211Controller\t0x100\t0x108\t+0x8')
        expect('a moved size: verdict', kind, 'relayout')

        text, kind = compare({'asm': {'IO80211Controller': 0x100}}, {'asm': {}})
        expect('a guarded class without disassembly in the new dump', text, 'IO80211Controller\t0x100\t-\tmissing in the new dump')
        expect('a missing guarded class: verdict', kind, 'relayout')

        text, kind = compare({'asm': {}}, {'asm': {'IO80211Controller': 0x100}})
        expect('and in the old dump', text, 'IO80211Controller\t-\t0x100\tmissing in the old dump')
        expect('and its verdict', kind, 'relayout')

        text, kind = compare({'asm': {}, 'sizes': {'IO80211Controller': 0x100}}, {'asm': {}, 'sizes': {'IO80211Controller': 0x110}})
        expect('a size that only sizes.txt has', text, 'IO80211Controller\t0x100\t0x110\t+0x10')
        expect('a sizes.txt only: verdict', kind, 'relayout')

        text, kind = compare({'asm': {}, 'sizes': {'IO80211Controller': 0x100}}, {'asm': {'IO80211Controller': 0x100}})
        expect('sizes.txt on one side, disassembly on the other', text, 'all unchanged', absent=['missing'])
        expect('and its verdict', kind, 'unchanged')

        text, kind = compare({'asm': {}, 'sizes': {'IO80211Controller': '?'}}, {'asm': {}, 'sizes': {'IO80211Controller': '?'}})
        expect('a size that no dump found is not a size', text, 'all unchanged', absent=['missing', '?'])

        text, kind = compare({'asm': {}, 'sizes': {'SomethingElse': 0x10}}, {'asm': {}, 'sizes': {}})
        expect('an unguarded class missing is shown but is no relayout', text, 'SomethingElse\t0x10\t-\tmissing in the new dump')
        expect('and its verdict', kind, 'unchanged')

        text, kind = compare({'functions': {'__ZN17IO80211Controller5startEP9IOService': '1'}},
                             {'functions': {'__ZN17IO80211Controller5startEP9IOService': '2'}})
        expect('a changed start() is a review item', kind, 'review')
        text, kind = compare({'functions': {'__ZN17IO80211Controller5startEP9IOService': '1'}}, {'functions': {}})
        expect('a vanished start() is listed', text, '1 old-only, 0 new-only')
        expect('and is a review item', kind, 'review')
        text, kind = compare({'functions': {'__ZN9Something3fooEv': '1'}}, {'functions': {'__ZN9Something3fooEv': '1',
                                                                                             '__ZN9Something3barEv': '1'}})
        expect('a new function that nobody watches', text, '0 old-only, 1 new-only')
        expect('and its verdict', kind, 'unchanged')
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
