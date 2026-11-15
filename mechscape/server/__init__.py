"""``mechscape-server`` — the localhost FastAPI service the web app talks to.

No science lives here: every handler calls a ``mechscape.preprocess`` /
``mechscape.align`` op, exactly as the CLI does.
"""

from mechscape.server.app import create_app, run_server

__all__ = ["create_app", "run_server"]
