"""Accuracy check: compare our KyberSwap quotes with an independent aggregator (Velora/ParaSwap).

Usage: python collector/crosscheck.py
Read-only, free API, no key. Prints the % difference for 10 EVM quotes.
"""
import sys
import urllib.parse
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rota  # noqa: E402

VELORA = "https://api.paraswap.io/prices/?{qs}"
NETWORK = {"polygon": 137, "base": 8453}
CASES = [  # (chain, from, to, size_brl)
    ("polygon", "USDC", "BRZ", 1000), ("polygon", "BRZ", "USDC", 1000), ("polygon", "USDC", "BRLA", 50000),
    ("polygon", "BRLA", "BRZ", 50000), ("polygon", "USDC", "BRL1", 1000), ("polygon", "BRS", "USDC", 1000),
    ("base", "USDC", "BRLV", 1000), ("base", "BRLV", "USDC", 1000), ("base", "USDC", "BRS", 50000),
    ("base", "BRZ", "BRLA", 1000),
]


def token(cfg, chain, sym):
    if sym == "USDC":
        return {"symbol": "USDC", **cfg["usdc"][chain]}
    return next(c for c in cfg["coins"] if c["chain"] == chain and c["symbol"] == sym)


def main():
    cfg = rota.load_config()
    ref = rota.reference_rate()["rate"]
    print(f"ref {ref:.4f}")
    diffs = []
    for chain, a, b, size in CASES:
        ta, tb = token(cfg, chain, a), token(cfg, chain, b)
        amount = Decimal(size) / ref if a == "USDC" else Decimal(size)
        raw = rota.to_raw(amount, ta["decimals"])
        k = rota.quote_kyber(chain, ta["address"], tb["address"], raw)
        qs = urllib.parse.urlencode({"srcToken": ta["address"], "destToken": tb["address"], "amount": str(raw),
                                     "srcDecimals": ta["decimals"], "destDecimals": tb["decimals"],
                                     "side": "SELL", "network": NETWORK[chain], "version": "6.2"})
        v = rota.fetch_json(VELORA.format(qs=qs))
        vout = int(v["priceRoute"]["destAmount"]) if "priceRoute" in v else None
        kout = k["out_raw"]
        if vout:
            d = (Decimal(kout) - vout) / vout * 100
            diffs.append(abs(d))
            print(f"{chain:8} {a:>5}>{b:<5} R${size:>6}  kyber {rota.from_raw(kout, tb['decimals']):>14.4f}  "
                  f"velora {rota.from_raw(vout, tb['decimals']):>14.4f}  diff {d:+.3f}%")
        else:
            print(f"{chain:8} {a:>5}>{b:<5} R${size:>6}  velora: {v.get('error', v)}")
    if diffs:
        print(f"max |diff| {max(diffs):.3f}%  ({sum(d <= Decimal('0.3') for d in diffs)}/{len(diffs)} within 0.3%)")


if __name__ == "__main__":
    main()
