# SKIA BUILDER

This is a python script and github actions workflow to manage building static libraries for [SKIA](https://skia.org/).

![output](https://github.com/user-attachments/assets/b40cc273-272c-4f38-a64f-968327408fa5)

The script automates the process of building the libraries for various platforms (macOS, iOS, visionOS, Windows, Linux, WASM). It handles the setup of the build environment, cloning of the Skia repository, configuration of build parameters, and compilation. The script also includes functionality for creating universal binaries for macOS and an XCFramework for apple platforms.

The GN Args are supplied in constants which you will need to tweak if you want to modify the build. The CLI and CI default to `chrome/m158`; pass `-branch`/`skia_branch` to test another Skia branch. CI pins CMake 4.4.3 on every platform so Dawn/Graphite builds use the same CMake behavior across macOS, iOS, visionOS, Windows, Linux and WASM.

## Building

Skia's build scripts requires ninja and python3 to be installed on all platforms.

WebAssembly builds install their own Emscripten release (default `7.0.1`, `-emscripten-version` selects another) into `build/tmp/emsdk` and pass it to GN as `skia_emsdk_dir`. The wasm archive records the release in `wasm-gpu/emscripten_version.txt` and `gn_args.txt`. Link the archive with exactly that release: Emscripten links its own libc++ statically and keeps no ABI between releases. For example, Skia built with 4.0.7 references an out-of-line `std::align` that the libc++ of Emscripten 7 no longer exports.

## Helper commands

There is a Makefile with helper commands to build the libraries for each platform (from macOS/Linux). On windows you can use the `build-win.sh` script.

```bash
make example-mac # Build example for macOS (will also build libSkia etc)
./example/build-mac/example
Image saved as output.png
```

Other options:
```bash
make skia-mac # Build libraries for macOS
make skia-ios # Build libraries for iOS
make skia-linux # Build libraries for Linux x64
make skia-linux-arm64 # Build libraries for Linux ARM64 / Raspberry Pi OS 64-bit
make skia-wasm # Build libraries for WASM
make skia-xcframework # Build XCFramework
make example-mac # Build example for macOS
make example-wasm # Build example for WASM
make serve-wasm # Serve the WASM example
```

## Build script

The script is called as follows

```
build-skia.py [-h] [-config {Debug,Release}] [-archs ARCHS] [-branch BRANCH] [-commit COMMIT] [-emscripten-version VERSION] [--shallow] {mac,ios,visionos,win,linux,wasm,xcframework}
```

## Building on macOS

Note: you may need to call 

```bash
ulimit -n 2048
```

in order to increase the number of files that can be opened at once.

Note: in macOS GPU builds the `wgpu*` functions of `libdawn_combined.a` call Dawn directly. There is no process-wide function table to install, so do not call `dawnProcSetProcs()`: it is not in the macOS library. The other platforms still need that call before the first WebGPU function.

Note: macOS builds target macOS 11+ (Big Sur) by default, applied via `-target` compiler flags and `MACOSX_DEPLOYMENT_TARGET` so that both the Skia libraries and the Dawn CMake sub-build are pinned. The minimum deployment targets are configurable with `-mac-min-version`, `-ios-min-version` and `-visionos-min-version` (e.g. `python3 build-skia.py mac -mac-min-version 12.0`).

### Build for macOS universal (arm64 & x86_64 intel)

```bash
python3 build-skia.py -config Release -branch chrome/m158 mac
```

### Build for iOS (including x86_64 simulator)

```bash
python3 build-skia.py -config Release -branch chrome/m158 ios
```

The device and the simulator are two platforms for the linker, also on arm64, so each has its own package: `skia-build-ios-device-arm64-gpu-release.zip` and `skia-build-ios-simulator-arm64-x86_64-gpu-release.zip`. Both need iOS 14.0 or later. Before packaging, CI runs `tools/check_ios_package.py` on each: every library is there with its architectures, every object is marked for the right platform and minimum iOS, the ICU data finds Chinese and Japanese words as on macOS, and a small program (Ganesh Metal, ICU, the JSON reader and Skottie) links. The same for the simulator:

```bash
python3 build-skia.py ios -target simulator -archs arm64,x86_64 -branch chrome/m158
python3 tools/check_ios_package.py simulator build/ios-gpu/lib --include build/include --icu-data build/share/icudtl.dat
```

In the iOS packages of the releases up to `chrome/m158-jsonreader`, the ICU data is marked as macOS, and Xcode refuses to link it (#32).

Skia embeds a smaller ICU data file on iOS than on macOS. Up to `chrome/m158-ios`, it cannot find Chinese and Japanese words: in most languages each Chinese character is a word (#34). The build now adds three parts of the macOS data to it: the dictionary `cjdict.dict`, and `word.brk` and `ja.res`, without which ICU does not use the dictionary. They add 2.0 MB to a program that uses ICU, and the word rules are then those of macOS; the full macOS data would add 4.3 MB. The rest of the iOS data is unchanged. The visionOS packages keep the data of Skia for iOS, without these words.

### Build an XCFramework

```bash
python3 build-skia.py -config Release -branch chrome/m158 xcframework
```

## Building on Linux / Raspberry Pi

Linux builds support both `x64` and `arm64`. Raspberry Pi support targets a 64-bit Linux userspace (for example Raspberry Pi OS 64-bit).

Install the Linux build dependencies:

```bash
sudo apt-get update
sudo apt-get install -y ninja-build clang libfontconfig1-dev libgl1-mesa-dev libglu1-mesa-dev libx11-xcb-dev libxcb1-dev libxcb-xkb-dev libwayland-dev
```

Build the ARM64 package directly on a Raspberry Pi or another AArch64 Linux machine:

```bash
python3 build-skia.py linux -archs arm64 -variant gpu -config Release -branch chrome/m158
```

or:

```bash
make skia-linux-arm64
```

The GPU variant enables Vulkan and Dawn/Graphite. The generated libraries are written under:

```text
build/linux-gpu/lib/Release/arm64/
```

CI also builds this target natively on GitHub's ARM64 Linux runner and publishes `skia-build-linux-arm64-gpu-release.zip` with full releases.

### Minimum system of the Linux packages

A static library links only on a system whose C and C++ libraries have every function it calls. Each Linux package therefore needs at least the system it was built on:

| Package | Built in | Minimum C library | Minimum C++ library |
|---------|----------|-------------------|---------------------|
| `skia-build-linux-x64-gpu-release.zip`, `skia-build-linux-x64-cpu-release.zip` | `ubuntu:22.04` container, with the C++ headers of GCC 12 (`libstdc++-12-dev`) | glibc 2.35 (Ubuntu 22.04, Yocto kirkstone) | libstdc++ of GCC 12 (`GLIBCXX_3.4.30`, `CXXABI_1.3.13`) |
| `skia-build-linux-arm64-gpu-release.zip`, `skia-build-linux-arm64-cpu-release.zip` | `ubuntu-24.04-arm` runner | glibc 2.39 (Ubuntu 24.04) | not checked: the newest GCC of the runner |

Newer systems link the x64 packages too. Before packaging, CI runs `tools/check_linux_symbols.py` on the x64 libraries: it fails when one of them needs a symbol that glibc 2.35 or the C++ library of GCC 12 does not have (for example `__isoc23_strtol` of glibc 2.38). It needs `nm` or `llvm-nm`:

```bash
python3 tools/check_linux_symbols.py build/linux-gpu/lib/Release/x64
```

Run it on the oldest system the package must support (it uses that system's libraries as the reference); on a newer one it still reports the symbols whose version is newer than the limits (`--max-version GLIBC=2.35` and so on).

To build an x64 package with the same minimum yourself, run the build in Ubuntu 22.04 with `libstdc++-12-dev` installed: Clang takes the C++ headers of the newest GCC it finds.

## Building on Windows 

On Windows, you need to install LLVM in order to compile Skia with clang, as recommened by the authors. Skia M153's Dawn build uses C++20 modules with `clang-cl`, which is supported by the repository's pinned CMake 4.4.3 toolchain.

LLVM should be installed in `C:\Program Files\LLVM\`

```bash
py -3 build-skia.py -config Release -branch chrome/m158 win
```

### Windows ARM64

Build on an x64 machine that has the Visual Studio 2022 "MSVC ARM64 build
tools", or on a Windows ARM64 machine, with a Windows SDK, LLVM and CMake 4.4.3
installed. LLVM 20.1.0, which CI uses, goes with the STL of Visual Studio 2022.
The STL of Visual Studio 2026 needs LLVM 23.1.6 or newer: an older Clang returns
its `std::strong_ordering` in another way than MSVC, and a Debug archive then
aborts in a program that MSVC compiled. CI checks this before each Windows build:

```bash
py -3 build-skia.py win -archs arm64 -variant gpu -config Release -crt MD -branch chrome/m158
```

The workflow cross-compiles ARM64 on `windows-2022` for both Debug/Release and
MT/MD. It publishes `skia-build-win-arm64-gpu[-md]-{release,debug}.zip`;
MD libraries live in `build/win-gpu-md/lib/Release/arm64/` (or `Debug`), and
MT libraries in `build/win-gpu/lib/<config>/arm64/`. Existing x64 paths and
archive names remain unchanged. Use the same CRT and configuration in consumers.

ARM64 preserves Ganesh/OpenGL assembled-interface support, as well as Dawn/Graphite.
Skia M153's `GrGLMakeNativeInterface()` returns `nullptr` on Windows ARM64:
consumers must supply a current GL context and a procedure resolver to
`GrGLMakeAssembledInterface()` (as NativeUI's Pugl renderer does). ANGLE DLLs
remain limited to x64/Win32 in this patch. Rendering therefore requires a
compatible WGL/OpenGL driver or compatibility layer; this patch does not certify
real GPU rendering or NativeUI/Oreto host integration. Those consumers also need
their own ARM64 package selection and Win32 embedding support.
Before packaging, CI checks every COFF archive member is ARM64, requires the
Skia/Dawn libraries, and checks defined Ganesh/OpenGL entry points. To run that
check locally with LLVM tools on PATH:

```bash
py -3 tools/validate_windows_arm64.py build/win-gpu-md/lib/Release/arm64
```

### Publish the reviewed ARM64 packages without rebuilding

The existing **Build Skia** manual workflow accepts `publish_arm64_run_id`.
Leave it empty for the ordinary build flow. Set it to `44118742917` for the
reviewed M153 ARM64 artifacts; `publish_arm64_dry_run` defaults to `true` and
verifies the packages and produces a publication manifest without uploading.
After reviewing that result, dispatch from `main` with the same run ID and
`publish_arm64_dry_run=false` to add only missing ARM64 assets to the existing
`chrome/m153` release. Matching existing assets are skipped; conflicts fail.
No tags, releases, x64 assets or existing binaries are replaced.

Publication is restricted to the reviewed source SHA and four measured ZIP
hashes in `tools/publish_windows_arm64.py`; another source run needs an explicit
manifest update. The workflow verifies source ancestry in `main`, every Windows
job and the four ARM64 validation steps, artifact provenance and wrapper digests,
safe inner paths, COFF ARM64 library members and build metadata. The source run
has unrelated cancelled macOS jobs, so its overall conclusion is not described
as green: the gate qualifies the successful Windows jobs only. Runtime graphics
and NativeUI/Oreto integration remain separate qualification.

### CRT linkage (/MT vs /MD)

By default Windows libraries are built with the static CRT (`/MT`, `/MTd` for Debug). Pass `-crt MD` to build against the dynamic CRT (`/MD`, `/MDd` for Debug) instead — this also switches Dawn's CMake build to `MultiThreadedDLL` (`MultiThreadedDebugDLL` for Debug). MD builds are output to `build/win-gpu-md/lib/` so they don't collide with the default MT output in `build/win-gpu/lib/`.

```bash
py -3 build-skia.py -config Release -branch chrome/m158 -crt MD win
```

In CI, MD builds are published as separate zips: `skia-build-win-x64-gpu-md-release.zip` and `skia-build-win-x64-gpu-md-debug.zip` (the existing MT artifact names are unchanged).

### ANGLE

Windows x64/Win32 GPU builds enable ANGLE (`skia_use_angle=true`). The Windows packages include `libEGL.dll`/`libGLESv2.dll` and their import libs (`libEGL.dll.lib`/`libGLESv2.dll.lib`) alongside the Skia libraries, plus the ANGLE headers (EGL, GLES2/3, KHR) under `include/angle/` — add that directory to your include paths to use `<EGL/egl.h>` etc. The ANGLE DLLs are self-contained, so the same DLLs work with both MT and MD packages.

## Linking Skottie

Skottie calls Skia's JSON reader, which is a library of its own: `libjsonreader.a` (`jsonreader.lib` on Windows), with the header `modules/jsonreader/SkJSONReader.h`. Packages built before December 2026 do not have it, and Skottie does not link with them. Static libraries are read in order, so name the users first:

```text
skottie jsonreader sksg skshaper skunicode_icu skunicode_core skia
```

Skia is built without RTTI: compile a file that derives from a Skia class (`skresources::ResourceProvider`, `skottie::MarkerObserver`) with `-fno-rtti` (`/GR-` with MSVC).

Before packaging, CI runs `tools/check_skottie_link.py` for every platform. It checks that the reader defines every symbol that Skottie needs from it. Where the runner can run the result, it also builds and runs `tests/skottie_link/main.cpp` with the package:

```bash
python3 tools/check_skottie_link.py mac build/mac-gpu/lib --include build/include
```

## CI / GitHub Actions

The repository includes a GitHub Actions workflow (`.github/workflows/build-skia.yml`) that builds all platforms in parallel and creates releases tagged with the Skia branch name.

Linux is built for both x64 and ARM64; the x64 job runs in an `ubuntu:22.04` container on `ubuntu-latest`, so that its package links with glibc 2.35 (see [Minimum system of the Linux packages](#minimum-system-of-the-linux-packages)), and the ARM64 job runs natively on `ubuntu-24.04-arm` and is suitable for Raspberry Pi OS 64-bit / generic AArch64 Linux targets.

### Workflow Inputs

| Input | Description | Default |
|-------|-------------|---------|
| `skia_branch` | Skia branch to build | `chrome/m158` |
| `skia_commit` | Full Skia commit to build; every job of a run builds the same one. The run does not check that it belongs to `skia_branch` | head of the branch when the run starts |
| `platforms` | Platforms to build (comma-separated `mac`, `ios`, `visionos`, `win`, `linux`, `wasm`, or `all`); a subset requests runners and publishes packages only for those platforms | `all` |
| `skip_release` | Skip creating release | `false` |
| `test_mode` | Skip build, create dummy files | `false` |

### Trigger Builds

```bash
# Build all platforms and create release
gh workflow run build-skia.yml

# Build specific platform(s) without creating a release
gh workflow run build-skia.yml -f platforms=visionos -f skip_release=true
gh workflow run build-skia.yml -f platforms=mac,ios -f skip_release=true
gh workflow run build-skia.yml -f platforms=linux -f skip_release=true
gh workflow run build-skia.yml -f platforms=win -f skip_release=true

# Build with a different Skia branch
gh workflow run build-skia.yml -f skia_branch=chrome/m159
```

### Check CI Status

```bash
gh run list
gh run view <run-id> --log-failed
```

### Create XCFramework from Existing Release

If you've already built all platforms, you can create an XCFramework without rebuilding:

```bash
gh workflow run create-xcframework.yml -f release_tag=chrome/m158
```

This downloads mac, ios, and visionos artifacts from the specified release and creates a combined XCFramework.
