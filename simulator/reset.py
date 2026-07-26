"""CLI for constructing the deterministic healthy simulator baseline."""

from __future__ import annotations

import json
from collections.abc import Sequence

from .core import ASSET_IDS, Simulator


def main(argv: Sequence[str] | None = None) -> int:
    del argv
    simulator = Simulator()
    simulator.reset()
    summary = {
        "active_fault": simulator.active_fault,
        "asset_count": len(simulator.assets),
        "assets": {hostname: str(asset_id) for hostname, asset_id in ASSET_IDS.items()},
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
