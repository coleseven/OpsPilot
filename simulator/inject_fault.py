"""CLI for constructing one deterministic fault state in a process."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from .core import ASSET_IDS, FAULT_SCENARIOS, Simulator


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=FAULT_SCENARIOS)
    args = parser.parse_args(argv)

    simulator = Simulator()
    simulator.inject_fault(args.scenario)
    summary = {
        "active_fault": simulator.active_fault,
        "assets": {hostname: str(asset_id) for hostname, asset_id in ASSET_IDS.items()},
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
