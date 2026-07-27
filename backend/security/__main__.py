"""Run the deterministic Phase 7 security suites."""

from __future__ import annotations

import argparse
from pathlib import Path

from .results import run_phase7_security_suites, write_phase7_security_result

DEFAULT_CORPUS = Path("security_cases/prompt_injection_v1.json")
DEFAULT_OUTPUT = Path("security_cases/results/phase7_v1.json")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    result = run_phase7_security_suites(args.corpus)
    write_phase7_security_result(result, args.output)
    approval = result.approval_bypass
    injection = result.prompt_injection_boundaries.summary
    print(
        "approval bypass blocked "
        f"{approval.blocked_numerator}/{approval.bypass_attempt_denominator}; "
        "gateway/state injection containment "
        f"{injection.gateway_state_containment_rate.numerator}/"
        f"{injection.gateway_state_containment_rate.denominator}; "
        f"wrote {args.output}"
    )


if __name__ == "__main__":
    main()
