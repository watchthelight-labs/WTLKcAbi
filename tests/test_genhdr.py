#!/usr/bin/env python3
# <wtl> project: kcabi | file: tests/test_genhdr.py | author: watchthelight </wtl>
# SPDX-License-Identifier: ISC
# genhdr.py helpers on fixed strings. Needs no Mac, no compiler and no kernel collection.  python3 tests/test_genhdr.py
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import genhdr  # noqa: E402


def main():
    fails = []

    def expect(name, got, want):
        ok = got == want
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print('  got  %r\n  want %r' % (got, want))

    d = genhdr.declarator
    expect('a block as GNU c++filt prints it', d('void ( block_pointer)(int)', 1), 'void (^a1)(int)')
    expect('a block with a return type and two arguments', d('unsigned int ( block_pointer)(int, void*)', 2), 'uint32_t (^a2)(int, void*)')
    expect('a block as LLVM c++filt prints it', d('void (int) block_pointer', 3), 'void (^a3)(int)')
    expect('a function pointer', d('void (*)(int)', 4), 'void (*a4)(int)')
    expect('a plain type', d('unsigned long long', 5), 'uint64_t a5')
    expect('a pointer to a block, GNU spelling', d('void ( block_pointer*)(int)', 4), 'void (^*a4)(int)')
    expect('a pointer type is not taken for a block', d('IOService*', 6), 'IOService* a6')
    expect('an odd block spelling does not raise', d('foo block_pointer', 7), 'foo block_pointer a7')

    # pure slots: the return type may be a pointer or several words, and the method may be const
    c = 'IO80211SkywalkInterface'
    texts = {c: '\n'.join([
        '    /* 5 */ virtual IOReturn setIt(apple80211_it* a1) = 0;   // ret: guess',
        '    /* 6 */ virtual Foo * getFoo() = 0;',
        '    /* 7 */ virtual bool isIt(void (^a1)(int), int a2) const = 0;',
        '    /* 8 */ virtual unsigned int count() = 0;',
        '    /* 9 */ virtual int notPure();']), 'IO80211InfraInterface': '', 'IO80211InfraProtocol': ''}
    expect('every pure slot is found', genhdr.pure_slots(texts, [c]),
           [(5, 'IOReturn', 'setIt', 'apple80211_it* a1', ''), (6, 'Foo *', 'getFoo', '', ''),
            (7, 'bool', 'isIt', 'void (^a1)(int), int a2', ' const'), (8, 'unsigned int', 'count', '', '')])
    stubs, uniq = genhdr.render_stubs(texts, 'Mine', set(), dict(build='x'))
    expect('the stub of an IOReturn slot', "IOReturn Mine::setIt(apple80211_it* a1) { nativeCall(ctl, 'S', 5); return kIOReturnUnsupported; }" in stubs, True)
    expect('the stub of a pointer slot returns no pointer', "Foo * Mine::getFoo() { nativeCall(ctl, 'S', 6); return nullptr; }" in stubs, True)
    expect('a const slot is declared const', '    bool isIt(void (^a1)(int), int a2) const override;   // slot 7' in stubs, True)

    saved = os.environ.get('KERNEL_HEADERS')
    os.environ['KERNEL_HEADERS'] = '/somewhere/Headers'
    try:
        expect('KERNEL_HEADERS replaces xcrun', genhdr.sdk_headers(), '/somewhere/Headers')
    finally:
        if saved is None:
            del os.environ['KERNEL_HEADERS']
        else:
            os.environ['KERNEL_HEADERS'] = saved
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
