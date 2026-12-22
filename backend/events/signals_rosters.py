"""Roster placement signals, sent after the placing transaction commits.

Receivers get ``sender=EventSignup`` and ``signup_id``, ``event_id``, ``roster_id``.
"""

from django.dispatch import Signal

seat_assigned = Signal()
signup_promoted = Signal()
seat_released = Signal()
