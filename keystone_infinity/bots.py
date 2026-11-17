"""Hydro Infinity fleet. Each bot watches one lane. None of them trade."""

BOTS = (
    {
        "id": "tide",
        "callsign": "TIDE",
        "lane": "Coinbase crypto",
        "venue": "coinbase",
        "market": "crypto",
        "color": "#7ee7d8",
        "phase": 0.0,
    },
    {
        "id": "drift",
        "callsign": "DRIFT",
        "lane": "Coinbase perps",
        "venue": "coinbase",
        "market": "perp",
        "color": "#f0c27a",
        "phase": 1.047,
    },
    {
        "id": "keel",
        "callsign": "KEEL",
        "lane": "Coinbase futures",
        "venue": "coinbase",
        "market": "futures",
        "color": "#e7a07a",
        "phase": 2.094,
    },
    {
        "id": "eddy",
        "callsign": "EDDY",
        "lane": "Robinhood crypto",
        "venue": "robinhood",
        "market": "crypto",
        "color": "#8ec8ff",
        "phase": 3.142,
    },
    {
        "id": "riptide",
        "callsign": "RIPTIDE",
        "lane": "Robinhood futures",
        "venue": "robinhood",
        "market": "futures",
        "color": "#ff8d78",
        "phase": 4.189,
    },
    {
        "id": "well",
        "callsign": "WELL",
        "lane": "Robinhood margin",
        "venue": "robinhood",
        "market": "margin",
        "color": "#c6e59a",
        "phase": 5.236,
    },
)


def bot_for(venue: str, market: str) -> dict | None:
    venue = (venue or "").lower()
    market = (market or "").lower()
    if market == "perp" and venue == "robinhood":
        market = "futures"
    for bot in BOTS:
        if bot["venue"] == venue and bot["market"] == market:
            return bot
    return None
