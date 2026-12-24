#!/usr/bin/env python3
# <wtl> project: kcabi | file: kextbuild.py | author: watchthelight </wtl>
# SPDX-License-Identifier: ISC
# Build a kext's object files on any computer and check what they import, for every macOS version. One small JSON or
# TOML file per kext says which sources, flags and Info.plist belong to it. The sources are compiled for x86_64 macOS
# with clang (zig's clang works) against MacKernelSDK, and the undefined symbols of the objects are matched with
# objcheck.py against Apple's export lists. No downloads happen here: --sdk and --lists are folders you provide.
"""
usage: kextbuild.py DESCRIPTION... --lists DIR [--sdk MacKernelSDK] [--out DIR] [--abi DIR]... [--cc zig|clang|PATH]
                    [--from 11] [--to 26] [--repro] [--imports] [--jobs N] [--var NAME=VALUE]... [--json] [--quiet]

  DESCRIPTION  a .json or .toml file, one kext each, built in the order given (see "The description" below)
  --lists      export lists of xnu, the folder that objcheck.py --fetch fills (lists/<xnu tag>/*.exports)
  --sdk        acidanthera/MacKernelSDK: its Headers/ are put on the include path; its IOKit headers also name the
               family kext that declares a class
  --out        where objects and reports go (default ./kextbuild-out); one folder per kext inside
  --abi        class dumps, as for objcheck.py
  --cc         compiler: zig (default when it is on PATH), clang, or the path of one. $KEXTBUILD_CC sets the default
  --from, --to oldest and newest macOS to check, as for objcheck.py (the description's check_from comes next)
  --repro      build every kext a second time into a scratch folder and compare the objects byte by byte
  --imports    print the table of imports: symbol, and for every macOS version the KPI that provides it (or the state)
  --jobs       compiler processes at once (default: the number of CPUs)
  --var        value for ${NAME} in the description; ${sdk}, ${out} and ${desc} (its folder) are always known
  --json       print the report as JSON instead of text
  --quiet      only the lines that matter

The description (JSON, or TOML with the same keys; relative paths are relative to the file; ${NAME} and * work):
  name         short name, the folder under --out
  sources      list of .c, .cpp, .cc or .cxx files (a .cpp file is built as C++ for a kext: -fapple-kext, no RTTI)
  info_plist   the kext's Info.plist: OSBundleLibraries are the declared KPIs and families
  libraries    declared libraries as a list of bundle ids, when there is no Info.plist
  bundle_id    bundle id when there is no Info.plist (com.apple.* ids may import com.apple.kpi.private)
  min_macos    deployment target, default 10.15
  include      list of include folders; define: list of NAME or NAME=VALUE; flags: more compiler flags
  own          {"bundle id": [objects or .txt symbol lists]} of kexts that are loaded next to this one, e.g. Lilu
  check_from   oldest macOS to check for this kext

Two builds of the same sources give the same objects, wherever the checkout is: the compiler runs in the folder of the
description with relative source paths and -ffile-prefix-map, and __DATE__, __TIME__ and __TIMESTAMP__ are fixed (Lilu's
headers read them). Keep the description in the folder that holds the sources. --repro checks it with a second build.

Outputs in --out/NAME: the objects, imports.tsv (one row per import), report.json, build.log.
States of an import are those of objcheck.py (missing, undeclared, private, ...); "kpi" is a declared and exporting
KPI. Exit status: 0 nothing wrong, 1 a build failed or an import is missing, undeclared or private, 2 wrong use, 3 a
second build gave different objects (--repro).
"""
import argparse
import concurrent.futures
import glob
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
from xml.parsers.expat import ExpatError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import objcheck  # noqa: E402

KEYS = {'name', 'sources', 'info_plist', 'libraries', 'bundle_id', 'min_macos', 'include', 'define', 'flags', 'own',
        'check_from'}
BASE = ['-mkernel', '-nostdinc', '-fno-builtin', '-fno-common', '-fno-stack-protector', '-fno-sanitize=undefined',
        '-DKERNEL', '-DKERNEL_PRIVATE', '-DDRIVER_PRIVATE', '-DAPPLE', '-DNeXT', '-O2', '-g0', '-Wall',
        '-Wno-unused-parameter', '-Wno-deprecated-declarations',
        # the build date and the path of the checkout must not end up in the object: a second build gives the same bytes
        '-Wno-builtin-macro-redefined', '-D__DATE__="Jan  1 1970"', '-D__TIME__="00:00:00"',
        '-D__TIMESTAMP__="Thu Jan  1 00:00:00 1970"']
CXX = ['-fapple-kext', '-std=gnu++17', '-nostdinc++', '-fno-exceptions', '-fno-rtti', '-fno-use-cxa-atexit',
       '-fno-register-global-dtors-with-atexit', '-mllvm', '-disable-atexit-based-global-dtor-lowering',
       '-Wno-inconsistent-missing-override']
BAD = ('missing', 'undeclared', 'private')


class Usage(ValueError):
    pass


def slash(p):
    return p.replace('\\', '/')


# ---- the description

def tokens_to_json(text):
    """TOML values of the subset used here (strings, numbers, booleans, arrays) as JSON text"""
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c in '"\'':
            j = i + 1
            while j < len(text) and text[j] != c:
                j += 2 if c == '"' and text[j] == '\\' else 1
            if j >= len(text):
                raise Usage('TOML: a string is not closed: ' + text[i:i + 30])
            out.append(text[i:j + 1] if c == '"' else json.dumps(text[i + 1:j]))
            i = j + 1
        elif c == ',' and re.match(r',\s*\]', text[i:]):
            i += 1
        else:
            out.append(c)
            i += 1
    return ''.join(out)


def strip_comment(line):
    quote = None
    for i, c in enumerate(line):
        if quote:
            if c == quote and line[i - 1] != '\\':
                quote = None
        elif c in '"\'':
            quote = c
        elif c == '#':
            return line[:i]
    return line


def parse_toml(text):
    """the tomllib of Python 3.11, or a reader for the subset that a description needs: tables, key = string, number,
    boolean or array of them (also over several lines), # comments"""
    try:
        import tomllib
    except ImportError:
        tomllib = None
    if tomllib:
        try:
            return tomllib.loads(text)
        except ValueError as e:
            raise Usage('TOML: %s' % e)
    root = cur = {}
    lines, i = text.splitlines(), 0
    key = r'("[^"]*"|\'[^\']*\'|[A-Za-z0-9_-]+)'
    while i < len(lines):
        line = strip_comment(lines[i]).strip()
        i += 1
        if not line:
            continue
        m = re.match(r'\[' + key + r'(?:\s*\.\s*' + key + r')*\]$', line)
        if m:
            cur = root
            for part in re.findall(key, line[1:-1]):
                cur = cur.setdefault(part.strip('"\''), {})
            continue
        m = re.match(key + r'\s*=\s*(.*)$', line)
        if not m:
            raise Usage('TOML: cannot read the line: ' + line)
        value = m.group(2)
        while value.count('[') > value.count(']') and i < len(lines):      # an array over several lines
            value += ' ' + strip_comment(lines[i]).strip()
            i += 1
        try:
            cur[m.group(1).strip('"\'')] = json.loads(tokens_to_json(value))
        except ValueError:
            raise Usage('TOML: cannot read the value of ' + m.group(1) + ': ' + value)
    return root


def expand(value, variables):
    if isinstance(value, str):
        def sub(m):
            if m.group(1) not in variables:
                raise Usage('unknown ${%s}; give it with --var %s=VALUE' % (m.group(1), m.group(1)))
            return variables[m.group(1)]
        return re.sub(r'\$\{(\w+)\}', sub, value)
    if isinstance(value, list):
        return [expand(v, variables) for v in value]
    if isinstance(value, dict):
        return {k: expand(v, variables) for k, v in value.items()}
    return value


def paths(base, patterns, what, must_exist=True):
    out = []
    for p in patterns:
        p = slash(p if os.path.isabs(p) else os.path.join(base, p))
        hits = sorted(slash(x) for x in glob.glob(p)) if re.search(r'[*?\[]', p) else ([p] if os.path.exists(p) else [])
        if not hits and must_exist:
            raise Usage('%s: no such file: %s' % (what, p))
        out += hits
    return out


def load_description(path, variables):
    try:
        with open(path, encoding='utf-8') as fh:
            text = fh.read()
        d = json.loads(text) if path.endswith('.json') else parse_toml(text)
    except OSError as e:
        raise Usage('%s: %s' % (path, e.strerror or e))
    except ValueError as e:
        raise Usage('%s: %s' % (path, e))
    if not isinstance(d, dict):
        raise Usage('%s: a description is an object' % path)
    base = slash(os.path.dirname(os.path.abspath(path)))
    d = expand(d, dict(variables, desc=base))
    for k in d:
        if k not in KEYS:
            raise Usage('%s: unknown key "%s" (known: %s)' % (path, k, ', '.join(sorted(KEYS))))
    for k, kind in (('name', str), ('sources', list)):
        if not isinstance(d.get(k), kind) or not d[k]:
            raise Usage('%s: "%s" is needed' % (path, k))
    if not re.match(r'^[\w.-]+$', d['name']):
        raise Usage('%s: name "%s" has to be a plain file name' % (path, d['name']))
    for k in ('libraries', 'include', 'define', 'flags'):
        if not all(isinstance(x, str) for x in d.get(k, [])):
            raise Usage('%s: "%s" is a list of strings' % (path, k))
    d['base'] = base
    d['sources'] = paths(base, d['sources'], '%s: sources' % path)
    d['include'] = [paths(base, [x], '%s: include' % path)[0] for x in d.get('include', [])]
    d['own'] = {b: paths(base, v, '%s: own %s' % (path, b)) for b, v in d.get('own', {}).items()}
    if 'info_plist' in d:
        d['info_plist'] = paths(base, [d['info_plist']], '%s: info_plist' % path)[0]
    return d


# ---- the compiler

def find_compiler(cc):
    cc = cc or os.environ.get('KEXTBUILD_CC') or ('zig' if shutil.which('zig') else 'clang')
    exe = shutil.which(cc)
    if not exe:
        raise Usage('compiler %s not found: install zig or clang, or give --cc' % cc)
    zig = os.path.basename(exe).lower().startswith('zig')
    try:
        if zig:
            text = subprocess.run([exe, 'env'], capture_output=True, text=True, timeout=60).stdout
            m = re.search(r'\.lib_dir\s*=\s*"((?:[^"\\]|\\.)*)"', text) or re.search(r'"lib_dir"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
            builtin = json.loads('"%s"' % m.group(1)) + '/include'
        else:
            builtin = subprocess.run([exe, '-print-resource-dir'], capture_output=True, text=True, timeout=60).stdout.strip() + '/include'
    except (AttributeError, OSError, ValueError, subprocess.SubprocessError):
        raise Usage('cannot ask %s for its builtin headers' % exe)
    return {'exe': exe, 'zig': zig, 'builtin': slash(builtin)}


def relative(d, src):
    rel = slash(os.path.relpath(src, d['base']))
    return src if rel.startswith('..') else rel


def object_name(d, src):
    rel = relative(d, src)
    if os.path.isabs(rel):                      # outside the description's folder: the folder only makes the name unique
        return hashlib.sha256(os.path.dirname(rel).encode()).hexdigest()[:8] + '_' + os.path.basename(rel) + '.o'
    return re.sub(r'[^\w.-]+', '_', rel) + '.o'


def compile_one(job):
    cc, d, sdk, src, obj = job
    cpp = src.lower().endswith(('.cpp', '.cc', '.cxx'))
    minv = str(d.get('min_macos', '10.15'))
    rel = relative(d, src)
    argv = [cc['exe'], 'c++' if cpp else 'cc', '-target', 'x86_64-macos.' + minv] if cc['zig'] else \
        [cc['exe'], '-x', 'c++' if cpp else 'c', '--target=x86_64-apple-macos' + minv]
    argv += BASE + (CXX if cpp else ['-std=gnu11']) + ['-isystem', cc['builtin']]
    if sdk:
        argv += ['-I' + sdk + '/Headers']
    argv += ['-I' + x for x in d['include']] + ['-D' + x for x in d.get('define', [])] + d.get('flags', [])
    argv += ['-ffile-prefix-map=%s=.' % d['base']] + (['-ffile-prefix-map=%s=/sdk' % sdk] if sdk else [])
    argv += ['-c', rel, '-o', obj]
    if os.path.exists(obj):
        os.remove(obj)
    t = time.time()
    r = subprocess.run(argv, cwd=d['base'], capture_output=True, text=True, errors='replace')
    return src, obj, r.returncode, r.stderr, time.time() - t


def sha(path):
    with open(path, 'rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def build(cc, d, sdk, folder, jobs):
    os.makedirs(folder, exist_ok=True)
    work, taken = [], set()
    for s in d['sources']:
        name = object_name(d, s)
        if name in taken:                       # a_b.c and a/b.c: the second one gets a short hash of its path
            name = name[:-2] + '.' + hashlib.sha256(relative(d, s).encode()).hexdigest()[:8] + '.o'
        taken.add(name)
        work.append((cc, d, sdk, s, folder + '/' + name))
    with concurrent.futures.ThreadPoolExecutor(jobs) as ex:
        return list(ex.map(compile_one, work))


def differences(a, b):
    """why two objects differ: how many bytes, where the first one is and the text around it"""
    with open(a, 'rb') as fa, open(b, 'rb') as fb:
        x, y = fa.read(), fb.read()
    n = next((i for i in range(min(len(x), len(y))) if x[i] != y[i]), min(len(x), len(y)))
    near = re.sub(rb'[^ -~]', b'.', x[max(0, n - 24):n + 24]).decode()
    return '%d bytes of %d differ (sizes %d and %d), the first at %d, near "%s"' % (
        sum(p != q for p, q in zip(x, y)) + abs(len(x) - len(y)), max(len(x), len(y)), len(x), len(y), n, near)


def reproduce(cc, d, sdk, folder, first, jobs):
    """build once more into a scratch folder: [(object, text)] of the objects that are not identical"""
    scratch = folder + '/repro'
    again = build(cc, d, sdk, scratch, jobs)
    bad = []
    for (_s, o1, rc1, _e1, _t1), (_s2, o2, rc2, e2, _t2) in zip(first, again):
        if rc1:
            continue
        if rc2:
            bad.append((os.path.basename(o1), 'the second build failed: ' + ' '.join([x for x in e2.splitlines() if 'error:' in x][:2])))
        elif sha(o1) != sha(o2):
            bad.append((os.path.basename(o1), differences(o1, o2)))
    for f in os.listdir(scratch):
        os.remove(scratch + '/' + f)
    os.rmdir(scratch)
    return bad


# ---- the import check

def providers(symbol, lists):
    names, globs = lists
    return sorted(names.get(symbol) or {k for g, k in globs if objcheck.fnmatch.fnmatchcase(symbol, g)})


def check_imports(d, objects, lists_dir, sdk, abi, first, last, warnings):
    declared, bundle = {}, d.get('bundle_id', '')
    if 'info_plist' in d:
        try:
            with open(d['info_plist'], 'rb') as fh:
                info = plistlib.load(fh)
        except (OSError, ExpatError, ValueError) as e:
            raise Usage('%s: %s' % (d['info_plist'], e))
        declared, bundle = info.get('OSBundleLibraries', {}), str(info.get('CFBundleIdentifier', ''))
    declared = dict(declared, **dict.fromkeys(d.get('libraries', []), '1.0'))
    apple = bundle.startswith('com.apple.')
    if 'com.apple.kpi.private' in declared and not apple:
        warnings.append('declares com.apple.kpi.private, which the kernel accepts from Apple\'s own kexts only')
    defined, undefined, weak, direct = set(), set(), set(), set()
    for f in objects:
        for total, part in zip((defined, undefined, weak, direct), objcheck.symbols(f)):
            total |= part
    undefined -= defined
    own = {}
    for b, files in d['own'].items():
        for p in files:
            own.update(dict.fromkeys(objcheck.symbols(p)[0], b))
    versions = [v for v, _t in objcheck.RELEASES]
    first = first or (str(d['check_from']) if 'check_from' in d else None)
    if first is None:
        majors = [int(re.match(r'\d+', str(v)).group()) for k, v in declared.items() if k.startswith('com.apple.kpi.')]
        first = objcheck.DARWIN.get(max(majors, default=0), versions[0])
    last = last or versions[-1]
    if first not in versions or last not in versions or versions.index(first) > versions.index(last):
        raise Usage('macOS versions are ' + ' '.join(versions))
    releases = objcheck.RELEASES[versions.index(first):versions.index(last) + 1]
    if not all(os.path.isdir(os.path.join(lists_dir, 'lists', t)) for _v, t in releases):
        raise Usage('no export lists in %s, run objcheck.py --fetch first' % lists_dir)
    classes = objcheck.sdk_classes(sdk) if sdk else {}
    darwin = {v: k for k, v in objcheck.DARWIN.items()}
    result = {}
    for v, t in releases:
        lists = objcheck.load_lists(lists_dir, t)
        states = objcheck.check(undefined, weak, direct, declared, lists, classes, objcheck.load_abi(abi, darwin[v]), own, apple)
        result[v] = {s: states.get(s) or ('kpi', ','.join('com.apple.kpi.' + k for k in providers(s, lists)))
                     for s in sorted(undefined)}
    return sorted(undefined), result


def report_text(name, built, imports, result, repro, warnings, seconds, show_imports, quiet):
    out = ['== %s: %d objects, %d failed, %d warnings' % (name, len(built), sum(1 for b in built if b[2]), sum(b[3].count('warning:') for b in built))]
    for s, o, rc, err, _t in built:
        if not quiet:
            out.append('  %s  %s' % (os.path.basename(o), 'FAILED' if rc else sha(o)[:16]))
        if rc:
            out += ['    ' + l for l in [x for x in err.splitlines() if 'error:' in x][:4]]
    out += ['  warning: ' + w for w in warnings]
    for o, text in repro or ():
        out.append('  not reproducible: %s: %s' % (o, text))
    if repro is not None and not repro and not quiet:
        out.append('  second build: identical objects')
    if result:
        bad = {s for r in result.values() for s, (st, _n) in r.items() if st in BAD}
        out.append('  %d imports, %s' % (len(imports), ', '.join('macOS %s: %s' % (v, sum(x[0] in BAD for x in r.values()) or 'ok') for v, r in result.items())))
        newest = result[list(result)[-1]]
        if not quiet:
            kpis = {}
            for s, (st, note) in newest.items():
                if st == 'kpi':
                    for k in note.split(','):
                        kpis.setdefault(k, []).append(s)
            for k in sorted(kpis):
                out.append('  %4d from %s' % (len(kpis[k]), k))
            for st, text in (('dump', 'found in the class dumps'), ('family', 'from family kexts, by their SDK header'),
                             ('own', 'from kexts injected next to it'), ('vtable', 'vtable slots only'),
                             ('weak', 'weak and absent'), ('unverified', 'unverified')):
                n = sum(1 for x in newest.values() if x[0] == st)
                if n:
                    out.append('  %4d %s' % (n, text))
        if show_imports:
            out.append('  ' + '\t'.join(['symbol'] + list(result)))
            for s in imports:
                out.append('  ' + '\t'.join([s] + [cell(r[s]) for r in result.values()]))
        for s in sorted(bad):
            where = {}
            for v, r in result.items():
                st, note = r[s]
                if st in BAD:
                    where.setdefault((st, note), []).append(v)
            out.append('  %s: %s' % (s, '; '.join('%s%s on %s' % (st, ' (%s)' % n if n else '', ' '.join(vs)) for (st, n), vs in where.items())))
        if any(st == 'private' for r in result.values() for st, _n in r.values()):
            out.append('  private: only com.apple.kpi.private exports these, and only Apple\'s kexts may declare it. '
                       'Use a public call or resolve the address at run time (Lilu: patcher.solveSymbol).')
    out.append('  time: %.1f s' % seconds)
    return out


def cell(x):
    return x[1] if x[0] == 'kpi' else x[0] + ('(%s)' % x[1] if x[1] else '')


def run(args):
    variables = {'sdk': slash(os.path.abspath(args.sdk)) if args.sdk else '', 'out': slash(os.path.abspath(args.out))}
    for v in args.var:
        if '=' not in v:
            raise Usage('--var needs NAME=VALUE, not ' + v)
        variables[v.split('=', 1)[0]] = v.split('=', 1)[1]
    sdk = slash(os.path.abspath(args.sdk)) if args.sdk else None
    if sdk and not os.path.isdir(sdk + '/Headers'):
        raise Usage('--sdk: no Headers in %s' % sdk)
    descriptions = [load_description(p, variables) for p in args.description]
    if not os.path.isdir(os.path.join(args.lists, 'lists')):
        raise Usage('--lists: no lists/ in %s, run objcheck.py --fetch --lists %s first' % (args.lists, args.lists))
    for d in args.abi:
        if not os.path.isdir(d):
            raise Usage('--abi: %s is not a folder' % d)
    cc = find_compiler(args.cc)
    out, code, reports = [], 0, []
    for d in descriptions:
        t = time.time()
        folder = slash(os.path.abspath(args.out)) + '/' + d['name']
        warnings = []
        if any(re.match(r'__ACIDANTHERA_MAC_SDK(=|$)', x) for x in d.get('define', []) + [f[2:] for f in d.get('flags', []) if f.startswith('-D')]) and not sdk:
            warnings.append('defines __ACIDANTHERA_MAC_SDK by hand, without MacKernelSDK headers (--sdk): that is the guard '
                            'of Lilu\'s headers, and it exists to stop a build against other headers')
        built = build(cc, d, sdk, folder, args.jobs)
        with open(folder + '/build.log', 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(e for _s, _o, _rc, e, _t in built))
        imports, result, repro = [], None, None
        failed = any(b[2] for b in built)
        if args.repro and not failed:
            repro = reproduce(cc, d, sdk, folder, built, args.jobs)
        if not failed:
            imports, result = check_imports(d, [b[1] for b in built], args.lists, sdk, args.abi, args.first, args.last, warnings)
            with open(folder + '/imports.tsv', 'w', encoding='utf-8') as fh:
                fh.write('\t'.join(['symbol'] + list(result)) + '\n')
                for s in imports:
                    fh.write('\t'.join([s] + [cell(r[s]) for r in result.values()]) + '\n')
        seconds = time.time() - t
        rep = {'name': d['name'], 'objects': {os.path.basename(b[1]): (None if b[2] else sha(b[1])) for b in built},
               'failed': [os.path.basename(b[1]) for b in built if b[2]], 'warnings': warnings,
               'reproducible': None if repro is None else not repro,
               'versions': {v: {s: {'state': st, 'note': n} for s, (st, n) in r.items()} for v, r in (result or {}).items()}}
        with open(folder + '/report.json', 'w', encoding='utf-8') as fh:
            json.dump(rep, fh, indent=1, sort_keys=True)
            fh.write('\n')
        reports.append(rep)
        out += report_text(d['name'], built, imports, result, repro, warnings, seconds, args.imports, args.quiet)
        if failed or any(st in BAD for r in (result or {}).values() for st, _n in r.values()):
            code = 1
        elif repro:
            code = code or 3
    out.append('build and import check %s' % ('FAILED' if code == 1 else 'not reproducible' if code == 3 else 'ok'))
    if args.json:
        print(json.dumps(reports, indent=1, sort_keys=True))
    else:
        print('\n'.join(out))
    return code


def main(argv):
    ap = argparse.ArgumentParser(prog='kextbuild.py', add_help=False)
    ap.add_argument('description', nargs='*')
    ap.add_argument('--lists', default=os.environ.get('KCABI_XNU') or os.path.join(os.path.expanduser('~'), '.cache', 'kcabi', 'xnu'))
    ap.add_argument('--sdk')
    ap.add_argument('--out', default='kextbuild-out')
    ap.add_argument('--abi', action='append', default=[])
    ap.add_argument('--cc')
    ap.add_argument('--from', dest='first')
    ap.add_argument('--to', dest='last')
    ap.add_argument('--repro', action='store_true')
    ap.add_argument('--imports', action='store_true')
    ap.add_argument('--jobs', type=int, default=os.cpu_count() or 4)
    ap.add_argument('--var', action='append', default=[])
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('-h', '--help', action='store_true')
    try:
        args = ap.parse_args(argv)
    except SystemExit:
        print('kextbuild: wrong use, see --help', file=sys.stderr)
        return 2
    if args.help:
        print(__doc__.strip())
        return 0
    try:
        if not args.description:
            raise Usage('need a description file')
        return run(args)
    except (Usage, OSError, ValueError, KeyError) as e:
        print('kextbuild: %s' % e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
