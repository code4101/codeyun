"""Publish a verified frontend build to yun with an atomic, reversible switch.

Environment/SSH credentials come from xlproject.loadenv and XlHosts. The yun
host is named xlpr0 in the current host registry. Upload and SHA-256 validation
finish before changing the nginx document-root symlink; old releases remain.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import shlex
import sys
import tarfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def deploy_incremental(client, dist: Path, manifest: dict[str, str], release_id: str) -> None:
    """Reuse the shared delta provider; verify before switching the live symlink."""
    from backend.core.runtime.frontend_delta import delta_program, manifest_delta, write_delta_zip
    from backend.core.runtime.frontend_asset_retention import asset_retention_program, prune_frontend_releases
    import inspect
    from backend.core.temp_paths import codeyun_temp_root

    root = "/var/www/codeyun-frontend"
    remote_release = root + "/releases/" + release_id
    remote_zip = root + "/" + release_id + ".zip"
    with client.open_sftp() as sftp:
        previous_manifest = None
        for name in (".deploy-manifest.json", "deployment-manifest.json"):
            try:
                with sftp.open(root + "/current/" + name) as file:
                    previous_manifest = json.loads(file.read().decode("utf-8"))
                break
            except FileNotFoundError:
                continue
        if not isinstance(previous_manifest, dict) or not previous_manifest:
            raise RuntimeError("No live deployment manifest; publish once without --incremental")
        changed, removed = manifest_delta(manifest, previous_manifest)
        archive = write_delta_zip(dist, codeyun_temp_root("frontend-delta") / (release_id + ".zip"), manifest, changed, removed)
        print(json.dumps({"changed": len(changed), "removed": len(removed), "upload_bytes": archive.stat().st_size}), flush=True)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        try:
            sftp.put(str(archive), remote_zip)
        finally:
            archive.unlink(missing_ok=True)
    provider = delta_program(root + "/current", remote_release, remote_zip)
    retention = asset_retention_program(root, remote_release)
    cleanup = inspect.getsource(prune_frontend_releases) + f'\nprune_frontend_releases({root!r}, {remote_release!r})\n'
    remote = f"""
import hashlib, os
from pathlib import Path
root = Path({root!r}).resolve(strict=True)
assert str(root) == {root!r}
previous = (root / 'current').resolve(strict=True)
assert previous.is_relative_to(root / 'releases')
release = Path({remote_release!r})
assert release.parent.resolve(strict=True) == root / 'releases'
assert not release.exists()
archive = Path({remote_zip!r}).resolve(strict=True)
assert archive.parent == root
assert hashlib.sha256(archive.read_bytes()).hexdigest() == {digest!r}
exec({provider!r})
exec({retention!r})
assert (release / 'index.html').is_file(), 'Missing frontend entry; refusing switch'
assert (release / 'lingnet-version.json').is_file(), 'Missing UI version; refusing switch'
link = root / ('.current-' + {release_id!r})
link.symlink_to(release, target_is_directory=True)
os.replace(link, root / 'current')
exec({cleanup!r})
archive.unlink()
print('Verified and switched: ' + str(release))
"""
    _, stdout, stderr = client.exec_command("python3 -c " + shlex.quote(remote), timeout=300)
    output, errors = stdout.read().decode(), stderr.read().decode()
    if stdout.channel.recv_exit_status() != 0:
        raise RuntimeError("Incremental deploy failed before verified switch: " + errors)
    print(output.strip(), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "frontend" / "dist")
    parser.add_argument("--incremental", action="store_true", help="复用已发布文件，只上传差异；要求线上有校验清单")
    parser.add_argument("--host", default="xlpr0")
    parser.add_argument("--user", default="chenkunze")
    args = parser.parse_args()
    dist = args.dist.resolve(strict=True)
    required = ["index.html", "offline-library/index.html", "offline-library/sw.js", "offline-library/runtime-manifest.json"]
    for name in required:
        if not (dist / name).is_file():
            raise SystemExit(f"Incomplete frontend build: {name}")
    # Same as the automatic publisher: nginx serves these via gzip_static/brotli_static, which
    # is ~20% smaller than its on-the-fly gzip for the large bundles.
    from backend.core.runtime.frontend_delta import precompress
    precompress(dist)
    files = sorted(path for path in dist.rglob("*") if path.is_file())
    manifest = {}
    for file in files:
        if file.is_symlink():
            raise SystemExit(f"Build contains a symlink: {file}")
        manifest[file.relative_to(dist).as_posix()] = hashlib.sha256(file.read_bytes()).hexdigest()
    # Another build may clear dist while compression runs. An internally consistent
    # partial manifest is still not a publishable application.
    for name in [*required, 'lingnet-version.json']:
        if name not in manifest or not (dist / name).is_file():
            raise SystemExit(f"Build changed during packaging: {name}; refusing deploy")
    runtime = json.loads((dist / "offline-library/runtime-manifest.json").read_text(encoding="utf-8"))
    for url in runtime["assets"]:
        if url.lstrip("/") not in manifest:
            raise SystemExit(f"Offline runtime dependency is missing: {url}")

    # Support the sibling editable runtime without installing or switching
    # Python environments. All environment loading still uses its public API.
    sys.path.insert(0, str(ROOT.parent / "xlproject" / "src"))
    import xlproject.loadenv  # noqa: F401
    import paramiko
    from pyxllib.prog.xlenv import XlHosts
    from backend.core.temp_paths import codeyun_temp_root

    release = time.strftime("%Y%m%d%H%M%S") + "-offline-" + uuid.uuid4().hex[:6]
    connection = XlHosts.find_link(args.host)
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(connection["ip"], port=XlHosts.find_locator(connection, "ssh"), username=args.user,
                   password=XlHosts.find_passwd(args.host, "ssh", args.user), timeout=20,
                   allow_agent=False, look_for_keys=False)
    if args.incremental:
        try:
            deploy_incremental(client, dist, manifest, release)
        finally:
            client.close()
        return
    archive = codeyun_temp_root("offline-library-release") / (release + ".tar.gz")
    with tarfile.open(archive, "w:gz", compresslevel=3) as tar:
        for file in files:
            tar.add(file, arcname=file.relative_to(dist).as_posix(), recursive=False)
        data = json.dumps(manifest, sort_keys=True).encode()
        info = tarfile.TarInfo("deployment-manifest.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    remote_archive = "/var/www/codeyun-frontend/" + release + ".tar.gz"
    try:
        with client.open_sftp() as sftp:
            sftp.put(str(archive), remote_archive)
        # This script only creates a new static release and switches one
        # symlink. It never resets repositories, restarts backend or deletes
        # previous deployments. Every extracted path stays in the new release.
        parameters = {"release": release, "archive": remote_archive, "sha": sha}
        from backend.core.runtime.frontend_asset_retention import asset_retention_program, prune_frontend_releases
        import inspect
        retain_program = asset_retention_program('/var/www/codeyun-frontend', '/var/www/codeyun-frontend/releases/' + release)
        cleanup = inspect.getsource(prune_frontend_releases) + f'\nprune_frontend_releases("/var/www/codeyun-frontend", {("/var/www/codeyun-frontend/releases/" + release)!r})\n'
        remote = f"""
import hashlib, json, os, pathlib, shutil, tarfile
p = json.loads({json.dumps(json.dumps(parameters))})
root = pathlib.Path('/var/www/codeyun-frontend').resolve(strict=True)
assert str(root) == '/var/www/codeyun-frontend'
archive = pathlib.Path(p['archive']).resolve(strict=True)
assert archive.parent == root
assert hashlib.sha256(archive.read_bytes()).hexdigest() == p['sha'], 'Archive checksum mismatch'
release = root / 'releases' / p['release']
assert not release.exists(), 'Release already exists'
previous = (root / 'current').resolve(strict=True)
assert previous.is_relative_to(root / 'releases'), 'Unexpected current document root'
release.mkdir()
with tarfile.open(archive, 'r:gz') as tar:
    for item in tar.getmembers():
        assert not item.issym() and not item.islnk(), 'Archive contains links'
        assert (release / item.name).resolve().is_relative_to(release), 'Archive path escape'
    tar.extractall(release, filter='data')
manifest = json.loads((release / 'deployment-manifest.json').read_text())
for name, sha in manifest.items():
    assert hashlib.sha256((release / name).read_bytes()).hexdigest() == sha, 'File checksum mismatch: ' + name
# Use the same recovery/retention contract as the automatic publisher.
exec({retain_program!r})
link = root / ('.current-' + p['release'])
link.symlink_to(release, target_is_directory=True)
os.replace(link, root / 'current')
exec({cleanup!r})
archive.unlink()
print(json.dumps({{'release': str(release), 'previous': str(previous), 'verified_files': len(manifest)}}))
"""
        _, stdout, stderr = client.exec_command("python3 -c " + shlex.quote(remote), timeout=180)
        result, errors = stdout.read().decode(), stderr.read().decode()
        if stdout.channel.recv_exit_status() != 0:
            raise RuntimeError(f"Deployment failed, previous release remains unless switch completed: {errors}")
        print(result.strip())
    finally:
        client.close()
        archive.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
