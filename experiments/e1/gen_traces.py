#!/usr/bin/env python3
"""Write the seeded synthetic BHO3 traces of the reduced E1 experiment (PRACLeak, 24 November 2026).

Line format read by BHO3: "<bubble_count> <load_addr>" (decimal). The address layout follows
PRACLeak/scripts/util_scripts/gen_covert_channel.py: addr = ((row << 12) | low) << 6, where `low`
selects rank, bank group and bank under RoCoRaBaCh.
Usage: gen_traces.py [OUTPUT_DIR], default experiments/e1/traces (ignored by Git; runs hash the copies).
"""
import random
import sys
from pathlib import Path

SEED = 1
LINES = 400000


def addr(row, low):
    return ((row << 12) | low) << 6


def main(output):
    output.mkdir(parents=True, exist_ok=True)
    random.seed(SEED)
    # Blocking background core: random rows in bank field 18. It decides when the run ends.
    with (output / "observer.trace").open("w") as f:
        for _ in range(LINES):
            f.write(f"20 {addr(random.randrange(1, 60000), 18)}\n")
    # No-wait hammering core (BHO3 flushes its lines): cycles over 8 rows in bank field 0.
    with (output / "aggressor.trace").open("w") as f:
        for i in range(LINES):
            f.write(f"0 {addr(100 + 4 * (i % 8), 0)}\n")
    # No-wait probe core: distinct rows in bank field 19, never the aggressor's rows.
    with (output / "probe.trace").open("w") as f:
        for i in range(LINES):
            f.write(f"50 {addr(1000 + (i % 50000), 19)}\n")
    # PRACLeak's BHO3 treats the last no-wait core as flush-only, so it gets a dummy trace.
    (output / "flush.trace").write_text(f"0 {addr(0, 40)}\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "traces")
