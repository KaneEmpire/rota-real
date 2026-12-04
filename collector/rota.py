"""Rota Real quote engine: read-only price collection for BRL stablecoins.

Never builds, signs or sends a transaction. Uses only free public APIs.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal, getcontext
from pathlib import Path

getcontext().prec = 50

HERE = Path(__file__).resolve().parent
TOKENS = HERE / "tokens.json"
USER_AGENT = "rota-real/0.1"
THIN_GAP_PCT = Decimal("-5")  # worse than this = "sem liquidez"

AWESOME_URL = "https://economia.awesomeapi.com.br/json/last/USD-BRL"
PTAX_URL = ("https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
            "CotacaoDolarDia(dataCotacao=@d)?@d='{d}'&$format=json")
KYBER_URL = "https://aggregator-api.kyberswap.com/{chain}/api/v1/routes?{qs}"
JUPITER_URL = "https://lite-api.jup.ag/swap/v1/quote?{qs}"

EXCHANGE_NAMES = {
    "uniswapv3": "Uniswap v3", "uniswap-v4": "Uniswap v4", "uniswap": "Uniswap v2",
    "curve": "Curve", "aerodrome": "Aerodrome", "aerodrome-cl": "Aerodrome CL",
    "balancer-v2": "Balancer", "quickswap-v3": "QuickSwap v3", "pancake-v3": "PancakeSwap v3",
}


class NoRoute(Exception):
    """The source answered but has no route for this pair and size."""


# ---------------------------------------------------------------- HTTP

def fetch_json(url: str, headers: dict | None = None, retries: int = 3, timeout: int = 25):
    """GET a JSON document. Retries on network errors and HTTP 429/5xx."""
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            body = e.read()[:500].decode("utf-8", "replace")
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                last = e
                time.sleep(2 * (attempt + 1))
                continue
            try:
                return {"_http_error": e.code, **json.loads(body)}
            except ValueError:
                return {"_http_error": e.code, "_body": body}
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"request failed after {retries} tries: {last}")


# ---------------------------------------------------------------- reference rate

def parse_awesome(doc: dict) -> dict:
    q = doc["USDBRL"]
    mid = (Decimal(q["bid"]) + Decimal(q["ask"])) / 2
    return {"rate": mid, "source": "Dólar comercial (AwesomeAPI)", "time": q["create_date"]}


def parse_ptax(doc: dict) -> dict | None:
    vals = doc.get("value") or []
    if not vals:
        return None
    q = vals[-1]
    mid = (Decimal(str(q["cotacaoCompra"])) + Decimal(str(q["cotacaoVenda"]))) / 2
    return {"rate": mid, "source": "PTAX (Banco Central)", "time": q["dataHoraCotacao"]}


BRT = timezone(timedelta(hours=-3))


def parse_yahoo(doc: dict) -> dict:
    meta = doc["chart"]["result"][0]["meta"]
    when = datetime.fromtimestamp(int(meta["regularMarketTime"]), BRT).strftime("%Y-%m-%d %H:%M:%S")
    return {"rate": Decimal(str(meta["regularMarketPrice"])), "source": "Dólar comercial (Yahoo Finance)", "time": when}


def parse_coinbase(doc: dict) -> dict:
    rate = Decimal(doc["data"]["rates"]["BRL"])
    when = datetime.now(BRT).strftime("%Y-%m-%d %H:%M:%S")
    return {"rate": rate, "source": "Dólar comercial (Coinbase)", "time": when}


BROWSER_UA = {"User-Agent": "Mozilla/5.0 (compatible; rota-real/0.1)"}
LIVE_SOURCES = [  # tried in order; PTAX is the last resort
    (AWESOME_URL, None, parse_awesome),
    ("https://query1.finance.yahoo.com/v8/finance/chart/BRL=X?interval=1m&range=1d", BROWSER_UA, parse_yahoo),
    ("https://api.coinbase.com/v2/exchange-rates?currency=USD", None, parse_coinbase),
]


def plausible(ref: dict) -> bool:
    return Decimal(3) < ref["rate"] < Decimal(10)


def reference_rate(fetch=fetch_json, today: datetime | None = None) -> dict:
    """Live commercial dollar mid from the first source that answers; falls back to the latest PTAX."""
    for url, headers, parse in LIVE_SOURCES:
        try:
            ref = parse(fetch(url, headers) if headers else fetch(url))
            if plausible(ref):
                return ref
        except Exception:  # noqa: BLE001 - try the next source
            continue
    day = today or datetime.now(timezone.utc)
    for back in range(7):
        d = (day - timedelta(days=back)).strftime("%m-%d-%Y")
        ref = parse_ptax(fetch(PTAX_URL.format(d=d)))
        if ref:
            return ref
    raise RuntimeError("no reference rate available")


# ---------------------------------------------------------------- quote sources

def nice_exchange(name: str) -> str:
    base = name.split("/")[-1]
    if base in EXCHANGE_NAMES:
        return EXCHANGE_NAMES[base]
    words = base.replace("-", " ").replace("_", " ").title().split()
    fixes = {"Cl": "CL", "Ng": "NG", "Amm": "AMM", "Pmm": "PMM", "Aero": "Aerodrome", "Quickswap": "QuickSwap"}
    return " ".join(fixes.get(w, w) for w in words)


def parse_kyber(doc: dict) -> dict:
    if doc.get("code") != 0:
        raise NoRoute(doc.get("message") or f"code {doc.get('code')}")
    rs = (doc.get("data") or {}).get("routeSummary") or {}
    out = rs.get("amountOut")
    if not out or int(out) == 0:
        raise NoRoute("empty route")
    venues = []
    for path in rs.get("route") or []:
        for step in path:
            v = nice_exchange(step.get("exchange", "?"))
            if v not in venues:
                venues.append(v)
    return {"out_raw": int(out), "route": venues}


def parse_jupiter(doc: dict) -> dict:
    if "outAmount" not in doc:
        raise NoRoute(doc.get("error") or doc.get("errorCode") or "no route")
    venues = []
    for step in doc.get("routePlan") or []:
        v = step.get("swapInfo", {}).get("label", "?")
        if v not in venues:
            venues.append(v)
    return {"out_raw": int(doc["outAmount"]), "route": venues}


def quote_kyber(chain: str, token_in: str, token_out: str, amount_raw: int, fetch=fetch_json) -> dict:
    qs = urllib.parse.urlencode({"tokenIn": token_in, "tokenOut": token_out, "amountIn": str(amount_raw)})
    return parse_kyber(fetch(KYBER_URL.format(chain=chain, qs=qs), {"x-client-id": "rota-real"}))


def quote_jupiter(chain: str, token_in: str, token_out: str, amount_raw: int, fetch=fetch_json) -> dict:
    qs = urllib.parse.urlencode({"inputMint": token_in, "outputMint": token_out,
                                 "amount": str(amount_raw), "slippageBps": 50})
    return parse_jupiter(fetch(JUPITER_URL.format(qs=qs)))


ENGINES = {"kyber": quote_kyber, "jupiter": quote_jupiter}


# ---------------------------------------------------------------- jobs and math

def load_config(path: Path = TOKENS) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def to_raw(amount: Decimal, decimals: int) -> int:
    return int((amount * (Decimal(10) ** decimals)).to_integral_value())


def from_raw(raw: int, decimals: int) -> Decimal:
    return Decimal(raw) / (Decimal(10) ** decimals)


def build_jobs(cfg: dict, ref_rate: Decimal) -> list[dict]:
    """Every pair to quote: buy (USDC→coin), sell (coin→USDC), swap (coin→coin, same chain)."""
    jobs = []
    for size in cfg["sizes_brl"]:
        size = Decimal(size)
        for coin in cfg["coins"]:
            usdc = cfg["usdc"][coin["chain"]]
            usdc_tok = {"symbol": "USDC", "address": usdc["address"], "decimals": usdc["decimals"]}
            jobs.append({"kind": "buy", "chain": coin["chain"], "size_brl": size,
                         "frm": usdc_tok, "to": coin, "amount_in": size / ref_rate})
            jobs.append({"kind": "sell", "chain": coin["chain"], "size_brl": size,
                         "frm": coin, "to": usdc_tok, "amount_in": size})
        for a in cfg["coins"]:
            for b in cfg["coins"]:
                if a is not b and a["chain"] == b["chain"]:
                    jobs.append({"kind": "swap", "chain": a["chain"], "size_brl": size,
                                 "frm": a, "to": b, "amount_in": size})
    return jobs


def gap_pct(kind: str, amount_in: Decimal, amount_out: Decimal, ref_rate: Decimal) -> Decimal:
    """Value received vs value given, in reais at the reference rate, minus 1, in %.

    Positive = you get more than a fair 1:1 / commercial-dollar conversion.
    """
    if kind == "buy":      # USDC in, BRL coin out
        ratio = amount_out / (amount_in * ref_rate)
    elif kind == "sell":   # BRL coin in, USDC out
        ratio = (amount_out * ref_rate) / amount_in
    else:                  # BRL coin in, BRL coin out
        ratio = amount_out / amount_in
    return (ratio - 1) * 100


def run_job(job: dict, cfg: dict, ref_rate: Decimal, fetch=fetch_json) -> dict:
    chain = cfg["chains"][job["chain"]]
    row = {"kind": job["kind"], "chain": job["chain"], "size_brl": int(job["size_brl"]),
           "from": job["frm"]["symbol"], "to": job["to"]["symbol"],
           "amount_in": float(round(job["amount_in"], 6)), "engine": chain["engine"]}
    try:
        res = ENGINES[chain["engine"]](chain["slug"], job["frm"]["address"], job["to"]["address"],
                                       to_raw(job["amount_in"], job["frm"]["decimals"]), fetch=fetch)
        out = from_raw(res["out_raw"], job["to"]["decimals"])
        gap = gap_pct(job["kind"], job["amount_in"], out, ref_rate)
        row.update(amount_out=float(round(out, 6)), gap_pct=float(round(gap, 3)), route=res["route"],
                   status="thin" if gap < THIN_GAP_PCT else "ok")
    except NoRoute as e:
        row.update(amount_out=None, gap_pct=None, route=[], status="no_route", reason=str(e)[:120])
    except Exception as e:  # noqa: BLE001 - one failed quote must not stop the run
        row.update(amount_out=None, gap_pct=None, route=[], status="error", reason=str(e)[:120])
    return row


# ---------------------------------------------------------------- exchanges (buy dollar with reais)

EXCHANGES = [
    {"name": "Mercado Bitcoin", "asset": "USDT",
     "url": "https://api.mercadobitcoin.net/api/v4/USDT-BRL/orderbook?limit=1000", "asks": lambda d: d["asks"]},
    {"name": "Mercado Bitcoin", "asset": "USDC",
     "url": "https://api.mercadobitcoin.net/api/v4/USDC-BRL/orderbook?limit=1000", "asks": lambda d: d["asks"]},
    {"name": "Binance", "asset": "USDT",
     "url": "https://data-api.binance.vision/api/v3/depth?symbol=USDTBRL&limit=1000", "asks": lambda d: d["asks"]},
    {"name": "OKX", "asset": "USDT",
     "url": "https://www.okx.com/api/v5/market/books?instId=USDT-BRL&sz=400", "asks": lambda d: d["data"][0]["asks"]},
    {"name": "Foxbit", "asset": "USDT",
     "url": "https://api.foxbit.com.br/rest/v3/markets/usdtbrl/orderbook?depth=100", "asks": lambda d: d["asks"]},
]


def vwap_buy(asks, brl: Decimal):
    """Spend `brl` reais against an ask book [[price, qty], ...]. Returns dollars received, or None if too thin."""
    left, got = Decimal(brl), Decimal(0)
    for level in sorted(asks, key=lambda a: Decimal(str(a[0]))):
        price, qty = Decimal(str(level[0])), Decimal(str(level[1]))
        cost = price * qty
        if cost >= left:
            return got + left / price
        got += qty
        left -= cost
    return None


def collect_exchanges(sizes, fetch=fetch_json) -> list[dict]:
    rows = []
    for ex in EXCHANGES:
        try:
            asks = ex["asks"](fetch(ex["url"], BROWSER_UA))
            if not asks:
                raise ValueError("empty book")
        except Exception as e:  # noqa: BLE001 - one exchange failing must not stop the run
            rows += [{"name": ex["name"], "asset": ex["asset"], "size_brl": int(s), "usd_out": None,
                      "price": None, "status": "error", "reason": str(e)[:80]} for s in sizes]
            continue
        for s in sizes:
            usd = vwap_buy(asks, Decimal(s))
            rows.append({"name": ex["name"], "asset": ex["asset"], "size_brl": int(s),
                         "usd_out": None if usd is None else float(round(usd, 4)),
                         "price": None if usd is None else float(round(Decimal(s) / usd, 4)),
                         "status": "ok" if usd is not None else "thin"})
    return rows


def collect(cfg: dict | None = None, fetch=fetch_json, pause: float = 0.35, now: datetime | None = None) -> dict:
    cfg = cfg or load_config()
    ref = reference_rate(fetch, today=now)
    rows = []
    for job in build_jobs(cfg, ref["rate"]):
        rows.append(run_job(job, cfg, ref["rate"], fetch=fetch))
        if pause:
            time.sleep(pause)
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")
    coins = [{k: c[k] for k in ("symbol", "issuer", "chain", "address", "source", "official")}
             | {"explorer": cfg["chains"][c["chain"]]["explorer"] + c["address"]} for c in cfg["coins"]]
    return {
        "generated_at": stamp,
        "reference": {"rate": float(round(ref["rate"], 4)), "source": ref["source"], "time": ref["time"]},
        "sizes_brl": cfg["sizes_brl"],
        "chains": {k: v["label"] for k, v in cfg["chains"].items()},
        "coins": coins,
        "quotes": rows,
        "exchanges": collect_exchanges(cfg["sizes_brl"], fetch),
    }
