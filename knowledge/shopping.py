"""Purchase policy for the Poké Mart — the "approved to buy" list with par levels
and badge-gated unlocks. Pure data + logic (no I/O), so it unit-tests without an
emulator. `compute_shopping_list` takes the current bag, badge count, and money and
returns what to restock, in priority order, capped by what you can afford.

The agent reads the bag/money from memory (memory_reader.read_bag/read_money) and
feeds them here; the deterministic `buy` skill (separate) executes the result.
"""
from dataclasses import dataclass

from knowledge.one_shot import GREAT_BALL, LEGEND_BALLS, LEGEND_BALLS_MIN, ULTRA_BALL, legend_ball_stock

# Item ids (pokefirered constants/items.h) and display names — only the consumables
# the agent restocks. Balls, healing, status, escape.
ITEM_NAMES: dict[int, str] = {
    1: "Master Ball", 2: "Ultra Ball", 3: "Great Ball", 4: "Poké Ball",
    13: "Potion", 22: "Super Potion", 21: "Hyper Potion", 20: "Max Potion",
    19: "Full Restore",
    14: "Antidote", 18: "Paralyze Heal", 17: "Awakening", 15: "Burn Heal",
    16: "Ice Heal", 23: "Full Heal", 24: "Revive",
    86: "Repel", 83: "Super Repel", 84: "Max Repel", 85: "Escape Rope",
    # Field/battle items the Bag driver (agent/skills/items.py) can use (not sold in every Mart).
    63: "HP Up", 64: "Protein", 65: "Iron", 66: "Carbos", 67: "Calcium", 68: "Rare Candy", 70: "Zinc",
    93: "Sun Stone", 94: "Moon Stone", 95: "Fire Stone", 96: "Thunder Stone", 97: "Water Stone", 98: "Leaf Stone",
    73: "Guard Spec.", 74: "Dire Hit", 75: "X Attack", 76: "X Defend", 77: "X Speed", 78: "X Accuracy", 79: "X Special",
    25: "Max Revive", 26: "Fresh Water", 27: "Soda Pop", 28: "Lemonade", 34: "Ether", 35: "Max Ether",
    36: "Elixir", 37: "Max Elixir", 182: "Exp. Share",
}

# Mart buy prices (¥), from pokefirered src/data/items.json.
ITEM_PRICES: dict[int, str] = {
    2: 1200, 3: 600, 4: 200,
    13: 300, 22: 700, 21: 1200,
    14: 100, 18: 200, 17: 250, 15: 250, 16: 250, 23: 600, 24: 1500,
    86: 350, 83: 500, 84: 700, 85: 550,
}


@dataclass(frozen=True)
class BuyRule:
    """Keep `par` of `item_id` in the bag, but only while your badge count is in
    [min_badges, max_badges). max_badges lets a better item SUPERSEDE a worse one
    (e.g. stop buying Potions once Super Potions unlock)."""
    item_id: int
    par: int
    min_badges: int = 0
    max_badges: int = 99


# Ordered by PRIORITY (most important first) — when money is tight, earlier rules
# are funded first. Badge windows implement the "upgrade as you progress" idea:
#   Balls: Poké → Great(≥3) → Ultra(≥5)
#   Heals: Potion → Super Potion(≥3, after Surge) → Hyper Potion(≥5)
#   Status: individual cheap cures early → Full Heal(≥4) supersedes them
BUY_POLICY: list[BuyRule] = [
    # Catching stock — always keep balls on hand.
    BuyRule(4,  10, min_badges=0, max_badges=3),   # Poké Ball
    BuyRule(3,  10, min_badges=3, max_badges=5),   # Great Ball
    BuyRule(2,  20, min_badges=5),                  # Ultra Ball
    # Main healing — par grows as fights get harder.
    BuyRule(13, 6,  min_badges=0, max_badges=3),   # Potion
    BuyRule(22, 8,  min_badges=3, max_badges=5),   # Super Potion
    BuyRule(21, 8,  min_badges=5),                  # Hyper Potion
    # Status: cheap single-status cures early; Full Heal covers everything later.
    BuyRule(23, 5,  min_badges=4),                  # Full Heal
    BuyRule(14, 2,  min_badges=0, max_badges=4),   # Antidote
    BuyRule(18, 2,  min_badges=0, max_badges=4),   # Paralyze Heal
    BuyRule(17, 2,  min_badges=0, max_badges=4),   # Awakening
    BuyRule(15, 1,  min_badges=0, max_badges=4),   # Burn Heal
    BuyRule(16, 1,  min_badges=0, max_badges=4),   # Ice Heal
    # Revival — worth carrying a couple once fights can spike-KO.
    BuyRule(24, 2,  min_badges=4),                  # Revive
]


def compute_shopping_list(bag: dict[int, int], badges: int, money: int,
                          reserve: int = 0, legends: bool = False) -> dict:
    """Given the current bag ({item_id: qty}), badge count, and money, return the
    restock plan. Buys up to each active rule's par, in priority order, spending no
    more than (money - reserve). Returns:
      {"lines": [{item_id, name, qty, unit_price, subtotal}, ...],
       "total": <¥>, "affordable": bool}
    An empty `lines` means nothing to buy (already stocked, or can't afford any)."""
    budget = max(0, money - reserve)
    lines = []
    total = 0
    fully_affordable = True
    # From LATE_BADGES the heals and Revives come before the balls (compute_stock_plan's rule): the League sells none inside it.
    rules = sorted(BUY_POLICY, key=lambda r: r.item_id in BALL_TIERS) if badges >= LATE_BADGES else BUY_POLICY
    for rule in rules:
        if not (rule.min_badges <= badges < rule.max_badges):
            continue
        price = ITEM_PRICES.get(rule.item_id)
        if not price:
            continue
        par = rule.par
        if legends and rule.item_id == ULTRA_BALL and badges >= LATE_BADGES:        # a legendary is still uncaught
            par = max(par, LEGEND_BALLS)
        need = par - bag.get(rule.item_id, 0)
        if need <= 0:
            continue
        affordable_qty = min(need, (budget - total) // price)
        if affordable_qty < need:
            fully_affordable = False
        if affordable_qty <= 0:
            continue
        subtotal = affordable_qty * price
        total += subtotal
        lines.append({
            "item_id": rule.item_id,
            "name": ITEM_NAMES.get(rule.item_id, f"item#{rule.item_id}"),
            "qty": affordable_qty,
            "unit_price": price,
            "subtotal": subtotal,
        })
    return {"lines": lines, "total": total, "affordable": fully_affordable}


def shopping_summary(bag: dict[int, int], badges: int, money: int, legends: bool = False) -> str:
    """One-line human/agent-readable restock recommendation, or '' if nothing to buy."""
    plan = compute_shopping_list(bag, badges, money, legends=legends)
    if not plan["lines"]:
        return ""
    parts = [f"{ln['qty']}× {ln['name']} (¥{ln['subtotal']})" for ln in plan["lines"]]
    return f"Restock (¥{plan['total']} of ¥{money}): " + ", ".join(parts)


# ── buying a SPECIFIC item (shop(item=…)): which clerk sells it, where to stand ─────────────────────────────────────
# Things a clerk sells that the story also hands out for free (the model should not pay for what it can earn).
FREE_SOURCES: dict[int, str] = {
    316: "TM28 Dig is also a free reward in Cerulean City: beat the Rocket Grunt at the robbed house (he drops it)",
}


def item_label(item_id: int) -> str:
    """'TM28 Dig' for a TM/HM, else the shop's display name ('Super Repel'), else the game's own ('PP Up')."""
    from knowledge.shop_stock import ITEM_LABELS
    from knowledge.tmhm import TMHM
    if item_id in TMHM:
        label, move, _ = TMHM[item_id]
        return f"{label} {move}"
    if name := ITEM_LABELS.get(item_id) or ITEM_NAMES.get(item_id):
        return name
    from knowledge.item_names_data import GAME_ITEM_NAMES                   # PP Up, Leftovers …: things no clerk sells
    from knowledge.selling import TREASURE                                  # Nugget, Pearl …: only ever sold
    return TREASURE[item_id][0] if item_id in TREASURE else GAME_ITEM_NAMES.get(item_id, f"item #{item_id}")


def resolve_item(text: str) -> tuple[int | None, list[str]]:
    """(item id, []) for a name some clerk sells — 'TM28', 'Dig', 'super repel', 'protein' — else (None, close names)."""
    from knowledge.shop_stock import SHOPS
    from knowledge.tmhm import resolve_tmhm
    sold = {i for s in SHOPS for i in s[4]}
    key = str(text or "").strip().lower().replace("é", "e")
    tm = resolve_tmhm(key)
    if tm in sold:
        return tm, []

    def plain(name: str) -> str:
        return "".join(c for c in name.lower().replace("é", "e") if c.isalnum())
    key = plain(key)
    # The clerk's sign says "Thunderstone" / "Parlyz Heal"; the rest of the agent says "Thunder Stone" / "Paralyze Heal": both mean the same item.
    names = {i: {plain(item_label(i)), plain(ITEM_NAMES.get(i, item_label(i)))} for i in sold}
    exact = [i for i, n in names.items() if key in n]
    partial = exact or [i for i, n in names.items() if key and any(key in one for one in n)]
    if len(partial) == 1:
        return partial[0], []
    return None, sorted(item_label(i) for i in (partial or [])[:6])


def shops_selling(item_id: int) -> list[tuple]:
    """[(map_bank, map_id, clerk_x, clerk_y)] for every clerk that sells `item_id`."""
    from knowledge.shop_stock import SHOPS
    return [(b, m, x, y) for b, m, x, y, items in SHOPS if item_id in items]


def approach_options(clerk: tuple, passable, reachable=None) -> list[tuple]:
    """[((x, y), facing)] — where the customer can stand to talk to `clerk`. A clerk sits behind a counter: the tile beside them is
    often counter or enclosure, so the answer is either that adjacent floor tile or, when it is not floor, the tile BEYOND it
    (talking across the counter works). `passable(x, y)` = floor; `reachable(x, y)` (default: any floor) = the player can get there,
    which rules out the clerk's own side of the counter."""
    reachable = reachable or passable
    cx, cy = clerk
    out = []
    for dx, dy, face in ((0, 1, "Up"), (1, 0, "Left"), (-1, 0, "Right"), (0, -1, "Down")):
        near, far = (cx + dx, cy + dy), (cx + 2 * dx, cy + 2 * dy)
        if reachable(*near):
            out.append((near, face))
        elif not passable(*near) and reachable(*far):
            out.append((far, face))
    return out


# ── the best of what THIS mart sells, and stocking up with spare money ──────────────────────────────────────────────
# BUY_POLICY above picks tiers by badge count, which is a guess about the mart: a Mart that sells Ultra Balls at 3 badges still got Great Balls, and a rich
# player (¥26,000, 17 balls, 1 Potion — a watched run) carried the same par of 10 as a broke one. This plan reads what the open buy menu actually lists.
BALL_TIERS = (2, 3, 4)               # Ultra, Great, Poké — best first
LEGEND_SHARE = 0.6                   # the most of the money Ultra Balls may take while a legendary is uncaught
# Where Ultra Balls are sold they are the ball to carry. (par, share of the money) from ULTRA_BADGES badges; from LATE_BADGES the League's Revives and heals come first, until it is beaten.
# Without these the late ball share (0.1) needed about ¥60,000 before best_tier picked Ultras over Great Balls.
ULTRA_BADGES, ULTRA_PICK_UNITS = 5, 5
ULTRA_PLAN = {"mid": (25, 0.45), "league": (20, 0.2), "champion": (50, 0.45)}
CHAMPION_BALL_STOCK_SHARE = 0.3      # once the League is beaten the spare money may go on balls again
MAX_REPEL, REPEL_PAR, REPEL_SHARE = 84, 10, 0.35      # Max Repels come last, from at most this share of what everything else left over
HEAL_TIERS = (19, 20, 21, 22, 13)    # Full Restore, Max Potion, Hyper, Super, Potion
FULL_HEAL, REVIVE = 23, 24
SUPER_POTION = 22
CURES = (14, 18, 17, 15, 16)         # Antidote, Paralyze Heal, Awakening, Burn Heal, Ice Heal
# par (what it keeps in the bag) and stock-up par (what it keeps when there is spare money), by item: the dearer the item, the fewer
BASE_PAR = {2: 10, 3: 10, 4: 10, 19: 3, 20: 4, 21: 6, 22: 8, 13: 8, 23: 5, 24: 2, 14: 2, 18: 2, 17: 2, 15: 1, 16: 1}
# STOCK_PAR / LATE_STOCK_PAR are the most the stock-up pass will ever hold of an item (a sanity ceiling — a bag slot holds 99 — not a target): HOW MUCH it buys is the share of the
# spare money its family gets (STOCK_SHARE), so a rich player carries proportionally more of everything and a poor one proportionally less.
STOCK_PAR = {2: 30, 3: 30, 4: 30, 19: 10, 20: 15, 21: 40, 22: 30, 13: 30, 23: 15, 24: 15}
# the most of the budget each family may take in the base pass, so a ball tier cannot eat the potion money
FAMILY_SHARE = {"ball": 0.4, "heal": 0.5, "full_heal": 0.25, "revive": 0.25, "cure": 0.1}
LATE_BADGES = 7                      # the Elite Four is next: it wants ~12 strong heals (knowledge.beat_readiness) and no mart sells them past the Plateau, so stock deeper
# Revives and Hyper Potions are what the League runs on: a Revive (¥1500) brings a whole Pokémon back for the rest of the fight, a Hyper Potion (¥1200) heals 200 HP — twice the HP per yen of a Max
# Potion (¥2500) and 2.5× a Full Restore (¥3000). A watched League run (27 losses) bought Max Potions and Full Restores at the Plateau's clerk, which sells no Hyper Potion, and Revives last.
LATE_PAR = {19: 1, 20: 3, 21: 12, 24: 5, 23: 3}    # base par from LATE_BADGES badges (STOCK_PAR is raised to match when money allows); Full Restore / Max Potion only matter where no Hyper Potion is sold
LATE_STOCK_PAR = {19: 10, 20: 15, 21: 40, 22: 8, 24: 20, 23: 12}      # 22: Super Potions are a stopgap (LATE_NO_HYPER_TIERS), never stocked deep
LATE_HEAL_TIERS = (21, 22, 13)        # Hyper Potion heals 200 for ¥1200: a full heal for a L50-60 team, 2× the HP per yen of a Max Potion (¥2500) — so it wins whenever the mart sells it
LATE_NO_HYPER_TIERS = (20, 19, 22)    # a mart with no Hyper Potion: Max Potion (¥2500) before Full Restore (¥3000 for the same HP; Full Heals cure status for ¥600), else Super Potion
#                                       (most town marts have nothing better: without it shop() bought nothing at Vermilion while telling the model it would buy what the clerk sells)
LEAGUE_BALL_FLOOR = 5                # balls bought after the League's base par of heals and before the extra stock
LATE_SHARE = {"ball": 0.1, "heal": 0.5, "revive": 0.45}   # the League is next: Balls matter less than the Revives and heals no mart will sell inside it
HYPER, HYPER_DETOUR_YEN = 21, 2400   # two Hyper Potions (one Max Potion is ¥2,500 at the Plateau's clerk): the money from which shop() goes to a mart that sells them instead of buying Max Potions at one that does not
UPGRADE_HALF_PARS = 0.5              # a better tier is chosen once its budget covers this share of its par
STOCK_UP_FLOOR = 1500                # spare yen (after the base par) before it stocks up beyond par
STOCK_UP_SHARE = 0.85                # …and it spends this share of the spare yen on the extra stock (a watched run entered the Elite Four with ¥7,400 of ¥12,500 unspent)
# How the stock-up money is split between the families that are on the list (renormalised over the ones present; what a family cannot spend — its ceiling is reached, its item is not sold — rolls
# over to the others, heals first). The League's version leans on Revives and Hyper Potions, the things no mart sells inside it.
STOCK_SHARE = {"ball": 0.25, "heal": 0.45, "revive": 0.12, "full_heal": 0.12, "cure": 0.06}
LATE_STOCK_SHARE = {"heal": 0.5, "revive": 0.3, "full_heal": 0.15}       # no balls until the League is beaten (CHAMPION_BALL_STOCK_SHARE after)


def hyper_marts() -> list[tuple[int, int]]:
    """The Kanto marts that sell Hyper Potions, Saffron's first (the most central, and a Fly town): Saffron and Cinnabar. (The Sevii marts need a ferry ticket.)"""
    from knowledge.shop_stock import SHOPS
    return sorted(((b, m) for b, m, _x, _y, items in SHOPS if HYPER in items and b <= 14 and b != 2), key=lambda bm: bm != (14, 5))      # bank 2 is the Sevii Trainer Tower


def ultra_marts() -> list[tuple[int, int]]:
    """The Kanto marts that sell Ultra Balls, Cinnabar's first (it sells Hyper Potions too), then Fuchsia's."""
    from knowledge.shop_stock import SHOPS
    found = {(b, m) for b, m, _x, _y, items in SHOPS if ULTRA_BALL in items and b <= 14 and b not in (2, 13)}
    return sorted(found, key=lambda bm: (bm != (12, 7), bm != (11, 1), bm))


def wants_ball_mart(badges: int, money: int, bag: dict[int, int], here) -> bool:
    """With a legendary uncaught: is it worth a trip for Ultra Balls (short of them, the money for ten, not already where they are sold)?"""
    from knowledge.shop_stock import SHOPS
    at_one = any((b, m) == tuple(here[:2]) and ULTRA_BALL in items for b, m, _x, _y, items in SHOPS)
    return badges >= LATE_BADGES and money >= 10 * ITEM_PRICES[ULTRA_BALL] and legend_ball_stock(bag) < LEGEND_BALLS_MIN and not at_one


def shop_destination_note(badges: int, money: int) -> str:
    """Where shop() will go and why, for the model's hints ('' before the late game, when it is simply the nearest mart). The model otherwise picks a mart itself — Celadon's Dept. Store one run, Saffron's
    the next — and Hyper Potions are only at Saffron / Cinnabar. Two cases, one rule: from LATE_BADGES badges shop() goes to Saffron with HYPER_DETOUR_YEN, else it buys at the nearest mart."""
    if badges < LATE_BADGES:
        return ""
    if money >= HYPER_DETOUR_YEN:
        return " — shop() itself goes to a Poké Mart with Hyper Potions (Cinnabar's when you can fly there, else Saffron's) (¥1,200 each; don't fly to a mart yourself)"
    return (f" — shop() buys at the nearest mart; Hyper Potions (Saffron / Cinnabar only) need ¥{HYPER_DETOUR_YEN:,} first and you have ¥{money:,}"
            " — until then it is what the nearest clerk sells")


def wants_hyper_mart(badges: int, money: int, here) -> bool:
    """Is it worth a trip to a mart that sells Hyper Potions before the Elite Four? From LATE_BADGES badges, with the money for a few of them, unless this IS such a mart."""
    from knowledge.shop_stock import SHOPS
    at_one = any((b, m) == tuple(here[:2]) and HYPER in items for b, m, _x, _y, items in SHOPS)          # a Sevii clerk selling them counts: buy there
    return badges >= LATE_BADGES and money >= HYPER_DETOUR_YEN and not at_one


def best_tier(tiers, sold, money: int, par=None, max_units: int = 99) -> int | None:
    """The best item of `tiers` (best first) that the mart sells and that `money` covers UPGRADE_HALF_PARS of its par of; else the cheapest tier it sells."""
    from knowledge.shop_stock import PRICES
    offered = [t for t in tiers if t in sold and PRICES.get(t)]
    for t in offered:
        if money >= PRICES[t] * max(1, min(max_units, int((par or BASE_PAR)[t] * UPGRADE_HALF_PARS))):
            return t
    return offered[-1] if offered else None


# The travel kit: Escape Ropes (out of any cave in one step) and Repels, bought BEFORE balls and potions once there is money for both. They came last or not at all: ropes were on no list and the
# only Repel bought was Max, from whatever 85% of the spare money had left — so a run walked out of Victory Road on foot, through every encounter.
ESCAPE_ROPE = 85
REPEL_GRADES = (MAX_REPEL, 83, 86)     # Max, Super, Repel — the best the mart sells
KIT_BADGES, KIT_FLOOR = 3, 3000        # from 3 badges, and only with this much to spend
KIT_SHARE = 0.25                       # the most of the budget the kit may take
LEAGUE_ROPES, LEAGUE_REPELS = 1, 1     # before the League is beaten a smaller kit, after its Revives: neither is any use inside it
ROPE_PAR, KIT_REPELS = 2, 4


def kit_short(bag: dict[int, int], badges: int, money: int, ropes: bool = True) -> bool:
    """Is the travel kit short of its par, with the money to fill it? (shop() then has something to buy even when balls and potions are stocked.)"""
    if badges < KIT_BADGES or money < KIT_FLOOR:
        return False
    return (ropes and bag.get(ESCAPE_ROPE, 0) < ROPE_PAR) or sum(bag.get(i, 0) for i in REPEL_GRADES) < KIT_REPELS


def compute_stock_plan(bag: dict[int, int], badges: int, money: int, sold, reserve: int = 0, legends: bool = False, champion: bool = False, ropes: bool = True) -> dict:
    """What to buy at a mart whose buy menu lists `sold` (item ids): the best ball and healing tier it has that the money supports, up to par (priority order, each
    family within its share of the money), then — with spare yen beyond that — extra stock (more balls and potions, Revives, Full Heals). Returns the shape of
    compute_shopping_list plus "missing": better items a different mart sells, as names."""
    from knowledge.shop_stock import PRICES, SHOPS
    sold = set(sold)
    budget = max(0, money - reserve)
    late = badges >= LATE_BADGES
    league = late and not champion            # the Elite Four is still ahead: what it cannot be restocked with is bought first, balls from what is left
    par = {**BASE_PAR, **(LATE_PAR if late else {})}
    stock_par = {**STOCK_PAR, **(LATE_STOCK_PAR if late else {})}
    share = {**FAMILY_SHARE, **(LATE_SHARE if late else {})}
    heal_tiers = (LATE_HEAL_TIERS if HYPER in sold else LATE_NO_HYPER_TIERS) if late else HEAL_TIERS
    ball = best_tier(BALL_TIERS, sold, budget * share["ball"])
    hunting = legends and late and ULTRA_BALL in sold and bag.get(ULTRA_BALL, 0) < LEGEND_BALLS
    if hunting:                                             # a legendary is still uncaught: Ultra Balls, and enough of them
        ball = ULTRA_BALL
        par[ULTRA_BALL] = LEGEND_BALLS
        stock_par[ULTRA_BALL] = max(stock_par.get(ULTRA_BALL, 0), LEGEND_BALLS)
        share["ball"] = LEGEND_SHARE
    elif badges >= ULTRA_BADGES and ULTRA_BALL in sold:
        u_par, u_share = ULTRA_PLAN["champion" if champion else "league" if late else "mid"]
        if ball == ULTRA_BALL or budget >= PRICES[ULTRA_BALL] * ULTRA_PICK_UNITS / u_share:
            ball = ULTRA_BALL
            par[ULTRA_BALL] = u_par
            stock_par[ULTRA_BALL] = max(stock_par[ULTRA_BALL], u_par)
            share["ball"] = u_share
    heal = best_tier(heal_tiers, sold, budget * share["heal"], par, max_units=3 if late else 99)
    if late and heal == SUPER_POTION and not {REVIVE, FULL_HEAL} & sold:        # nothing else here competes for the potion money
        share["heal"] = 1.0
    wants: list[tuple[int, str]] = []                       # (item id, family) in priority order
    if ball:
        wants.append((ball, "ball"))
    if heal:
        wants.append((heal, "heal"))
    if late and REVIVE in sold:
        wants.insert(1 if ball else 0, (REVIVE, "revive"))      # before the heals: the League's Revives cannot be bought inside it
    if badges >= 4 and FULL_HEAL in sold:
        wants.append((FULL_HEAL, "full_heal"))
    elif badges < 4:
        wants += [(c, "cure") for c in CURES if c in sold]
    if badges >= 4 and not late and REVIVE in sold:
        wants.append((REVIVE, "revive"))
    if league:
        wants.sort(key=lambda w: w[1] == "ball")
    spent = 0
    got: dict[int, int] = {}                                 # item id -> quantity planned (the base pass and the stock-up pass add to one line)

    def stock_of(item_id: int) -> float:
        """What the bag already holds toward this item's par: itself, better tiers in full, cheaper tiers at half (17 Poké Balls make a Great Ball par half met)."""
        have = bag.get(item_id, 0) + got.get(item_id, 0)
        for tiers in (BALL_TIERS, HEAL_TIERS):
            if item_id in tiers:
                i = tiers.index(item_id)
                cheaper = sum(bag.get(t, 0) for t in tiers[i + 1:]) // 2
                if hunting and tiers is BALL_TIERS:
                    cheaper = bag.get(GREAT_BALL, 0) // 2        # Poké Balls are no stock against a legendary
                if late and tiers is HEAL_TIERS:
                    cheaper = 0                                  # a Potion / Super Potion does not heal a L50+ team: it is no stock toward the Hyper Potions the Elite Four needs
                have += sum(bag.get(t, 0) for t in tiers[:i]) + cheaper
        return have

    def buy(item_id: int, upto: int, cap: int) -> None:
        nonlocal spent
        price = PRICES.get(item_id)
        room = min(max(cap, spent + (price or 0) if not got.get(item_id) else cap), budget) - spent        # a family always gets at least one unit when the money covers it
        qty = int(min(upto - stock_of(item_id), room // price)) if price else 0
        if qty > 0:
            got[item_id] = got.get(item_id, 0) + qty
            spent += qty * price

    kit_cost = 0

    def buy_kit() -> None:
        nonlocal budget, kit_cost                                      # taken OUT of the budget, so every family's share shrinks alike (not only the last one's)
        if badges < KIT_BADGES or budget < KIT_FLOOR:
            return
        room = min(int(budget * KIT_SHARE), budget - spent)
        rope_need = max(0, (LEAGUE_ROPES if league else ROPE_PAR) - bag.get(ESCAPE_ROPE, 0)) if ropes else 0   # `ropes` False: a party member knows Dig, which does the same for free
        repel_need = max(0, (LEAGUE_REPELS if league else KIT_REPELS) - sum(bag.get(i, 0) for i in REPEL_GRADES))
        repel = next((i for i in REPEL_GRADES if i in sold and (i != MAX_REPEL or badges >= ULTRA_BADGES)), None)
        for item_id, need in ((ESCAPE_ROPE if ESCAPE_ROPE in sold else None, rope_need), (repel, repel_need)):
            if item_id is None:
                continue
            qty = max(0, min(need, room // PRICES[item_id]))
            if qty > 0:
                got[item_id] = got.get(item_id, 0) + qty
                room -= qty * PRICES[item_id]
                budget -= qty * PRICES[item_id]
                kit_cost += qty * PRICES[item_id]

    if not league:
        buy_kit()

    base_spent: dict[str, int] = {}

    def base_pass(item_id: int, fam: str) -> None:
        before = spent
        buy(item_id, par[item_id], spent + max(0, int(budget * share[fam]) - base_spent.get(fam, 0)))
        base_spent[fam] = base_spent.get(fam, 0) + spent - before

    if league and not any(f == "revive" for _i, f in wants):
        buy_kit()
    for item_id, fam in wants:
        if not (league and fam == "ball"):
            base_pass(item_id, fam)
            if league and fam == "revive":                   # the Revives first; then the small kit, which the heals can spare better than a Revive
                buy_kit()
    keeps_for_heals = late and not any(f in ("heal", "revive", "full_heal") for _i, f in wants)       # a late mart with nothing that heals: balls are not what the money is for
    if league and ball and not keeps_for_heals:              # the League's par is in: a handful of balls for what turns up on the way, before any extra stock
        before = spent
        buy(ball, LEAGUE_BALL_FLOOR, budget)
        base_spent["ball"] = spent - before
    spare = budget - spent
    if spare >= STOCK_UP_FLOOR and not keeps_for_heals:
        pool = int(spare * STOCK_UP_SHARE)
        weights = LATE_STOCK_SHARE if late else STOCK_SHARE
        if champion:
            weights = {**weights, "ball": CHAMPION_BALL_STOCK_SHARE}
        fams = [(i, f) for i, f in wants if i in stock_par and f in weights]
        total_w = sum(weights[f] for _i, f in fams) or 1.0

        def stock_up(item_id: int, allowance: int) -> int:
            """Buy up to `allowance` yen of `item_id` (to its ceiling); the yen used."""
            nonlocal spent
            price = PRICES.get(item_id)
            qty = int(min(stock_par[item_id] - stock_of(item_id), allowance // price)) if price else 0
            if qty <= 0:
                return 0
            got[item_id] = got.get(item_id, 0) + qty
            spent += qty * price
            return qty * price

        left = pool
        for item_id, fam in fams:                            # each family's share of the pool …
            left -= stock_up(item_id, int(pool * weights[fam] / total_w))
        for item_id, _fam in sorted(fams, key=lambda w: w[1] != "heal"):      # … then whatever it could not use goes on, heals first
            if left > 0:
                left -= stock_up(item_id, left)
    if league and ball:                                      # the rest of the balls come from what the extra heals and Revives did not take
        base_pass(ball, "ball")
    if badges >= ULTRA_BADGES and MAX_REPEL in sold:
        price = PRICES[MAX_REPEL]
        qty = int(min(REPEL_PAR - bag.get(MAX_REPEL, 0) - got.get(MAX_REPEL, 0), (budget - spent) * REPEL_SHARE // price))
        if qty > 0:
            got[MAX_REPEL] = got.get(MAX_REPEL, 0) + qty
            spent += qty * price
    lines = [{"item_id": i, "name": ITEM_NAMES.get(i, item_label(i)), "qty": q, "unit_price": PRICES[i], "subtotal": q * PRICES[i]} for i, q in got.items()]
    others = {i for _b, _m, _x, _y, items in SHOPS for i in items}
    missing_hyper = ["Hyper Potion"] if late and HYPER not in sold and budget >= HYPER_DETOUR_YEN else []
    missing = missing_hyper + [ITEM_NAMES[t] for t in (next((t for t in BALL_TIERS if t in others and t not in sold), None), next((t for t in HEAL_TIERS if t in others and t not in sold), None)) if t
               and PRICES.get(t) and budget >= PRICES[t] * 4 and t not in (ball, heal)
               and ((t in BALL_TIERS and ball is not None and BALL_TIERS.index(t) < BALL_TIERS.index(ball)) or (t in HEAL_TIERS and heal is not None and HEAL_TIERS.index(t) < HEAL_TIERS.index(heal)))]
    return {"lines": lines, "total": spent + kit_cost, "affordable": True, "missing": missing}


# ── evolution stones ──────────────────────────────────────────────────────────────────────────────────────────────────
# Stones the Celadon Dept. Store (4F) sells, and the party members they evolve. Eevee is left out (three outcomes: the model should choose) and so are the Moon / Sun
# stones (not sold anywhere in Kanto).
SOLD_STONES = (95, 96, 97, 98)


def stone_wants(party, bag: dict[int, int], money: int, reserve: int = 0) -> list[tuple[int, str, str]]:
    """[(stone id, party member, what it becomes)] for the stones worth buying now: a party member evolves with a stone the Dept. Store sells, none is in the bag, and
    the money covers it. One entry per stone."""
    from game.constants import SPECIES_NAMES
    from knowledge.evolutions import EVO_BY_ITEM
    from knowledge.shop_stock import PRICES
    out, seen = [], set()
    for mon in party:
        for stone in SOLD_STONES:
            target = EVO_BY_ITEM.get((mon.species_id, stone))
            if target and mon.species_id != 133 and stone not in seen and not bag.get(stone) and money - reserve >= PRICES.get(stone, 10 ** 9):
                seen.add(stone)
                out.append((stone, getattr(mon, "nickname", "") or mon.species_name, SPECIES_NAMES.get(target, "?").title()))
    return out
