"""Free derivatives, on-chain, macro, and CoinGecko adapter tests."""

from __future__ import annotations

import httpx
import respx

from nexus.adapters.derivatives.binance_futures import BinanceFuturesClient
from nexus.adapters.macro.yahoo_finance import YahooFinanceClient
from nexus.adapters.market.coingecko import CoinGeckoClient
from nexus.adapters.onchain.blockchain_info import BlockchainInfoClient
from nexus.adapters.onchain.ethereum_rpc import EthereumRPCClient


@respx.mock
def test_binance_futures_metrics() -> None:
    base = "https://fapi.binance.com"
    respx.get(f"{base}/fapi/v1/premiumIndex").mock(
        return_value=httpx.Response(
            200,
            json={"symbol": "BTCUSDT", "markPrice": "60000", "lastFundingRate": "0.0001"},
        )
    )
    respx.get(f"{base}/fapi/v1/openInterest").mock(
        return_value=httpx.Response(200, json={"symbol": "BTCUSDT", "openInterest": "1000"})
    )
    respx.get(f"{base}/futures/data/globalLongShortAccountRatio").mock(
        return_value=httpx.Response(200, json=[{"longShortRatio": "2.0"}])
    )
    respx.get(f"{base}/futures/data/takerlongshortRatio").mock(
        return_value=httpx.Response(200, json=[{"buySellRatio": "1.2"}])
    )
    with BinanceFuturesClient(min_interval_seconds=0) as client:
        metrics = client.fetch_metrics("BTCUSDT")
    assert metrics is not None
    assert metrics["funding_rate"] == 0.0001
    assert metrics["long_short_ratio"] == 2.0
    assert metrics["taker_buy_sell_ratio"] == 1.2


@respx.mock
def test_blockchain_info_metrics() -> None:
    base = "https://api.blockchain.info/charts"
    for name in ("n-transactions", "mempool-size", "hash-rate", "estimated-transaction-volume-usd"):
        respx.get(f"{base}/{name}").mock(
            return_value=httpx.Response(200, json={"values": [{"x": 1, "y": 1000.0}]})
        )
    with BlockchainInfoClient() as client:
        rows = client.latest_metrics()
    assert len(rows) == 4
    assert all(row["asset"] == "BTC" for row in rows)
    assert rows[0]["provider"] == "blockchain.info"


@respx.mock
def test_ethereum_rpc_metrics() -> None:
    route = respx.post("https://ethereum-rpc.publicnode.com").mock(
        side_effect=[
            httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": "0x10"}),
            httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "result": {
                        "gasUsed": "0x5208",
                        "baseFeePerGas": "0x3b9aca00",
                        "transactions": ["0x1", "0x2"],
                    },
                },
            ),
        ]
    )
    with EthereumRPCClient() as client:
        rows = client.latest_metrics()
    assert len(rows) == 4
    assert rows[1]["value"] == 2.0
    assert route.call_count == 2


@respx.mock
def test_yahoo_macro_chart() -> None:
    respx.get("https://query1.finance.yahoo.com/v8/finance/chart/DX-Y.NYB").mock(
        return_value=httpx.Response(
            200,
            json={
                "chart": {
                    "result": [
                        {
                            "meta": {"regularMarketPrice": 100.0, "previousClose": 99.0},
                            "indicators": {"quote": [{"close": [98.0, 99.0, 100.0]}]},
                        }
                    ]
                }
            },
        )
    )
    with YahooFinanceClient() as client:
        result = client.latest("DX-Y.NYB")
    assert result is not None
    assert result[0] == 100.0
    assert result[1] > 0


@respx.mock
def test_coingecko_excludes_tokenized_stocks(tmp_path) -> None:
    respx.get("https://api.coingecko.com/api/v3/coins/list").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": "bitcoin", "symbol": "btc", "name": "Bitcoin"},
                {
                    "id": "nvidia-bstocks",
                    "symbol": "nvdab",
                    "name": "NVIDIA (bStocks Tokenized Stock)",
                },
            ],
        )
    )
    with CoinGeckoClient(cache_path=tmp_path / "coins.json") as client:
        symbols = client.coin_symbols()
    assert "btc" in symbols
    assert "nvdab" not in symbols
