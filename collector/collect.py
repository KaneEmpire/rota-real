"""Collect quotes and write site/data/quotes.json.

Usage:  python collector/collect.py            write the data file
        python collector/collect.py --print    also print a summary table

Keeps the previous file if fewer than MIN_OK of the quotes worked, so a bad run
never replaces good data.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rota  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "site" / "data" / "quotes.json"
MIN_OK = 0.3


def summary(data: dict) -> str:
    lines = [f"Generated {data['generated_at']} | ref {data['reference']['rate']} ({data['reference']['source']})",
             f"{'kind':5} {'chain':8} {'pair':12} {'R$':>8} {'gap %':>8}  status  route"]
    for q in data["quotes"]:
        gap = "" if q["gap_pct"] is None else f"{q['gap_pct']:+.2f}"
        lines.append(f"{q['kind']:5} {q['chain']:8} {q['from'] + '>' + q['to']:12} {q['size_brl']:>8} {gap:>8}  "
                     f"{q['status']:7} {', '.join(q['route'])}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", action="store_true", help="print a summary table")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()

    data = rota.collect()
    ok = sum(q["status"] in ("ok", "thin") for q in data["quotes"])
    total = len(data["quotes"])
    if args.print:
        print(summary(data))
    print(f"{ok}/{total} quotes with a route")
    if total == 0 or ok / total < MIN_OK:
        print("Too few quotes; keeping the previous data file.", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
