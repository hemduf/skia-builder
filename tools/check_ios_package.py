#!/usr/bin/env python3
"""Check that an iOS package links a program for the device or the simulator.

A static library is not linked when it is built, so a package can look complete
and still fail in every program. For each architecture that the target needs,
this checks that:

- the directory holds every library that build-skia.py builds for iOS;
- each library has the architecture;
- every object of the library is marked for the platform of the target (the
  simulator is a platform of its own) and for the minimum iOS of the build;
- tests/ios_link/main.mm (Ganesh Metal, ICU, the JSON reader and Skottie) links
  for that minimum, without a warning of the linker. skparagraph, svg and
  skshaper are linked whole, because the program calls nothing in them.

    python3 tools/check_ios_package.py device build/ios-gpu/lib --include build/include
"""

import argparse
import importlib.util
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PROGRAM = REPO_ROOT / "tests" / "ios_link" / "main.mm"
# target: (platform number of LC_BUILD_VERSION, SDK, suffix of the triple, architectures)
TARGETS = {
    "device": (2, "iphoneos", "", ("arm64",)),
    "simulator": (7, "iphonesimulator", "-simulator", ("arm64", "x86_64")),
}
# Users first: static libraries are read in order.
LINK_ORDER = ("skparagraph", "svg", "skottie", "jsonreader", "sksg", "skshaper",
              "skunicode_icu", "skunicode_core", "skia")
WHOLE = ("skparagraph", "svg", "skshaper")
FRAMEWORKS = ("CoreFoundation", "CoreGraphics", "CoreText", "Foundation", "Metal")
# Seconds. A hung tool must not hold a runner for hours.
TIMEOUT = 600


def build_script():
    spec = importlib.util.spec_from_file_location("build_skia", REPO_ROOT / "build-skia.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def output(command):
    return subprocess.run([str(part) for part in command], check=True, text=True,
                          capture_output=True, timeout=TIMEOUT).stdout


def object_versions(text):
    """{object: (platform, minimum system)} of `otool -l`, None for an object without one."""
    versions, name, platform = {}, None, None
    for line in text.splitlines():
        member = re.match(r"^\S.*\((.+)\):$", line)
        if member:
            # Two objects of a library may have the same name.
            name, platform = (member.group(1), len(versions)), None
            versions[name] = None
            continue
        words = line.split()
        if len(words) != 2 or name is None:
            continue
        if words[0] == "cmd":
            platform = "" if words[1] == "LC_BUILD_VERSION" else None
        elif words[0] == "platform" and platform == "":
            platform = words[1]
        elif words[0] == "minos" and platform:
            versions[name] = (platform, words[1])
    return versions


def same_version(first, second):
    """Whether two versions are equal; the compiler writes 15 as 15.0."""
    def parts(version):
        return re.sub(r"(\.0+)+$", "", version)
    return parts(first) == parts(second)


def version_problems(versions, platform, minimum):
    """The objects that are not built for this platform and minimum system."""
    if not versions:
        return ["no object"]
    problems = []
    for (name, _), found in versions.items():
        if found is None:
            problems.append(f"{name} has no platform")
        elif found[0] != str(platform) or not same_version(found[1], minimum):
            problems.append(f"{name} is for platform {found[0]}, minimum {found[1]}; "
                            f"expected platform {platform}, minimum {minimum}")
    return problems


def link_command(target, directory, arch, include, minimum, program):
    _, sdk, suffix, _ = TARGETS[target]
    libraries = [("-Wl,-force_load," if name in WHOLE else "") + str(directory / f"lib{name}.a")
                 for name in LINK_ORDER]
    frameworks = [part for name in FRAMEWORKS for part in ("-framework", name)]
    return ["xcrun", "--sdk", sdk, "clang++", "-std=c++20", "-fobjc-arc", "-DSK_RELEASE",
            "-target", f"{arch}-apple-ios{minimum}{suffix}", f"-I{include}", PROGRAM,
            *libraries, *frameworks, "-Wl,-fatal_warnings", "-o", program]


def check(target, root, include, minimum, libraries):
    """Check every architecture of a package. Returns the number of problems."""
    platform, _, _, archs = TARGETS[target]
    failures = 0

    def fail(message):
        nonlocal failures
        failures += 1
        print(f"FAIL {message}")

    for arch in archs:
        directory = root / "Release" / f"{target}-{arch}"
        before = failures
        for name in libraries:
            library = directory / name
            if not library.is_file():
                fail(f"{library}: not in the package")
                continue
            try:
                slices = output(["lipo", "-archs", library]).split()
                if arch not in slices:
                    fail(f"{library}: has {' '.join(slices)}, not {arch}")
                for part in slices:
                    versions = object_versions(output(["otool", "-arch", part, "-l", library]))
                    for problem in version_problems(versions, platform, minimum):
                        fail(f"{library} {part}: {problem}")
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                fail(f"{library}: {error}\n{error.stderr or ''}")
        if failures != before:
            continue
        print(f"OK {directory}: {len(libraries)} libraries for platform {platform}, "
              f"minimum iOS {minimum}")
        with tempfile.TemporaryDirectory() as temporary:
            try:
                output(link_command(target, directory, arch, include, minimum,
                                    Path(temporary, "ios_link")))
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                fail(f"{directory}: the program does not link\n{error.stderr or error}")
            else:
                print(f"OK {directory}: a Ganesh Metal program links")
    return failures


def main(argv=None):
    build_skia = build_script()
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("target", choices=TARGETS)
    parser.add_argument("libdir", type=Path, help="lib directory of the package")
    parser.add_argument("--include", type=Path, required=True, help="include directory of the package")
    parser.add_argument("--min-version", default=build_skia.IOS_MIN_VERSION,
                        help="minimum iOS of the build (default: %(default)s)")
    args = parser.parse_args(argv)
    libraries = build_skia.LIBS["ios"] + build_skia.GPU_LIBS["ios"]
    return 1 if check(args.target, args.libdir.resolve(), args.include.resolve(),
                      args.min_version, libraries) else 0


if __name__ == "__main__":
    sys.exit(main())
