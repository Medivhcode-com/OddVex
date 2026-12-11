"""Quiet Mode controls (F11): a user starts and ends their own break.

The silencing itself is P0.6's suppression hook, unchanged; the break is stored in P0.4's
``profile_settings`` user slot through ``profile.service.set_quiet``. This package adds
only the two owner-scoped routes that read and write that slot.
"""
