"""Unit tests for the Rota Real quote engine. No network: every fetch is faked."""
import sys
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collector"))
import rota  # noqa: E402

AWESOME = {"USDBRL": {"bid": "5.7034", "ask": "5.7040", "create_date": "2026-12-04 19:07:09"}}
YAHOO = {"chart": {"result": [{"meta": {"regularMarketPrice": 5.7034, "regularMarketTime": 1796423369}}]}}
COINBASE = {"data": {"currency": "USD", "rates": {"BRL": "5.7009"}}}
PTAX = {"value": [{"cotacaoCompra": 5.6059, "cotacaoVenda": 5.6065, "dataHoraCotacao": "2026-12-03 13:07:19"}]}
KYBER_OK = {"code": 0, "message": "successfully", "data": {"routeSummary": {
    "amountOut": "5824772671708219762273",
    "route": [[{"exchange": "uniswapv3"}, {"exchange": "pmm-8/uniswapv3"}], [{"exchange": "uniswap-v4"}]]}}}
KYBER_NONE = {"code": 4008, "message": "route not found"}
JUP_OK = {"inAmount": "1000000000", "outAmount": "5742276494",
          "routePlan": [{"swapInfo": {"label": "Meteora DLMM"}}, {"swapInfo": {"label": "Meteora DLMM"}}]}
JUP_NONE = {"_http_error": 400, "error": "No routes found", "errorCode": "NO_ROUTES_FOUND"}

CFG = {
    "chains": {"polygon": {"label": "Polygon", "engine": "kyber", "slug": "polygon", "explorer": "https://x/"},
               "solana": {"label": "Solana", "engine": "jupiter", "slug": "solana", "explorer": "https://y/"}},
    "usdc": {"polygon": {"address": "0xUSDC", "decimals": 6}, "solana": {"address": "USDCmint", "decimals": 6}},
    "coins": [
        {"symbol": "BRZ", "issuer": "T", "chain": "polygon", "address": "0xBRZ", "decimals": 18, "source": "s", "official": True},
        {"symbol": "BRLA", "issuer": "A", "chain": "polygon", "address": "0xBRLA", "decimals": 18, "source": "s", "official": False},
        {"symbol": "BRS", "issuer": "N", "chain": "solana", "address": "BRSmint", "decimals": 6, "source": "s", "official": True},
    ],
    "sizes_brl": [1000, 50000],
}


class ReferenceRate(unittest.TestCase):
    def test_awesome_mid(self):
        ref = rota.reference_rate(lambda url, h=None: AWESOME)
        self.assertEqual(ref["rate"], Decimal("5.7037"))
        self.assertIn("AwesomeAPI", ref["source"])

    def test_falls_back_to_yahoo(self):
        def fetch(url, h=None):
            if "awesomeapi" in url:
                return {"_http_error": 429, "_body": "limit"}
            if "yahoo" in url:
                self.assertIn("Mozilla", h["User-Agent"])
                return YAHOO
            raise AssertionError(url)
        ref = rota.reference_rate(fetch)
        self.assertEqual(ref["rate"], Decimal("5.7034"))
        self.assertIn("Yahoo", ref["source"])

    def test_falls_back_to_coinbase(self):
        def fetch(url, h=None):
            if "coinbase" in url:
                return COINBASE
            raise RuntimeError("down")
        ref = rota.reference_rate(fetch)
        self.assertEqual(ref["rate"], Decimal("5.7009"))
        self.assertIn("Coinbase", ref["source"])

    def test_implausible_rate_is_skipped(self):
        def fetch(url, h=None):
            if "awesomeapi" in url:
                return {"USDBRL": {"bid": "0", "ask": "0", "create_date": "x"}}
            if "yahoo" in url:
                return YAHOO
            raise AssertionError(url)
        self.assertIn("Yahoo", rota.reference_rate(fetch)["source"])

    def test_falls_back_to_ptax_and_skips_empty_days(self):
        calls = []

        def fetch(url, h=None):
            if "olinda" not in url:
                raise RuntimeError("down")
            calls.append(url)
            return PTAX if len(calls) >= 2 else {"value": []}

        ref = rota.reference_rate(fetch, today=datetime(2026, 12, 6, tzinfo=timezone.utc))
        self.assertEqual(ref["rate"], Decimal("5.6062"))
        self.assertIn("PTAX", ref["source"])
        self.assertIn("12-05-2026", calls[1])

    def test_raises_when_nothing(self):
        def fetch(url, h=None):
            if "olinda" not in url:
                raise RuntimeError("down")
            return {"value": []}
        with self.assertRaises(RuntimeError):
            rota.reference_rate(fetch)


class Parsers(unittest.TestCase):
    def test_kyber_ok_dedupes_venues(self):
        res = rota.parse_kyber(KYBER_OK)
        self.assertEqual(res["out_raw"], 5824772671708219762273)
        self.assertEqual(res["route"], ["Uniswap v3", "Uniswap v4"])

    def test_kyber_no_route(self):
        with self.assertRaises(rota.NoRoute):
            rota.parse_kyber(KYBER_NONE)

    def test_kyber_zero_out_is_no_route(self):
        doc = {"code": 0, "data": {"routeSummary": {"amountOut": "0", "route": []}}}
        with self.assertRaises(rota.NoRoute):
            rota.parse_kyber(doc)

    def test_jupiter_ok(self):
        res = rota.parse_jupiter(JUP_OK)
        self.assertEqual(res, {"out_raw": 5742276494, "route": ["Meteora DLMM"]})

    def test_jupiter_no_route(self):
        with self.assertRaises(rota.NoRoute):
            rota.parse_jupiter(JUP_NONE)


class Math(unittest.TestCase):
    ref = Decimal("5.7")

    def test_buy_fair(self):
        self.assertEqual(rota.gap_pct("buy", Decimal(100), Decimal(570), self.ref), 0)

    def test_buy_premium(self):
        self.assertAlmostEqual(float(rota.gap_pct("buy", Decimal(100), Decimal(581.4), self.ref)), 2.0, places=6)

    def test_sell_discount(self):
        # sell R$570 of coin, get 98 USDC (worth R$558.6) -> -2%
        self.assertAlmostEqual(float(rota.gap_pct("sell", Decimal(570), Decimal(98), self.ref)), -2.0, places=6)

    def test_swap(self):
        self.assertAlmostEqual(float(rota.gap_pct("swap", Decimal(1000), Decimal(1003), self.ref)), 0.3, places=6)

    def test_raw_round_trip(self):
        self.assertEqual(rota.to_raw(Decimal("1.5"), 18), 1500000000000000000)
        self.assertEqual(rota.from_raw(1500000, 6), Decimal("1.5"))


class Jobs(unittest.TestCase):
    def test_job_counts(self):
        jobs = rota.build_jobs(CFG, Decimal("5"))
        per_size = 3 * 2 + 2  # buy+sell per coin, plus BRZ<->BRLA on polygon
        self.assertEqual(len(jobs), per_size * 2)
        self.assertFalse(any(j["kind"] == "swap" and j["chain"] == "solana" for j in jobs))

    def test_buy_amount_is_size_over_rate(self):
        job = next(j for j in rota.build_jobs(CFG, Decimal("5")) if j["kind"] == "buy")
        self.assertEqual(job["amount_in"], Decimal(200))


class Exchanges(unittest.TestCase):
    ASKS = [["5.80", "100"], ["5.79", "100"], ["5.81", "1000"]]  # unsorted on purpose

    def test_vwap_within_first_level(self):
        self.assertEqual(rota.vwap_buy(self.ASKS, Decimal("579")), Decimal(100))

    def test_vwap_walks_levels(self):
        # 100 @5.79 (579) + 100 @5.80 (580) + 58.1 / 5.81 = 10 -> 210
        self.assertEqual(rota.vwap_buy(self.ASKS, Decimal("1217.1")), Decimal(210))

    def test_vwap_too_thin(self):
        self.assertIsNone(rota.vwap_buy(self.ASKS, Decimal("100000")))

    def test_collect_exchanges_formats_and_errors(self):
        books = {"mercadobitcoin": {"asks": self.ASKS}, "binance": {"asks": self.ASKS},
                 "okx": {"data": [{"asks": [["5.79", "100", "0", "1"]]}]}}

        def fetch(url, h=None):
            for k, v in books.items():
                if k in url:
                    return v
            raise RuntimeError("blocked")
        rows = rota.collect_exchanges([579, 1e9], fetch)
        by = {(r["name"], r["asset"], r["size_brl"]): r for r in rows}
        self.assertEqual(by[("OKX", "USDT", 579)]["usd_out"], 100.0)
        self.assertEqual(by[("OKX", "USDT", 579)]["price"], 5.79)
        self.assertEqual(by[("Binance", "USDT", 1000000000)]["status"], "thin")
        self.assertEqual(by[("Foxbit", "USDT", 579)]["status"], "error")
        self.assertEqual(len(rows), len(rota.EXCHANGES) * 2)


class RunAndCollect(unittest.TestCase):
    def fake_fetch(self, url, h=None):
        if "awesomeapi" in url:
            return AWESOME
        if "kyberswap" in url:
            self.assertEqual(h, {"x-client-id": "rota-real"})
            return KYBER_NONE if "tokenIn=0xBRLA" in url else KYBER_OK
        if "jup.ag" in url:
            return JUP_NONE if "inputMint=BRSmint" in url else JUP_OK
        raise AssertionError(url)

    def test_collect_statuses(self):
        data = rota.collect(CFG, fetch=self.fake_fetch, pause=0,
                            now=datetime(2026, 12, 4, 19, 0, tzinfo=timezone.utc))
        self.assertEqual(data["generated_at"], "2026-12-04T19:00:00+00:00")
        self.assertEqual(data["reference"]["rate"], 5.7037)
        by = {(q["kind"], q["from"], q["to"], q["size_brl"]): q for q in data["quotes"]}
        self.assertEqual(by[("sell", "BRLA", "USDC", 1000)]["status"], "no_route")
        self.assertEqual(by[("sell", "BRS", "USDC", 1000)]["status"], "no_route")
        self.assertEqual(by[("buy", "USDC", "BRS", 1000)]["status"], "ok")
        # Kyber fake returns 5824 BRZ for any input: huge gap on R$50k swap -> thin
        self.assertEqual(by[("swap", "BRZ", "BRLA", 50000)]["status"], "thin")
        self.assertEqual(data["coins"][0]["explorer"], "https://x/0xBRZ")

    def test_network_error_is_recorded_not_raised(self):
        def fetch(url, h=None):
            if "awesomeapi" in url:
                return AWESOME
            raise RuntimeError("boom")
        data = rota.collect(CFG, fetch=fetch, pause=0)
        self.assertTrue(all(q["status"] == "error" for q in data["quotes"]))


if __name__ == "__main__":
    unittest.main()
