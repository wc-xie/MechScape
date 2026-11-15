"""PyInstaller entry point for the Electron-owned MechScape service."""

from __future__ import annotations

import argparse
import multiprocessing


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--token", required=True)
    args = parser.parse_args()

    # Import after freeze_support so PyInstaller multiprocessing children do not
    # recursively execute the complete server startup path.
    from mechscape.server.app import run_server

    run_server(port=args.port, token=args.token)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
