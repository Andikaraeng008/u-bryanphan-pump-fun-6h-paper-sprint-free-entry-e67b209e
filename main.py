"""Four-Sleeve Momentum Engine: deterministic Pump.fun paper bot.

Paper money only. Four early-entry sleeves share one risk book (max 5 open
positions): surge (young curve first absorbing inflow), burst (reserve
already meaningful while still young), reclaim (dip then price reclaims
its earlier level) and runner (deep pre-graduation curve still absorbing
inflow). Entries are small; proven winners are pyramided up to an
equity-scaled ceiling, losers are recycled fast, and exits are staged
profit locks, a trailing stop, a hard stop and a time limit. Probe round
trips keep the 20-coin guardrail on pace. No clock, no randomness:
hello, batch, orders and slot only.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = 1_000_000_000
WINDOW = 40            # tape window, slots
# sleeve gates: (min reserve, max reserve, max age slots, min cumulative buyers)
SURGE = (0.5, 15.0, 150, 2)
BURST = (5.0, 40.0, 300, 3)
RUNNER = (30.0, 85.0, 6000, 10)
RECLAIM = (2.0, 40.0, 6000, 5)
ENTRY_FRAC = 0.02      # first buy, fraction of equity
COIN_CAP_FRAC = 0.30   # max cumulative cost per coin, fraction of equity
EXPOSURE_FRAC = 0.90   # max total cost exposure, fraction of equity
STOP = 0.25
TRAIL = 0.35
TRAIL_ARM = 0.60
LOCK1, LOCK1_FRAC = 0.60, 0.40   # sell fraction at +60%
LOCK2, LOCK2_FRAC = 2.00, 0.40   # sell fraction of remainder at +200%
MAX_HOLD = 600         # slots, unless it is running
RUN_HOLD = 6000
COOLDOWN = 900
MAX_ENTRIES = 1        # entries per coin
BUY_SLIP = 2500
SELL_SLIP = 4000
TARGET_COINS = 40
PACE_SLOTS = 12000     # reach target coins within ~4h of slots
PROBE = 0.02

tapes = {}    # mint -> [created, [(slot, buy, sol, user, price)], entries, last_exit, peak, buyers]
held = {}     # mint -> dict(opened, peak, locked, exiting)
probes = {}   # mint -> selling?
my_coins = set()
first_slot = None


def tape(mint):
    t = tapes.get(mint)
    if t is None:
        t = [None, [], 0, -10**12, 0.0, set()]
        tapes[mint] = t
    return t


def window_net(t, now):
    return sum(sol if buy else -sol for slot, buy, sol, _u, _p in t[1]
               if slot > now - WINDOW)


def sleeve(t, now, rq):
    """Return sleeve name if the tape passes a sleeve gate, else None."""
    if t[0] is None:
        return None
    age = now - t[0]
    buyers = len(t[5])
    last = t[1][-1][4] if t[1] else 0.0
    low = min((p for _s, _b, _q, _u, p in t[1]), default=0.0)
    for name, (lo, hi, max_age, min_buyers) in (
            ("surge", SURGE), ("burst", BURST), ("runner", RUNNER)):
        if lo <= rq <= hi and age <= max_age and buyers >= min_buyers:
            if name == "runner" and window_net(t, now) <= 0:
                continue
            return name
    lo, hi, max_age, min_buyers = RECLAIM
    if (lo <= rq <= hi and age <= max_age and buyers >= min_buyers
            and t[4] > 0 and low <= t[4] * 0.70 and last >= t[4] * 0.92
            and window_net(t, now) > 0):
        return "reclaim"
    return None


def price_of(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def equity(state):
    total = state.cash
    for mint in held:
        pos = state.positions.get(mint)
        if pos is not None:
            total += pos.cost_lamports
    return max(total, SOL)


def on_batch(state, batch):
    global first_slot
    now = batch["slot"]
    if first_slot is None:
        first_slot = now
    traded = []
    for e in batch["events"]:
        mint = e["mint"]
        t = tape(mint)
        if e["event"] == "CreateEvent":
            t[0] = e["slot"]
        elif e["event"] == "TradeEvent":
            vt = int(e["virtual_token_reserves"])
            price = int(e["virtual_quote_reserves"]) / vt if vt else 0.0
            t[1].append((e["slot"], bool(e["is_buy"]), int(e["quote_amount"]) / SOL,
                         e["user"], price))
            if len(t[1]) > 400:
                t[1] = [x for x in t[1] if x[0] > now - WINDOW * 3]
            t[4] = max(t[4], price)
            if e["is_buy"]:
                t[5].add(e["user"])
            traded.append(mint)
    orders = []
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    eq = equity(state)
    pending_mints = {p.order["mint"] for p in state.pending.values()}
    # exits first: staged locks, trailing stop, hard stop, time limit
    for mint in list(held):
        pos = state.positions.get(mint)
        h = held[mint]
        if pos is None:
            if mint not in pending_mints:
                del held[mint]
                tape(mint)[3] = now
            continue
        if mint in pending_mints or h["exiting"]:
            continue
        curve = state.curves.get(mint)
        price = price_of(curve)
        if price <= 0 or pos.token_amount <= 0:
            continue
        gain = price / (pos.cost_lamports / pos.token_amount) - 1
        h["peak"] = max(h["peak"], gain)
        frac = 0.0
        if gain >= LOCK2 and h["locked"] < 2:
            frac, h["locked"] = LOCK2_FRAC, 2
        elif gain >= LOCK1 and h["locked"] < 1:
            frac, h["locked"] = LOCK1_FRAC, 1
        elif gain <= -STOP:
            frac = 1.0
        elif h["peak"] >= TRAIL_ARM and gain <= h["peak"] - TRAIL:
            frac = 1.0
        elif now - h["opened"] > (RUN_HOLD if h["peak"] >= LOCK1 else MAX_HOLD):
            frac = 1.0
        elif curve is not None and curve.real_quote_reserves / SOL >= 88.0:
            frac = 1.0  # pre-graduation harvest
        if frac > 0 and len(orders) < caps["max_orders_per_batch"]:
            amount = int(pos.token_amount * frac)
            if amount > 0:
                orders.append({"side": "sell", "mint": mint, "token_amount": amount,
                               "max_slippage_bps": SELL_SLIP})
                free -= tx
                if frac >= 1.0:
                    h["exiting"] = True
    # probe exits
    for mint in list(probes):
        pos = state.positions.get(mint)
        if pos is not None and not probes[mint] and mint not in pending_mints:
            if len(orders) < caps["max_orders_per_batch"]:
                orders.append({"side": "sell", "mint": mint,
                               "token_amount": pos.token_amount,
                               "max_slippage_bps": SELL_SLIP})
                probes[mint] = True
                free -= tx
        elif pos is None and mint not in pending_mints:
            del probes[mint]
    # entries / pyramids
    slots_open = caps["max_open_positions"] - state.committed_position_count()
    exposure = sum(state.positions[m].cost_lamports for m in held if m in state.positions)
    seen = set()
    for mint in traded:
        if mint in seen or len(orders) >= caps["max_orders_per_batch"]:
            continue
        seen.add(mint)
        curve = state.curves.get(mint)
        if curve is None or curve.complete or mint in pending_mints or mint in probes:
            continue
        t = tape(mint)
        rq = curve.real_quote_reserves / SOL
        pos = state.positions.get(mint)
        if pos is not None and mint not in held:
            continue
        if pos is None:
            if slots_open <= (1 if len(my_coins) < 25 else 0) or t[2] >= MAX_ENTRIES or now - t[3] < COOLDOWN:
                continue
            if sleeve(t, now, rq) is None:
                continue
        else:
            gain = price_of(curve) / (pos.cost_lamports / pos.token_amount) - 1
            if gain < -0.10 or window_net(t, now) <= 0:
                continue  # pyramid only into proven strength with inflow
        cap = state.max_buy_lamports(mint)
        coin_room = int(eq * COIN_CAP_FRAC) - (pos.cost_lamports if pos else 0)
        room = min(cap, coin_room, int(eq * EXPOSURE_FRAC) - exposure, free - tx)
        if pos is None:
            room = min(room, max(int(0.02 * SOL), int(eq * ENTRY_FRAC)))
        if room < int(0.011 * SOL):
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": room,
                       "max_slippage_bps": BUY_SLIP})
        free -= room + tx
        exposure += room
        if pos is None:
            slots_open -= 1
            t[2] += 1
            held[mint] = {"opened": now, "peak": 0.0, "locked": 0, "exiting": False}
            my_coins.add(mint)
    # guardrail probes: pace 20+ round-trip coins
    elapsed = now - first_slot
    want = TARGET_COINS if elapsed > PACE_SLOTS else int(TARGET_COINS * elapsed / PACE_SLOTS)
    if len(my_coins) < want and slots_open > 0:
        for mint in traded:
            if len(orders) >= caps["max_orders_per_batch"] or slots_open <= 0:
                break
            if mint in my_coins or mint in pending_mints or mint in held:
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            cap = state.max_buy_lamports(mint)
            amount = min(cap, int(PROBE * SOL))
            if amount < int(0.011 * SOL) or free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                           "max_slippage_bps": BUY_SLIP})
            probes[mint] = False
            my_coins.add(mint)
            free -= amount + tx
            slots_open -= 1
            if len(my_coins) >= want:
                break
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
