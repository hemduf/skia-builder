"""Publish every Build Skia package that was built, each on its own.

A platform whose job never ran (hosted macOS runners are capacity-limited) no
longer holds back the packages that did build: each one found among the
downloaded artifacts is uploaded to the release, and a missing one is reported
without failing this step, since its build job already carries the failure.
After "Re-run failed jobs" builds it, this step runs again and adds it.

A package the release already holds with the same SHA-256 is left in place, so
re-runs never replace an asset with identical bytes.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def artifact_path(directory, asset):
    """Where actions/download-artifact puts asset: <artifact name>/<asset>."""
    return directory / asset.removesuffix('.zip') / asset


def plan(assets, directory, release_digests, digest=sha256):
    """Split assets into (upload, unchanged, missing).

    release_digests maps an asset name already on the release to its hex
    SHA-256, or to None when GitHub reports no digest for it.
    """
    upload, unchanged, missing = [], [], []
    for asset in assets:
        path = artifact_path(directory, asset)
        if not path.is_file():
            missing.append(asset)
        elif asset in release_digests and release_digests[asset] == digest(path):
            unchanged.append(asset)
        else:
            upload.append(asset)
    return upload, unchanged, missing


def release_digests(release):
    digests = {}
    for asset in release.get('assets', []):
        value = asset.get('digest') or ''
        digests[asset['name']] = value.removeprefix('sha256:') if value.startswith('sha256:') else None
    return digests


def gh(*args, check=True):
    return subprocess.run(['gh', *args], check=check, capture_output=True, text=True)


def fetch_release(repo, tag):
    result = gh('api', f'repos/{repo}/releases/tags/{tag}', check=False)
    if result.returncode != 0:
        if 'Not Found' in result.stdout + result.stderr:
            return None
        raise RuntimeError(f'cannot read release {tag}: {result.stderr.strip()}')
    return json.loads(result.stdout)


def ensure_release(repo, tag, title, notes, prerelease):
    release = fetch_release(repo, tag)
    if release is not None:
        return release
    args = ['release', 'create', tag, '--repo', repo, '--title', title, '--notes', notes]
    if prerelease:
        args.append('--prerelease')
    gh(*args)
    print(f'created release {tag}')
    return fetch_release(repo, tag) or {}


def summarize(upload, unchanged, missing):
    lines = ['## Release assets', '']
    lines += [f'- uploaded `{name}`' for name in upload]
    lines += [f'- unchanged `{name}`' for name in unchanged]
    lines += [f'- **not built in this run** `{name}`' for name in missing]
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--repo', required=True)
    parser.add_argument('--tag', required=True)
    parser.add_argument('--title', required=True)
    parser.add_argument('--notes', required=True)
    parser.add_argument('--prerelease', action='store_true')
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('assets', nargs='+')
    args = parser.parse_args(argv)

    if args.dry_run:
        release = fetch_release(args.repo, args.tag) or {}
    else:
        release = ensure_release(args.repo, args.tag, args.title, args.notes, args.prerelease)
    upload, unchanged, missing = plan(args.assets, args.directory, release_digests(release))

    for asset in upload:
        print(f'{"would upload" if args.dry_run else "uploading"} {asset}')
        if not args.dry_run:
            gh('release', 'upload', args.tag, str(artifact_path(args.directory, asset)),
               '--clobber', '--repo', args.repo)
    for asset in unchanged:
        print(f'unchanged {asset}')
    for asset in missing:
        print(f'::warning::{asset} was not built in this run; the release keeps its previous copy, if any')

    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as stream:
            stream.write(summarize(upload, unchanged, missing))
    return 0


if __name__ == '__main__':
    sys.exit(main())
