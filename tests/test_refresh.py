#!/usr/bin/env python3
# <wtl> project: kcabi | file: tests/test_refresh.py | author: watchthelight </wtl>
# SPDX-License-Identifier: ISC
# refresh.verdict() on compare output that this file writes itself: one case for every way a change must be seen,
# and cases that must stay quiet. Needs no Mac and no dump.  python3 tests/test_refresh.py
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import refresh  # noqa: E402

SUMMARY = '''## instance sizes (MetaClass constructors)
%s
## vtables (slot = word index from the __ZTV symbol; words 0-1 are the ABI header)
## apple80211 request tables (apple80211RouteInternal)
## disassembled functions present in both: 1 identical after normalisation, 0 changed, 0 old-only
'''
START = '__ZN17IO80211Controller5startEP9IOService'


def main():
    fails = []
    with tempfile.TemporaryDirectory() as tmp:
        def run(functions, sizes='  all unchanged'):
            with open(os.path.join(tmp, 'summary.txt'), 'w') as fh:
                fh.write(SUMMARY % sizes)
            with open(os.path.join(tmp, 'functions.txt'), 'w') as fh:
                fh.write('# status\tsymbol\tdetail\n' + ''.join(line + '\n' for line in functions))
            return refresh.verdict(tmp)[0]

        def expect(name, got, want):
            ok = got == want
            print('%s %s' % ('ok  ' if ok else 'FAIL', name))
            if not ok:
                fails.append(name)
                print('  got  %r\n  want %r' % (got, want))

        expect('a changed watched function', run(['changed\t__ZN16IO80211Interface22scanResultEventHandlerEPv\t3->4 insns']), 'review')
        for sym in (START, '__ZN23IO80211SkywalkInterface5startEP9IOService', '__ZN21IO80211InfraInterface5startEP9IOService'):
            expect('a changed start(): ' + sym[:30], run(['changed\t%s\t10->12 insns' % sym]), 'review')
        expect('a watched function that vanished', run(['old-only\t__ZN17WCLMngFrameRouter22scanResultEventHandlerEPv']), 'review')
        expect('a watched function that appeared', run(['new-only\t' + START]), 'review')
        expect('an unchanged watched function is quiet', run(['same\t' + START]), 'unchanged')
        expect('another function is quiet', run(['changed\t__ZN9IOService5startEPS_\t3->4 insns']), 'unchanged')
        expect('another class with a start() is quiet', run(['changed\t__ZN18XIO80211Controller5startEP9IOService\t3->4 insns',
                                                           'changed\t__ZN17IO80211Controller5stopEP9IOService\t3->4 insns']), 'unchanged')
        expect('a moved guarded size is a relayout', run(['same\t' + START], '  IO80211Controller\t0x100\t0x108\t+0x8'), 'relayout')
        expect('the watched function wins over a relayout', run(['changed\t' + START + '\t1->2 insns'],
                                                               '  IO80211Controller\t0x100\t0x108\t+0x8'), 'review')
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
