from __future__ import annotations

import asyncio
import io
import sys

from .protocol import WorkerServer


def main() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    asyncio.run(WorkerServer().run())


if __name__ == "__main__":
    main()
