"""Compatibility entry for independent registration actions.

Registration matching owns the application workflow. The independent attendance
client still owns atomic document replacement; callers must not write legacy copies.
"""
from backend.core.attendance.registration_matching import run_independent_registration_action
