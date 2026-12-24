#!/usr/bin/env python3
"""Check that the static libraries of a Linux package link on an older system.

A static library records no symbol versions: an object compiled against the
headers of glibc 2.38 simply calls ``__isoc23_strtol``, and the failure only
shows when a consumer links it on a system whose C library does not have that
function. This check makes that failure happen in CI instead.

Every undefined symbol of the package's libraries must be defined by another
library of the package, by the linker, or by one of the reference libraries
(the C library, the C++ library and the system libraries that Skia uses). A
symbol that a reference library defines only with a version newer than the
limit (for example ``GLIBC_2.38`` when the limit is ``GLIBC_2.35``) fails too,
so the check also gives the right answer when the reference libraries are newer
than the minimum.

Run it on the system that defines the minimum (the build container), so that a
symbol which that system does not have at all is reported:

    python3 tools/check_linux_symbols.py build/linux-gpu/lib/Release/x64
"""

import argparse
import fnmatch
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Newest symbol version that the minimum system provides, per version
# namespace: glibc 2.35 (Ubuntu 22.04) and the C++ library of GCC 12.
DEFAULT_MAX_VERSIONS = {
    "GLIBC": "2.35",
    "GLIBCXX": "3.4.30",
    "CXXABI": "1.3.13",
}

# Libraries a consumer of the Linux package links: the C library (libc.so is a
# linker script that adds libc_nonshared.a, where atexit() lives), the C++
# runtime, then what Skia's fontconfig, OpenGL and X11 code calls.
DEFAULT_REFERENCE_LIBRARIES = [
    "libc.so.6",
    "libc_nonshared.a",
    "libm.so.6",
    "ld-linux-x86-64.so.2",
    "libstdc++.so.6",
    "libgcc_s.so.1",
    "libfontconfig.so.1",
    "libGL.so.1",
    "libEGL.so.1",
    "libX11.so.6",
    "libX11-xcb.so.1",
    "libxcb.so.1",
]

LIBRARY_DIRS = [
    "lib/x86_64-linux-gnu",
    "usr/lib/x86_64-linux-gnu",
    "lib64",
    "usr/lib64",
    "lib",
    "usr/lib",
]

# Defined by the linker or by the C runtime's start files, never by a library.
LINKER_SYMBOLS = {
    "_GLOBAL_OFFSET_TABLE_",
    "_DYNAMIC",
    "__dso_handle",
    "__ehdr_start",
    "__executable_start",
    "__bss_start",
    "_edata",
    "_end",
}
LINKER_SYMBOL_PREFIXES = ("__start_", "__stop_")

# nm types of an undefined symbol. Lowercase w and v are weak undefined
# symbols: they may stay undefined at link time, so they are not required.
UNDEFINED_TYPES = {"U"}
WEAK_UNDEFINED_TYPES = {"w", "v"}

VERSION_RE = re.compile(r"^([A-Za-z_]+?)_(\d+(?:\.\d+)*)$")


def parse_nm(text):
    """Parse ``nm -P`` output (GNU or LLVM) into (defined, undefined) sets.

    Member headers (``lib.a[member.o]:`` or ``member.o:``) and blank lines are
    skipped. Names keep any ``@VERSION`` suffix.
    """
    defined = set()
    undefined = set()
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 2 or len(fields[1]) != 1:
            continue
        name, kind = fields[0], fields[1]
        if kind in UNDEFINED_TYPES:
            undefined.add(name)
        elif kind in WEAK_UNDEFINED_TYPES:
            continue
        else:
            defined.add(name)
    return defined, undefined


def split_version(name):
    """``memcpy@@GLIBC_2.14`` -> (``memcpy``, ``GLIBC_2.14``)."""
    base, sep, version = name.partition("@")
    if not sep:
        return name, None
    return base, version.lstrip("@") or None


def reference_symbols(nm_outputs):
    """Map each symbol defined by the reference libraries to its versions.

    An unversioned definition is recorded as None.
    """
    symbols = {}
    for text in nm_outputs:
        defined, _ = parse_nm(text)
        for name in defined:
            base, version = split_version(name)
            symbols.setdefault(base, set()).add(version)
    return symbols


def parse_version(version):
    match = VERSION_RE.match(version or "")
    if not match:
        return None, None
    return match.group(1), tuple(int(part) for part in match.group(2).split("."))


def version_is_too_new(version, max_versions):
    """True when ``version`` is in a limited namespace and above its limit."""
    namespace, numbers = parse_version(version)
    if namespace is None or namespace not in max_versions:
        return False
    _, limit = parse_version(f"{namespace}_{max_versions[namespace]}")
    return numbers > limit


def is_linker_symbol(name):
    return name in LINKER_SYMBOLS or name.startswith(LINKER_SYMBOL_PREFIXES)


def find_problems(libraries, references, max_versions, allowed=()):
    """Return {library: [(symbol, reason)]} for symbols the minimum system lacks.

    ``libraries`` maps each library of the package to its (defined, undefined)
    sets; ``references`` comes from reference_symbols(). A symbol may be
    defined with several versions: it exists on the minimum system when one of
    them is within the limit (the default version of a newer glibc can be a
    newer one, as with ``memcpy@@GLIBC_2.14`` and ``memcpy@GLIBC_2.2.5``).
    Symbols matching one of the ``allowed`` fnmatch patterns are not checked.
    """
    package_defined = set()
    for defined, _ in libraries.values():
        package_defined |= {split_version(name)[0] for name in defined}

    problems = {}
    for library in sorted(libraries):
        _, undefined = libraries[library]
        found = []
        for name in sorted(undefined):
            symbol = split_version(name)[0]
            if symbol in package_defined or is_linker_symbol(symbol):
                continue
            if any(fnmatch.fnmatchcase(symbol, pattern) for pattern in allowed):
                continue
            versions = references.get(symbol)
            if versions is None:
                found.append((symbol, "not defined by the reference libraries"))
            elif all(version_is_too_new(v, max_versions) for v in versions):
                oldest = min(versions, key=lambda v: parse_version(v)[1])
                found.append((symbol, f"needs {oldest}"))
        if found:
            problems[library] = found
    return problems


def find_nm():
    for candidate in ("llvm-nm", "nm"):
        path = shutil.which(candidate)
        if path:
            return path
    raise SystemExit("error: neither llvm-nm nor nm is on PATH")


def run_nm(nm, args, path):
    result = subprocess.run(
        [nm, "-P", *args, str(path)],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(f"error: {nm} failed on {path}:\n{result.stderr}")
    return result.stdout


def find_library(root, soname):
    for directory in LIBRARY_DIRS:
        path = Path(root, directory, soname)
        if path.exists():
            return path
    return None


def demangle(symbols):
    tool = shutil.which("llvm-cxxfilt") or shutil.which("c++filt")
    if not tool or not symbols:
        return {}
    result = subprocess.run(
        [tool], input="\n".join(symbols), capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        return {}
    lines = result.stdout.splitlines()
    if len(lines) != len(symbols):
        return {}
    return {s: d for s, d in zip(symbols, lines) if s != d}


def parse_max_versions(values):
    max_versions = dict(DEFAULT_MAX_VERSIONS)
    for value in values:
        namespace, sep, limit = value.partition("=")
        if not sep or parse_version(f"{namespace}_{limit}")[0] != namespace:
            raise SystemExit(f"error: --max-version expects NAMESPACE=VERSION, got {value!r}")
        max_versions[namespace] = limit
    return max_versions


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("libdir", type=Path, help="directory holding the package's .a libraries")
    parser.add_argument(
        "--max-version",
        action="append",
        default=[],
        metavar="NAMESPACE=VERSION",
        help="newest allowed symbol version (default: "
        + ", ".join(f"{k}={v}" for k, v in DEFAULT_MAX_VERSIONS.items())
        + ")",
    )
    parser.add_argument(
        "--reference",
        action="append",
        default=[],
        type=Path,
        metavar="LIBRARY",
        help="another reference library (.so or .a); may be repeated",
    )
    parser.add_argument(
        "--root",
        default="/",
        help="root of the system whose default reference libraries are used (default: /)",
    )
    parser.add_argument(
        "--allow-undefined",
        action="append",
        default=[],
        metavar="PATTERN",
        help="skip undefined symbols matching this fnmatch pattern (mangled name); "
        "for a library the package knowingly does not ship; may be repeated",
    )
    parser.add_argument("--nm", help="nm to use (default: llvm-nm, else nm)")
    args = parser.parse_args(argv)

    max_versions = parse_max_versions(args.max_version)
    nm = args.nm or find_nm()

    archives = sorted(args.libdir.glob("*.a"))
    if not archives:
        print(f"error: no .a library in {args.libdir}", file=sys.stderr)
        return 2

    missing = []
    reference_paths = []
    for soname in DEFAULT_REFERENCE_LIBRARIES:
        path = find_library(args.root, soname)
        if path is None:
            missing.append(soname)
        else:
            reference_paths.append(path)
    if missing:
        print(
            "error: reference libraries not found under "
            f"{args.root}: {', '.join(missing)}",
            file=sys.stderr,
        )
        return 2
    reference_paths += args.reference

    outputs = []
    for path in reference_paths:
        # libstdc++.so.6 and the others are links to the versioned file.
        real = os.path.realpath(path)
        if real.endswith(".a"):
            outputs.append(run_nm(nm, ["-g", "--defined-only"], real))
        else:
            outputs.append(run_nm(nm, ["-D", "--defined-only"], real))
    references = reference_symbols(outputs)

    libraries = {p.name: parse_nm(run_nm(nm, ["-g"], os.path.realpath(p))) for p in archives}
    problems = find_problems(libraries, references, max_versions, args.allow_undefined)

    limits = ", ".join(f"{k} {v}" for k, v in max_versions.items())
    print(f"Reference libraries ({limits}):")
    for path in reference_paths:
        print(f"  {path}")
    for pattern in args.allow_undefined:
        print(f"Not checked: undefined symbols matching {pattern}")
    if not problems:
        print(f"OK: the {len(archives)} libraries of {args.libdir} need no newer symbol.")
        return 0

    names = demangle(sorted({s for found in problems.values() for s, _ in found}))
    print(f"FAIL: libraries of {args.libdir} need symbols that the minimum system lacks:")
    for library, found in problems.items():
        print(f"  {library}:")
        for symbol, reason in found:
            readable = f" ({names[symbol]})" if symbol in names else ""
            print(f"    {symbol}{readable}: {reason}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
