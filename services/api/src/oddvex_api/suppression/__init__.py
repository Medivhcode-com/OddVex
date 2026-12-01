"""The suppression hook (P0.6, hard rule 4).

``hook.check`` is the one function every opportunity surface and every notification
channel calls before showing or sending anything. ``verdict`` holds its answer and the
response header (a leaf module, imported by ``board.py``); ``registry`` lists which API
operations are surfaces and which are exempt, each exemption with its reason;
``walkers`` find code that would skip the hook.
"""
