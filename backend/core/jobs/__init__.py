"""Durable Python jobs, scheduling and attempt execution.

LocalJob owns queue state and may run attempts in an isolated worker process.
Independent service lifecycle belongs to core.services; user task planning and
answer writeback belong to core.task_pool.
"""
