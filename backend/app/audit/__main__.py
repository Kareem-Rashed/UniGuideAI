"""python -m app.audit verify   -> prints the chain report; exit 1 if the chain is broken."""

from __future__ import annotations

import sys

from .verify import load_rows, verify_rows


def main(argv: list[str]) -> int:
    if argv[1:] != ["verify"]:
        print("usage: python -m app.audit verify", file=sys.stderr)
        return 2
    report = verify_rows(load_rows())
    if report.ok:
        print(f"audit chain OK: {report.rows} rows")
        return 0
    print(f"audit chain BROKEN at id {report.first_bad_id}: {report.reason}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
