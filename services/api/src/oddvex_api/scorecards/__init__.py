"""Open scorecards (F12): a public, append-only record of every value flag the value
method raised in the snapshot archive, and how each compared with the closing line.

- ``signals``: the signals scored, their versions and the builder's rules (constants).
- ``builder``: the only code that writes scorecard rows (``scripts/build_scorecards.py``).
- ``service``, ``router``, ``schemas``: the three public read routes.

Everything sits behind the ``open_scorecards`` flag, off by default.
"""
