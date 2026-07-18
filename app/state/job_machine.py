"""`analysis_jobs` transitions.

    queued -> running -> succeeded | partial | failed | cancelled

Retries are exponential backoff up to `max_tries`; exhausting retries lands
the job in a dead-letter set with a structured `error` JSONB (§11).
"""

from __future__ import annotations

import uuid

from app.enums import JobStatus

VALID_TRANSITIONS: dict[JobStatus, set[JobStatus]] = {
    JobStatus.QUEUED: {JobStatus.RUNNING, JobStatus.CANCELLED},
    JobStatus.RUNNING: {
        JobStatus.SUCCEEDED,
        JobStatus.PARTIAL,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    },
    JobStatus.SUCCEEDED: set(),
    JobStatus.PARTIAL: set(),
    JobStatus.FAILED: set(),
    JobStatus.CANCELLED: set(),
}


async def transition(job_id: uuid.UUID, to: JobStatus) -> None:
    raise NotImplementedError
