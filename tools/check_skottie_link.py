#!/usr/bin/env python3
"""Check that a package links a program that uses Skottie.

Skottie calls Skia's JSON reader, which Skia builds as a library of its own
(jsonreader). A package without it looks complete until a consumer links
Skottie. This check makes that failure happen in CI instead:

- on every platform, the package must hold the header of the reader;
- on every platform, the reader must define skjson::DOM::DOM and every skjson
  symbol that skottie leaves undefined, for each architecture;
- for an architecture that this machine can run, tests/skottie_link/main.cpp is
  compiled, linked with the package and run.

    python3 tools/check_skottie_link.py mac build/mac-gpu/lib --include build/include
"""

import argparse
import platform as host
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_linux_symbols import parse_nm  # noqa: E402

PROGRAM = REPO_ROOT / "tests" / "skottie_link" / "main.cpp"
HEADER = Path("modules", "jsonreader", "SkJSONReader.h")
EMSDK = REPO_ROOT / "build" / "tmp" / "emsdk"
PLATFORMS = ("mac", "ios", "visionos", "win", "linux", "wasm")
# skottie first, then what it calls: static libraries are read in order.
LINK_ORDER = ("skottie", "jsonreader", "sksg", "skshaper", "skunicode_icu",
              "skunicode_libgrapheme", "skunicode_core", "skia")
# The constructor skjson::DOM::DOM, as Clang (Itanium) and MSVC name it.
DOM_CONSTRUCTOR = re.compile(r"^(_?_ZN6skjson3DOMC[12]E|\?\?0DOM@skjson@@)")
# Seconds. A hung tool or program must not hold a runner for hours.
BUILD_TIMEOUT = 600
RUN_TIMEOUT = 120


def library_name(platform, name):
    return f"{name}.lib" if platform == "win" else f"lib{name}.a"


def find_library_dirs(platform, root):
    """Every directory of the package that holds skottie (one per architecture)."""
    return sorted(path.parent for path in root.rglob(library_name(platform, "skottie")))


def reader_problems(skottie, reader):
    """What stops skottie from linking; both are (defined, undefined) symbol sets."""
    problems = []
    if not any(DOM_CONSTRUCTOR.match(name) for name in reader[0]):
        problems.append("the reader does not define skjson::DOM::DOM")
    missing = {name for name in skottie[1] if "skjson" in name} - skottie[0] - reader[0]
    return problems + [f"undefined: {name}" for name in sorted(missing)]


def run(command, timeout, **kwargs):
    return subprocess.run([str(part) for part in command], check=True, text=True,
                          timeout=timeout, **kwargs)


def output(command):
    return run(command, BUILD_TIMEOUT, capture_output=True).stdout


def find_nm():
    path = shutil.which("llvm-nm") or shutil.which("nm")
    if sys.platform == "darwin":
        found = subprocess.run(["xcrun", "--find", "llvm-nm"], capture_output=True, text=True,
                               timeout=BUILD_TIMEOUT)
        path = found.stdout.strip() if found.returncode == 0 else path
    if not path:
        raise SystemExit("error: neither llvm-nm nor nm is on PATH")
    return path


def library_archs(platform, library):
    """The architectures in a library, or [None] where a library has only one."""
    if platform in ("mac", "ios", "visionos"):
        return output(["lipo", "-archs", library]).split()
    return [None]


def symbols(nm, library, arch):
    command = [nm, "-P", "-g"] + ([f"--arch={arch}"] if arch else []) + [library]
    return parse_nm(output(command))


def can_run(platform, directory, arch):
    """Whether this machine runs a program for the libraries in directory."""
    machine = host.machine().lower()
    if platform == "mac":
        return sys.platform == "darwin" and machine == arch
    if platform == "linux":
        names = {"x86_64": "x64", "aarch64": "arm64"}
        return sys.platform == "linux" and names.get(machine) == directory.name
    if platform == "win":
        return sys.platform == "win32" and machine == "amd64" and directory.name == "x64"
    return platform == "wasm"


def commands(platform, directory, arch, include, crt, build_dir):
    """The command that builds the program, and the one that runs it."""
    libraries = [directory / library_name(platform, name) for name in LINK_ORDER]
    libraries = [library for library in libraries if library.is_file()]
    debug = "Debug" in directory.parts
    define = "SK_DEBUG" if debug else "SK_RELEASE"
    if platform == "win":
        program = build_dir / "skottie_link.exe"
        clang = shutil.which("clang-cl") or r"C:\Program Files\LLVM\bin\clang-cl.exe"
        return ([clang, "/nologo", "/std:c++20", "/EHsc", f"/{crt}{'d' if debug else ''}",
                 f"/D{define}", f"/I{include}", PROGRAM, f"/Fo{build_dir}\\", f"/Fe{program}",
                 "/link", *libraries, "advapi32.lib", "dwrite.lib", "ole32.lib",
                 "user32.lib"], [program])
    flags = ["-std=c++20", f"-D{define}", f"-I{include}", PROGRAM, *libraries]
    if platform == "wasm":
        # The archive is built with is_trivial_abi=true; its consumers match it.
        program = build_dir / "skottie_link.js"
        nodes = sorted(EMSDK.glob("node/*/bin/node"))
        node = nodes[-1] if nodes else shutil.which("node")
        return ([EMSDK / "upstream" / "emscripten" / "em++",
                 "-DSK_TRIVIAL_ABI=[[clang::trivial_abi]]", "-sSUPPORT_LONGJMP=wasm",
                 "-sALLOW_MEMORY_GROWTH=1", *flags, "-o", program], [node, program])
    program = build_dir / "skottie_link"
    if platform == "mac":
        system = ["-arch", arch, "-framework", "CoreFoundation", "-framework", "CoreText",
                  "-framework", "CoreGraphics"]
    else:
        system = ["-lfontconfig", "-lpthread", "-ldl"]
    return ["clang++", *flags, *system, "-o", program], [program]


def check(platform, root, include, crt="MT"):
    """Check every architecture of a package. Returns the number of problems."""
    directories = find_library_dirs(platform, root)
    if not directories:
        print(f"error: no {library_name(platform, 'skottie')} below {root}", file=sys.stderr)
        return 1
    nm = find_nm()
    failures = 0
    if not (include / HEADER).is_file():
        print(f"FAIL {include}: no {HEADER.as_posix()}")
        failures += 1
    for directory in directories:
        skottie = directory / library_name(platform, "skottie")
        reader = directory / library_name(platform, "jsonreader")
        if not reader.is_file():
            print(f"FAIL {directory}: no {reader.name}")
            failures += 1
            continue
        for arch in library_archs(platform, skottie):
            name = f"{directory} {arch or ''}".strip()
            try:
                problems = reader_problems(symbols(nm, skottie, arch), symbols(nm, reader, arch))
            except subprocess.CalledProcessError as error:
                problems = [f"{error}\n{error.stderr}"]
            for problem in problems:
                print(f"FAIL {name}: {problem}")
            failures += len(problems)
            if problems:
                continue
            print(f"OK {name}: {reader.name} defines every skjson symbol of {skottie.name}")
            if not can_run(platform, directory, arch):
                print(f"   not linked: this machine does not run {arch or directory.name}")
                continue
            with tempfile.TemporaryDirectory() as temporary:
                build, start = commands(platform, directory, arch, include, crt, Path(temporary))
                try:
                    run(build, BUILD_TIMEOUT)
                    run(start, RUN_TIMEOUT)
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                    print(f"FAIL {name}: {error}")
                    failures += 1
                else:
                    print(f"OK {name}: a Skottie program links and runs")
    return failures


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("platform", choices=PLATFORMS)
    parser.add_argument("libdir", type=Path, help="lib directory of the package")
    parser.add_argument("--include", type=Path, required=True, help="include directory of the package")
    parser.add_argument("--crt", choices=("MT", "MD"), default="MT", help="Windows C runtime")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(line_buffering=True)  # keep the order of our lines and the tools'
    return 1 if check(args.platform, args.libdir.resolve(), args.include.resolve(), args.crt) else 0


if __name__ == "__main__":
    sys.exit(main())
