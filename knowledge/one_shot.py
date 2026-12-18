"""One-shot encounters (pure; no I/O): the Snorlaxes, the three legendary birds and Mewtwo appear ONCE — knock one out (or let it flee) and it is gone for good.

A normal wild fight is won by attacking; these must be CAUGHT, so the protocol is: save the game state when the battle starts, weaken it WITHOUT fainting (False Swipe, or the lowest-power
damaging move, stopping while the bar is still above red), put it to sleep or paralyse it (the best catch bonuses), throw an Ultra Ball (or the Master Ball for a legend — it never
fails), and reload the saved state when it faints or flees, then try again more gently. `protocol` turns the live numbers into that advice; the observation shows it for these species."""
SNORLAX, ARTICUNO, ZAPDOS, MOLTRES, MEWTWO = 143, 144, 145, 146, 150
ONE_SHOT = {SNORLAX: "Snorlax", ARTICUNO: "Articuno", ZAPDOS: "Zapdos", MOLTRES: "Moltres", MEWTWO: "Mewtwo"}
LEGENDS = frozenset({ARTICUNO, ZAPDOS, MOLTRES, MEWTWO})
ROAMERS = {243: "Raikou", 244: "Entei", 245: "Suicune"}   # the beast that roams Kanto after the Network Machine (which one depends on the starter)
BALL_NAMES = {1: "Master Ball", 2: "Ultra Ball", 3: "Great Ball", 4: "Poké Ball", 6: "Net Ball", 7: "Dive Ball", 8: "Nest Ball",
              9: "Repeat Ball", 10: "Timer Ball", 11: "Luxury Ball", 12: "Premier Ball"}
SAVE_SLOT = 9

# Balls for a legendary: a catch rate of 3 means an Ultra Ball lands about 2 times in 100 on a weakened, awake bird and about 4 in 100 on a sleeping one
# (knowledge.catch_calc). A watched run met Zapdos with a handful, and another threw 11 at Articuno and fled when they ran out.
BIRDS_AND_MEWTWO = (144, 145, 146, 150)
LEGEND_BALLS = 40           # Ultra Balls to carry while one of them is still uncaught
LEGEND_BALLS_MIN = 30       # quest('zapdos') & co. REFUSE below this (a Master Ball is the other way in): ~30 asleep throws catch one about 70 times in 100
ULTRA_BALL, GREAT_BALL, MASTER_BALL = 2, 3, 1
ULTRA_PRICE = 1200
FLAG_MASTER_BALL_FROM_SILPH = 0x250

# The retry protocol. SAVE_SLOT (9) is the battle-start state, saved on the first look at the foe; DOORSTEP_SLOT is saved when the quest walks up to the legend, before the first A. Both
# hold the bag, so a reload also puts the balls back. The game's RNG advances every frame (Random() in the VBlank), so the same inputs from a state give the same result: every
# reload waits a different number of frames first.
DOORSTEP_SLOT = 8
MAX_LEGEND_TRIES = 5


def reroll_frames(attempt: int) -> int:
    """How many idle frames to burn after reload number `attempt` (1, 2, …) so the catch rolls come out differently: a different count every time, never the same as the one before."""
    return 61 + 47 * attempt + (attempt * attempt * 13) % 41


def earn_line(has_seeker: bool) -> str:
    """Where yen come from when the balls cost more than the party holds."""
    return ("Trainers pay: " + ("quest('rematch') (VS Seeker) re-fights the ones you have beaten, " if has_seeker else "")
            + "quest('sweep <area>') fights every unbeaten trainer in an area (quest('todo') lists them). "
            "Treasure sells at any Mart (Nuggets ¥5,000, Star Pieces ¥4,900, Big Pearls ¥3,750).")


def stock_up_first(name: str, bag: dict[int, int], money: int, sellable: int = 0, silph_done: bool = True, has_seeker: bool = False) -> str:
    """'' when the quest for a legendary may go ahead (a Master Ball, or at least LEGEND_BALLS_MIN Ultra Balls' worth), else what to do first. It is a wall: a run that
    went in with 11 balls lost Articuno. `sellable` = what the Mart would pay for the treasure in the bag; `silph_done` = the Silph Co. Master Ball has been had."""
    stock = legend_ball_stock(bag)
    short = LEGEND_BALLS_MIN - stock
    if short <= 0:
        return ""
    cost = short * ULTRA_PRICE
    head = (f"Not ready for {name}: it has a catch rate of 3, so even a sleeping, nearly fainted one takes an Ultra Ball only about 4 throws in 100. "
            f"Carry at least {LEGEND_BALLS_MIN} Ultra Balls ({LEGEND_BALLS} is better) or a Master Ball; you have {stock}. ")
    tip = "" if silph_done else "A Master Ball never fails and Silph Co. gives one free: quest('silph_co'). "
    if money >= cost:
        return head + tip + f"shop(item='Ultra Ball', quantity={min(money // ULTRA_PRICE, LEGEND_BALLS - stock)}) buys them; then call this quest again."
    if money + sellable >= cost:
        return head + tip + f"You have ¥{money} and ¥{sellable} of treasure to sell: quest('legend_balls') sells it and buys the balls."
    return (head + tip + f"{short} more cost ¥{cost}; you have ¥{money}" + (f" and ¥{sellable} of treasure" if sellable else "") + f", ¥{cost - money - sellable} short. "
            + earn_line(has_seeker) + " quest('legend_balls') sells the treasure and buys what the money covers; call it again after each earning round.")


def legend_ball_stock(bag: dict[int, int]) -> int:
    """Balls worth throwing at a legendary, in Ultra Balls (a Great Ball counts half). A Master Ball is the whole stock."""
    if bag.get(MASTER_BALL):
        return LEGEND_BALLS
    return bag.get(ULTRA_BALL, 0) + bag.get(GREAT_BALL, 0) // 2
POKE_BALL = 4
RED = 0.25                       # at or below this fraction the foe is weak enough: stop attacking, use status / balls


# Static encounters of an otherwise unobtainable species: the Power Plant's Electrodes (L34 — the wild tables only have Voltorb there; the only wild Electrodes are in Cerulean Cave at L58+).
# Keyed by the map they stand on, so a wild Electrode elsewhere is just a wild Electrode.
STATIC_BY_MAP: dict[tuple, dict[int, str]] = {(1, 95): {101: "Electrode"}}


def is_one_shot(species_id: int, map_key=None, shiny: bool = False) -> bool:
    """A foe that must be caught, not beaten: Snorlax, the legends, Mewtwo anywhere — a static Electrode in the Power Plant — and any SHINY wild Pokémon (1 in 8192: knock it out and it is gone)."""
    return shiny or species_id in ONE_SHOT or (map_key is not None and species_id in STATIC_BY_MAP.get(tuple(map_key[:2]), {}))


def one_shot_name(species_id: int, map_key=None, species_name: str = "", shiny: bool = False) -> str:
    if shiny:
        return f"SHINY {species_name or 'Pokémon'}"
    return ONE_SHOT.get(species_id) or STATIC_BY_MAP.get(tuple(map_key[:2]) if map_key is not None else (), {}).get(species_id, "")


def gentlest_move(move_names, pp, power) -> str:
    """The lowest-power DAMAGING move with PP left, or '' (the safest way to chip a foe down without fainting it). `power` is {move name: base power}."""
    best = None
    for i, n in enumerate(move_names or []):
        if not n or (pp is not None and i < len(pp) and pp[i] <= 0):
            continue
        p = power.get(n, 0)
        if p > 0 and (best is None or p < best[0]):
            best = (p, n)
    return best[1] if best else ""


def protocol(species_id: int, hp: int, max_hp: int, balls: dict, setup_hint: str = "", chip: str = "", asleep_or_para: bool = False, slot: int = SAVE_SLOT, map_key=None,
             shiny: bool = False, species_name: str = "", retry: bool = True) -> str:
    """The ONE-SHOT block for the battle observation, or '' for any other foe. `retry` False (a Nuzlocke): there is no state to load."""
    if not is_one_shot(species_id, map_key, shiny) or not max_hp or hp <= 0:
        return ""                                            # not one of them, or it already fainted (nothing left to protect)
    name = one_shot_name(species_id, map_key, species_name, shiny)
    frac = hp / max_hp
    ball = ("the MASTER BALL (it never fails)" if balls.get(MASTER_BALL) and species_id in LEGENDS else
            "an Ultra Ball" if balls.get(ULTRA_BALL) else "a Great Ball" if balls.get(GREAT_BALL) else "a Poké Ball" if balls.get(POKE_BALL) else "")
    head = ((f"✨ SHINY {species_name or 'Pokémon'}! A 1-in-8192 find — it must be CAUGHT whatever its species or level (even one you own or 'not worth a ball'): "
             "do NOT knock it out, flee, or let it flee. ") if shiny else f"ONE-SHOT: {name} appears once — do NOT knock it out or let it flee. ")
    head += (f"The battle-start state is saved in slot {slot} (and the walk-up in slot {DOORSTEP_SLOT}): if it faints or runs, "
             f"load_state({slot}) and try again, more gently.") if retry else "There is NO second try: weaken it with care."
    if not ball:
        return head + (f" You have no Poké Balls: load_state({slot}) puts back the ones you had when the fight began (a reload restores the bag), then go gently and put it to sleep first." if retry else " You have no Poké Balls.")
    if frac <= RED:
        step = (f"It is in the red ({hp}/{max_hp}): STOP attacking. " + ("It is already asleep / paralysed — " if asleep_or_para else "A status move first if you have one, then ")
                + f"throw {ball} with catch().")
    elif frac <= 0.5:
        step = (f"{hp}/{max_hp}: nearly there — one more careful chip" + (f" ({chip})" if chip else "") + " or a status move, then catch() with " + ball + ".")
    else:
        step = (f"{hp}/{max_hp}: weaken it carefully, one hit at a time" + (f" — use {chip}, your gentlest damaging move" if chip else "")
                + "; never use a strong move or a multi-hit one. Re-check its HP after every turn.")
    return f"{head} {step} {setup_hint}".strip()


def ball_id(name: str) -> int | None:
    """The item id of the ball called `name` ('Master Ball', 'ultra', 'poke ball'), or None."""
    def key(text: str) -> str:
        return text.lower().replace("é", "e").replace("ball", "").strip()
    want = key(name)
    return next((i for i, n in BALL_NAMES.items() if key(n) == want), None)


def roamer_protocol(species_id: int, hp: int, max_hp: int, balls: dict, asleep_or_para: bool = False, slot: int = SAVE_SLOT, retry: bool = True) -> str:
    """The battle block for the ROAMING beast (gBattleTypeFlags says so), which plays unlike the other one-shots: it runs away on its first turn, a thrown ball goes before it, it keeps its damage and
    status between meetings, and a Roar ends it for good."""
    if not max_hp or hp <= 0:
        return ""
    name = ROAMERS.get(species_id, "the roaming beast")
    ball = ("catch(ball='Master Ball') — it never fails" if balls.get(MASTER_BALL) else
            "catch(ball='Ultra Ball')" if balls.get(ULTRA_BALL) else "catch()" if any(balls.values()) else "")
    head = (f"ROAMING {name}: it RUNS AWAY at the end of its first turn, and a ball is thrown before it can act. "
            + (f"Make your FIRST action {ball}." if ball else "You have no Poké Balls: flee_battle() is harmless (it keeps roaming); buy balls and track it again."))
    keep = (f" If it breaks free it flees but keeps this HP ({hp}/{max_hp}){' and its status' if asleep_or_para else ''}: quest('roamer') finds it again, "
            "so a sleep or paralysis move (if your lead is faster) makes the next throw better.")
    never = " NEVER knock it out, and never use Roar or Whirlwind: either deletes it from the game."
    again = f" The battle-start state is saved in slot {slot} (load_state({slot})) if something goes wrong." if retry else ""
    return head + (keep if ball else "") + never + again
