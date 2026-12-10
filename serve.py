#!/usr/bin/env python3
"""Harbor WebSocket entrypoint serving `harness.solve` on `$PORT` for PLE."""

from __future__ import annotations

import harness
import taskbridge

if __name__ == "__main__":
    taskbridge.run(harness.solve)
