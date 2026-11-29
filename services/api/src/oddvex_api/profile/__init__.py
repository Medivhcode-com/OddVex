"""Profile settings (P0.4): one row per account, the same on every client.

``reader`` is what other server code calls (the suppression hook, state-dependent
features, the placement join); ``service`` is the only module that writes a row.
"""
