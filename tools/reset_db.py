#!/usr/bin/env python3
"""Wipe the ATG server database so a fresh test starts from a clean state.

Usage:
    python tools/reset_db.py [db_path]

Honors the ATG_DB_PATH env var when no path argument is given (same default as
the server: atg_server.db).
"""
import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_here))


def reset(path: str) -> None:
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(path + suffix)
            print("removed", path + suffix)
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
        "ATG_DB_PATH", os.path.join(_here, os.pardir, "atg_server.db"))
    reset(path)