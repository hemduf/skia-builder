"""Select the Build Skia matrix entries for the platforms a run asks for.

The matrix lives in .github/build-skia-matrix.json. A `plan` job filters it
before any build job exists, so a run limited to some platforms only requests
runners for them. Filtering inside each job instead would still queue every
entry, and a platform that is not built would hold the run (and its release
publication) until a capacity-limited macOS runner picked up its empty job.
"""

import argparse
import json
import os
import sys
from pathlib import Path


class SelectionError(ValueError):
    pass


def requested_platforms(platforms):
    """The platform names in a comma-separated list, or None for every platform."""
    names = [name.strip().lower() for name in (platforms or "").split(",")]
    names = [name for name in names if name]
    if not names or names == ["all"]:
        return None
    if "all" in names:
        raise SelectionError("'all' cannot be combined with other platforms")
    return names


def select(entries, platforms):
    """Matrix entries whose platform is requested, in matrix order."""
    names = requested_platforms(platforms)
    if names is None:
        return list(entries)
    known = sorted({entry["platform"] for entry in entries})
    unknown = sorted(set(names) - set(known))
    if unknown:
        raise SelectionError(
            f"unknown platform(s): {', '.join(unknown)}; known: {', '.join(known)}"
        )
    return [entry for entry in entries if entry["platform"] in names]


def describe(entry):
    parts = [entry["platform"], entry["arch"]]
    if entry.get("variant", "gpu") != "gpu":
        parts.append(entry["variant"])
    parts += [entry[key] for key in ("target", "config", "crt") if key in entry]
    where = f" on {entry['os']}"
    if "container" in entry:
        where += f" in {entry['container']['image']}"
    return " ".join(parts) + where


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--platforms", default="all")
    args = parser.parse_args(argv)

    entries = json.loads(args.matrix.read_text())
    try:
        selected = select(entries, args.platforms)
    except SelectionError as error:
        print(f"::error::{error}")
        return 1

    for entry in selected:
        print(f"build {describe(entry)}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"include={json.dumps(selected, separators=(',', ':'))}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
