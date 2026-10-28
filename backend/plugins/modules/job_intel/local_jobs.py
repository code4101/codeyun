"""Local Job registration; imported by ``extensions.register_jobs`` (repeat calls are no-ops)."""
from backend.core.jobs.local_runtime import LocalJobSpec, register_local_job

from .scheduled import JOB_TYPE, RESOURCE_KEY, run_collection_job

register_local_job(LocalJobSpec(
    job_type=JOB_TYPE, title="公开岗位采集", handler=run_collection_job,
    resource_key=RESOURCE_KEY, user_submittable=False,
))
