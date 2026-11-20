"""Supervisor-owned release observations, outside the live backend watch boundary.

Revisions fingerprint watched disk inputs, not Python's entire imported module graph.
A healthy launch is confirmed only if inputs remained unchanged through readiness.
Local API revisions are intentionally excluded (their own status API is authoritative).
"""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time


def status_path(root):
    key=hashlib.sha1(os.path.normcase(os.path.abspath(root)).encode()).hexdigest()[:16]
    return Path(tempfile.gettempdir())/'codeyun'/f'dev-release-{key}.json'


def read_status(root):
    try:
        result=json.loads(status_path(root).read_text(encoding='utf-8'))
    except (OSError,ValueError):
        return {'state':'unavailable','message':'No staged supervisor status; current supervisor may use outer/off.'}
    result['stale']=time.time()-result['observed_at']>30
    return result


class ReleaseState:
    def __init__(self,root,files):
        self.root=Path(root).resolve();self.files=files;self.cache={}
        self.launch={};self.confirmed=None;self.last_healthy=None;self.launch_at=None
        self.pid=None;self.error=None;self.ready=False;self.changed_during_start=False
        self.last_failure=None

    def capture(self):
        found={}
        for filename in self.files(str(self.root)):
            path=Path(filename);key=os.path.relpath(path,self.root).replace('\\','/')
            stat=path.stat();signature=(stat.st_mtime_ns,stat.st_size)
            cached=self.cache.get(key)
            if cached is None or cached[0]!=signature:
                cached=(signature,hashlib.sha256(path.read_bytes()).hexdigest())
                after=path.stat()
                if (after.st_mtime_ns,after.st_size)!=signature:
                    raise OSError("Source changed during snapshot")
                self.cache[key]=cached
            found[key]=cached[1]
        self.cache={k:v for k,v in self.cache.items() if k in found}
        return found

    @staticmethod
    def revision(snapshot):
        return hashlib.sha256(json.dumps(snapshot,sort_keys=True).encode()).hexdigest()

    def begin(self):
        # Snapshot failures are visible, never allowed to crash the supervisor.
        try:
            snapshot=self.capture(); snapshot_error=None
        except OSError as exc:
            snapshot={}; snapshot_error=f"{type(exc).__name__}: launch snapshot unavailable"
        self.launch=snapshot;self.launch_at=time.time();self.confirmed=None
        self.ready=False;self.changed_during_start=snapshot_error is not None;self.error=snapshot_error
        return snapshot

    def record_failure(self, reason, pid, exit_code=None):
        """Retain the last failed attempt even when self-healing starts immediately."""
        if self.last_failure and self.last_failure["pid"] == pid:
            return
        self.last_failure = dict(reason=reason, pid=pid, exit_code=exit_code,
                                 at=time.time(), launch_revision=self.revision(self.launch))

    def observe(self,pid,healthy,exit_code=None):
        self.pid=pid
        try:
            disk=self.capture();self.error=None
        except OSError as exc:
            self.error=f'{type(exc).__name__}: source snapshot unavailable'
            disk=None
        changed=[] if disk is None else sorted(k for k in disk.keys()|self.launch.keys() if disk.get(k)!=self.launch.get(k))
        if not self.ready and changed:self.changed_during_start=True
        if healthy and not self.ready:
            self.ready=True
            if not self.changed_during_start and disk is not None:
                self.confirmed=self.revision(self.launch);self.last_healthy=self.confirmed
        state=('failed' if exit_code is not None else 'unverified' if disk is None else 'unhealthy' if healthy is False else
               'starting' if not self.ready else 'unverified' if self.confirmed is None else
               'pending' if changed else 'active')
        payload=dict(state=state,pid=pid,supervisor_pid=os.getpid(),observed_at=time.time(),
            mode='staged',launch_at=self.launch_at,launch_revision=self.revision(self.launch),
            confirmed_launch_revision=self.confirmed,last_healthy_revision=self.last_healthy,
            disk_revision=self.revision(disk) if disk is not None else None,
            pending_files=changed,changed_during_start=self.changed_during_start,error=self.error,
            exit_code=exit_code,healthy=healthy,last_failure=self.last_failure)
        path=status_path(self.root);path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_suffix(f'.{os.getpid()}.tmp')
        temporary.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
        os.replace(temporary,path)
        return payload
