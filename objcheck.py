#!/usr/bin/env python3
# <wtl> project: kcabi | file: objcheck.py | author: watchthelight </wtl>
# SPDX-License-Identifier: ISC
# Import check of a kext on any computer: no Mac and no kernel collection. The undefined symbols of the object
# files (or of a built kext binary) are looked up in the export lists that Apple publishes with every xnu release
# (config/*.exports), so one run shows on which macOS versions the kext would fail to link and which KPI its
# Info.plist forgets. linkcheck.py stays the final word for one machine: it also knows the family kexts.
"""
usage: objcheck.py INFO_PLIST OBJECT... [--lists DIR] [--from 11] [--to 26] [--sdk MacKernelSDK] [--abi DIR]...
                   [--own BUNDLE_ID=OBJECT[,OBJECT...]]... [--quiet]
       objcheck.py --fetch [--lists DIR]

  --fetch   download the export lists (git, a few MB) into --lists, default $KCABI_XNU or ~/.cache/kcabi/xnu
  --from    oldest macOS to check (default: the Darwin version in the plist's com.apple.kpi entries, at least 10.15)
  --to      newest macOS to check (default: the newest list)
  --sdk     acidanthera/MacKernelSDK: names the family kext that declares a class, so a missing entry is caught
  --abi     class dumps from dump.py or gfxdump.py, one folder per build (such as abi/graphics): private classes are
            looked up in the dump of the same macOS version
  --own     objects or a list of names (one per line, .txt) of a kext that is injected next to this one, e.g. Lilu

What the states mean:
  missing     no KPI, dump or named kext exports it: the call goes to an unresolved address
  undeclared  exported, but by a bundle that is not in OSBundleLibraries. kmutil refuses that. OpenCore 1.0 does not
              look at com.apple.kpi entries when it links into a kernel collection (macOS 11 and later) and loads it
  private     only Private.exports lists it (com.apple.kpi.private). The kernel lets only Apple's own kexts declare
              that bundle (xnu OSKext.cpp), so a third-party kext cannot import it: call a public function instead, or
              look the address up at run time (in a Lilu plugin, patcher.solveSymbol)
  vtable      only a vtable slot refers to it. The loader fills the slot from the parent class, so it is not an error
  unverified  a C symbol that must come from one of the declared family kexts; use linkcheck.py on a Mac for those
Exit status: 0 nothing missing or undeclared, 1 something is, 2 wrong use.
"""
import bisect
import fnmatch
import os
import plistlib
import re
import struct
import subprocess
import sys
from xml.parsers.expat import ExpatError

RELEASES = [('10.15', 'xnu-6153.141.1'), ('11', 'xnu-7195.141.2'), ('12', 'xnu-8020.140.41'), ('13', 'xnu-8796.141.3'),
            ('14', 'xnu-10063.141.1'), ('15', 'xnu-11417.140.69'), ('26', 'xnu-12377.121.6')]
DARWIN = {19: '10.15', 20: '11', 21: '12', 22: '13', 23: '14', 24: '15', 25: '26'}
KPI = {'BSDKernel': 'bsd', 'IOKit': 'iokit', 'Libkern': 'libkern', 'Mach': 'mach', 'Unsupported': 'unsupported',
       'Private': 'private', 'MACFramework': 'dsep'}
FAMILY = {'pci': 'com.apple.iokit.IOPCIFamily', 'network': 'com.apple.iokit.IONetworkingFamily',
          'hid': 'com.apple.iokit.IOHIDFamily', 'hidsystem': 'com.apple.iokit.IOHIDFamily',
          'graphics': 'com.apple.iokit.IOGraphicsFamily', 'i2c': 'com.apple.iokit.IOGraphicsFamily',
          'ndrvsupport': 'com.apple.iokit.IONDRVSupport', 'acpi': 'com.apple.iokit.IOACPIFamily',
          'usb': 'com.apple.iokit.IOUSBHostFamily', 'audio': 'com.apple.iokit.IOAudioFamily',
          'storage': 'com.apple.iokit.IOStorageFamily', '80211': 'com.apple.iokit.IO80211Family',
          'skywalk': 'com.apple.iokit.IOSkywalkFamily', 'bluetooth': 'com.apple.iokit.IOBluetoothFamily'}
URL = 'https://github.com/apple-oss-distributions/xnu'


def fetch(root):
    os.makedirs(root, exist_ok=True)
    git = lambda *a: subprocess.run(['git', '-C', root, *a], check=True, capture_output=True).stdout
    if not os.path.isdir(os.path.join(root, '.git')):
        git('init', '-q')
    refs = ['refs/tags/%s:refs/tags/%s' % (t, t) for _v, t in RELEASES]
    git('fetch', '-q', '--depth', '1', '--filter=blob:none', URL, *refs)
    git('config', 'remote.origin.url', URL)
    git('config', 'remote.origin.promisor', 'true')
    for _v, tag in RELEASES:
        out = os.path.join(root, 'lists', tag)
        os.makedirs(out, exist_ok=True)
        for f in git('ls-tree', '--name-only', tag, 'config/').decode().split():
            name = os.path.basename(f)
            if name.endswith('.exports') and '.arm' not in name and name.split('.')[0] in KPI:
                with open(os.path.join(out, name), 'wb') as fh:
                    fh.write(git('show', '%s:%s' % (tag, f)))


def load_lists(root, tag):
    """{symbol: {kpi}} and [(pattern, kpi)] of one xnu release"""
    names, globs, d = {}, [], os.path.join(root, 'lists', tag)
    for f in sorted(os.listdir(d)):
        kpi = KPI.get(f.split('.')[0])
        if not kpi or '.arm' in f:
            continue
        with open(os.path.join(d, f), encoding='utf-8', errors='replace') as fh:
            for line in fh:
                s = line.split('#')[0].split(':')[0].strip()    # "exported:internal", the kext sees the first name
                if s.endswith('*'):
                    globs.append((s, kpi))
                elif s:
                    names.setdefault(s, set()).add(kpi)
    return names, globs


def symbols(path):
    """(defined, undefined, weak, direct) external names of an x86_64 Mach-O object, kext or fat file, or of a .txt
    list. direct: the undefined names that something else than a vtable refers to"""
    with open(path, 'rb') as fh:
        d = fh.read()
    if path.endswith('.txt'):
        return {x.strip() for x in d.decode().splitlines() if x.strip()}, set(), set(), set()
    base = 0
    if d[:4] == b'\xca\xfe\xba\xbe':
        n = struct.unpack_from('>I', d, 4)[0]
        archs = [struct.unpack_from('>5I', d, 8 + 20 * i) for i in range(min(n, 16))]
        base = next((off for cpu, _sub, off, _size, _al in archs if cpu == 0x01000007), None)
        if base is None:
            raise ValueError('%s: no x86_64 slice' % path)
    if len(d) < base + 32 or struct.unpack_from('<II', d, base) != (0xfeedfacf, 0x01000007):
        raise ValueError('%s: not an x86_64 Mach-O file' % path)
    filetype, ncmds = struct.unpack_from('<II', d, base + 12)
    off, sections, table = base + 32, [], []
    for _ in range(ncmds):
        cmd, size = struct.unpack_from('<II', d, off)
        if cmd == 0x19:                                                 # LC_SEGMENT_64
            for i in range(struct.unpack_from('<I', d, off + 64)[0]):
                addr, _size, _off, _align, reloff, nreloc = struct.unpack_from('<QQ4I', d, off + 72 + 80 * i + 32)
                sections.append((addr, reloff, nreloc))
        elif cmd == 2:                                                  # LC_SYMTAB
            symoff, nsyms, stroff, strsize = struct.unpack_from('<4I', d, off + 8)
            strings = d[base + stroff:base + stroff + strsize]
            for i in range(nsyms):
                strx, typ, sect, desc, value = struct.unpack_from('<IBBHQ', d, base + symoff + 16 * i)
                table.append((strings[strx:strings.index(b'\0', strx)].decode('latin1'), typ, sect, desc, value))
        off += size
    defined, undefined, weak = set(), set(), set()
    for name, typ, _sect, desc, value in table:
        if typ & 0xe0 or not typ & 0x01:                                # a debug entry or a local symbol
            continue
        if typ & 0x0e or value:                                         # a value without a section: a common symbol
            defined.add(name)
        else:
            undefined.add(name)
            if desc & 0x40:                                             # N_WEAK_REF
                weak.add(name)
    if filetype != 1:                                                   # only objects keep relocations per section
        return defined, undefined, weak, set(undefined)
    direct = set()
    for number, (addr, reloff, nreloc) in enumerate(sections, 1):
        starts = sorted((v, n) for n, t, sect, _desc, v in table if sect == number and not t & 0xe0)
        for i in range(nreloc):
            where, info = struct.unpack_from('<iI', d, base + reloff + 8 * i)
            name = table[info & 0xffffff][0] if info >> 27 & 1 else None
            if name in undefined and name not in direct:
                k = bisect.bisect_right(starts, (addr + where, '\xff')) - 1
                if k < 0 or not starts[k][1].startswith('__ZTV'):
                    direct.add(name)
    return defined, undefined, weak, direct


def load_abi(dirs, darwin):
    """{class: {names}} of the newest dump for this Darwin version"""
    out = {}
    for d in dirs:
        builds = sorted((b for b in os.listdir(d) if re.match(r'%d[A-Z]\d+$' % darwin, b)),
                        key=lambda b: (b[2], int(re.match(r'\d+', b[3:]).group())))
        for f in sorted(os.listdir(os.path.join(d, builds[-1]))) if builds else ():
            if f.endswith(('.methods.txt', '.vtable.txt')):
                with open(os.path.join(d, builds[-1], f), encoding='utf-8') as fh:
                    out.setdefault(f.split('.')[0], set()).update(re.findall(r'_\S+', fh.read()))
    return out


def class_of(symbol):
    m = re.match(r'__Z(?:N[VK]*|T[VSI]N?|GVN?)(\d+)', symbol)
    return symbol[m.end():m.end() + int(m.group(1))] if m else None


def sdk_classes(sdk):
    """class name -> bundle id of the family whose header declares it"""
    out, root = {}, os.path.join(sdk, 'Headers', 'IOKit')
    for sub, bundle in FAMILY.items():
        for d, _dirs, files in os.walk(os.path.join(root, sub)):
            for f in files:
                with open(os.path.join(d, f), encoding='utf-8', errors='replace') as fh:
                    for c in re.findall(r'^\s*class\s+(?:__\w+(?:\(.*?\))?\s+)?(\w+)\s*(?::|\{|$)', fh.read(), re.M):
                        out.setdefault(c, bundle)
    return out


def check(undefined, weak, direct, declared, lists, classes, abi, own, apple=False):
    """one release: {symbol: (state, note)} for everything that is not a declared KPI import"""
    names, globs = lists
    families = [k for k in declared if not k.startswith('com.apple.kpi.') and k not in set(own.values())]
    out = {}
    for s in undefined:
        kpis = names.get(s) or {k for g, k in globs if fnmatch.fnmatchcase(s, g)}
        if kpis:
            public = kpis - {'private'}
            if not public:
                if apple and 'com.apple.kpi.private' in declared:       # Apple's own kexts may import it
                    pass
                elif apple:
                    out[s] = ('undeclared', 'com.apple.kpi.private')
                else:
                    out[s] = ('private', '')
            elif not any('com.apple.kpi.' + k in declared for k in public):
                out[s] = ('undeclared', ' or '.join('com.apple.kpi.' + k for k in sorted(public)))
            continue
        if s in own:
            out[s] = ('own' if own[s] in declared else 'undeclared', own[s])
            continue
        c = class_of(s)
        data = re.match(r'__ZTV\d|__ZN\d+\w+(?:gMetaClass|metaClass|superClass)E$', s)       # not in the method lists
        if c in abi and (s in abi[c] or data):
            out[s] = ('dump', c)
        elif c in classes and c not in abi:
            out[s] = ('family' if classes[c] in declared else 'undeclared', classes[c])
        elif s not in direct:
            out[s] = ('vtable', c or '')
        elif s in weak:
            out[s] = ('weak', '')
        elif families and c not in abi:
            out[s] = ('unverified', c or 'C symbol')
        else:
            out[s] = ('missing', c or '')
    return out


def main(argv):
    root = os.environ.get('KCABI_XNU') or os.path.join(os.path.expanduser('~'), '.cache', 'kcabi', 'xnu')
    files, own_files, abi, sdk, first, last, quiet, do_fetch = [], [], [], None, None, None, False, False
    rest = list(argv)
    try:
        while rest:
            a = rest.pop(0)
            if a in ('-h', '--help'):
                print(__doc__.strip())
                return 0
            if a == '--fetch':
                do_fetch = True
            elif a == '--quiet':
                quiet = True
            elif a == '--lists':
                root = rest.pop(0)
            elif a == '--from':
                first = rest.pop(0)
            elif a == '--to':
                last = rest.pop(0)
            elif a == '--sdk':
                sdk = rest.pop(0)
            elif a == '--abi':
                abi.append(rest.pop(0))
            elif a == '--own':
                spec = rest.pop(0)
                if '=' not in spec:
                    raise ValueError('--own needs BUNDLE_ID=OBJECT[,OBJECT...], not ' + spec)
                own_files.append(spec.split('=', 1))
            elif a.startswith('-'):
                raise ValueError('unknown option ' + a)
            else:
                files.append(a)
        if do_fetch:
            fetch(root)
            print('export lists of %s in %s' % (', '.join(v for v, _t in RELEASES), root))
            if not files:
                return 0
        if len(files) < 2:
            raise ValueError('need an Info.plist and at least one object')
        with open(files[0], 'rb') as fh:
            info = plistlib.load(fh)
        declared = info.get('OSBundleLibraries', {})
        apple = str(info.get('CFBundleIdentifier', '')).startswith('com.apple.')
        if 'com.apple.kpi.private' in declared and not apple:
            print('objcheck: warning: %s declares com.apple.kpi.private, which the kernel accepts from Apple\'s own '
                  'kexts only; the kext is refused where kmutil checks it' % files[0], file=sys.stderr)
        defined, undefined, weak, direct = set(), set(), set(), set()
        for f in files[1:]:
            for total, part in zip((defined, undefined, weak, direct), symbols(f)):
                total |= part
        undefined -= defined
        own = {}
        for bundle, paths in own_files:
            for p in paths.split(','):
                own.update(dict.fromkeys(symbols(p)[0], bundle))
        versions = [v for v, _t in RELEASES]
        if first is None:
            majors = [int(re.match(r'\d+', str(v)).group()) for k, v in declared.items() if k.startswith('com.apple.kpi.')]
            first = DARWIN.get(max(majors, default=0), versions[0])
        last = last or versions[-1]
        if first not in versions or last not in versions or versions.index(first) > versions.index(last):
            raise ValueError('versions are ' + ' '.join(versions))
        releases = RELEASES[versions.index(first):versions.index(last) + 1]
        if not all(os.path.isdir(os.path.join(root, 'lists', t)) for _v, t in releases):
            raise ValueError('no export lists in %s, run objcheck.py --fetch first' % root)
        for d in abi:
            if not os.path.isdir(d):
                raise ValueError('--abi: %s is not a folder' % d)
        if sdk and not os.path.isdir(os.path.join(sdk, 'Headers', 'IOKit')):
            raise ValueError('--sdk: no Headers/IOKit in %s' % sdk)
    except (ValueError, IndexError, OSError, struct.error, ExpatError) as e:
        print('objcheck: %s' % e, file=sys.stderr)
        return 2
    classes = sdk_classes(sdk) if sdk else {}
    darwin = {v: k for k, v in DARWIN.items()}
    result = {v: check(undefined, weak, direct, declared, load_lists(root, t), classes, load_abi(abi, darwin[v]), own, apple)
              for v, t in releases}
    bad = ('missing', 'undeclared', 'private')
    failed = sorted({s for r in result.values() for s, (state, _n) in r.items() if state in bad})
    print('%d imports, %s' % (len(undefined), ', '.join('macOS %s: %s' % (
        v, sum(x[0] in bad for x in r.values()) or 'ok') for v, r in result.items())))
    if not quiet:
        newest = result[releases[-1][0]]
        for state, text in (('dump', 'found in the class dumps'), ('family', 'from family kexts, by their SDK header'),
                            ('own', 'from kexts injected next to it'), ('vtable', 'vtable slots only'),
                            ('weak', 'weak and absent'), ('unverified', 'unverified')):
            hits = sorted((n, s) for s, (st, n) in newest.items() if st == state)
            if hits:
                shown = sorted({s for _n, s in hits}) if state == 'unverified' else sorted({n for n, _s in hits if n})
                print('  %4d %s%s' % (len(hits), text, ': ' + ', '.join(shown[:8]) + (' ...' if len(shown) > 8 else '') if shown else ''))
    for s in failed:
        where = {}
        for v, r in result.items():
            state, note = r.get(s, ('ok', ''))
            if state in bad:
                where.setdefault((state, note), []).append(v)
        print('  %s: %s' % (s, '; '.join('%s%s on %s' % (state, ' (%s)' % note if note else '', ' '.join(vs))
                                          for (state, note), vs in where.items())))
    if any(st == 'private' for r in result.values() for st, _n in r.values()):
        print('  private: only com.apple.kpi.private exports these, and only Apple\'s kexts may declare it. '
              'Use a public call or resolve the address at run time (Lilu: patcher.solveSymbol).')
    print('import check %s' % ('FAILED' if failed else 'ok'))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
