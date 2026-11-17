# Keystone Infinity

Local recorder and Hydro Infinity visualizer for the HP running Omarchy, hostname keystone. It records your own Coinbase and Robinhood market actions. It does not place, cancel, or move orders.

Lanes:

- TIDE — Coinbase crypto
- DRIFT — Coinbase perpetual-style futures (BIP / ETP on Coinbase Derivatives)
- KEEL — Coinbase dated futures
- EDDY — Robinhood crypto
- RIPTIDE — Robinhood futures and perps
- WELL — Robinhood margin

Public prices are a tape so the fleet is not sitting still. They are not your fills. Fills land from a CSV, a Coinbase view-only CDP key, or a local Robinhood session.

## Install on Keystone

On the Omarchy box, as your user:

    git clone https://github.com/BrandimusPrime/keystone-infinity.git
    cd keystone-infinity
    ./install.sh

That installs a systemd user service, a desktop entry for the Omarchy launcher, and a `keystone-infinity` command in `~/.local/bin`. Open:

    http://127.0.0.1:4747

The page binds to localhost only. From another machine, use an SSH tunnel. Do not expose it on the LAN.

To keep the recorder up before you log into Hyprland:

    ./install.sh --linger

If python is missing:

    sudo pacman -S --needed python

## What to drop in

Inbox (created by the installer):

    ~/.local/share/keystone-infinity/var/inbox

Robinhood activity CSV columns it understands: Activity Date, Instrument, Description, Trans Code, Quantity, Price, Amount. ACH, GOLD, and dividends are ignored. Crypto, futures, perpetuals, and margin interest are recorded.

Coinbase history CSV: Timestamp, Transaction Type, Asset, Quantity Transacted, and the usual fee columns. Rewards are ignored. Put the product id (BTC-USD, BIP-20DEC30-CDE) in Notes when you have it.

You can also drag a CSV onto the ledger, or:

    keystone-infinity import ~/Downloads/activity.csv

## Coinbase account

Create a CDP API key with view permission only. Save the downloaded JSON as:

    ~/.config/keystone-infinity/cdp_api_key.json

chmod 600 that file. Then:

    keystone-infinity sync

The installer tries to put `coinbase-advanced-py` in a venv. If that fails, CSV import and the public tape still work. The sync reads fills and futures positions. It never calls an order method.

Coinbase International (INTX) list prices have been stale since the October 2026 derivatives cutover, and that host now redirects away. DRIFT uses the live Coinbase Derivatives contracts (BIP, ETP) instead, and flags INTX rows as stale rather than pretending they are a mark.

## Robinhood account

The supported path is the activity CSV. That is also the only path here for Robinhood futures — robin_stocks has no futures module.

Optional, unofficial, and easy for Robinhood to break:

    pip install robin_stocks
    keystone-infinity robinhood-login

The password is prompted and is not written into config. A session pickle lands in `~/.config/keystone-infinity/robinhood/` at mode 700. The service then reads crypto fills, crypto positions, and margin interest only. If Robinhood asks for a fresh login or blocks the unofficial client, use the CSV.

## Commands

    keystone-infinity serve
    keystone-infinity status
    keystone-infinity sync
    keystone-infinity import FILE.csv
    keystone-infinity robinhood-login

Uninstall leaves the ledger and config in place:

    ./uninstall.sh
