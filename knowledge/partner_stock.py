"""What the FireRed trade partner holds (pure data; no I/O): the species one LeafGreen save cannot get by itself (#363, run modes).

Two groups: the FireRed exclusives (generated: knowledge.exclusives), and the species a single save gets at most one choice of — the other starter lines, the other fossil line, the
other Fighting Dojo Pokémon, a second Eevee (one save gets one Eeveelution) and Mew, which only ever came from an event. The partner gives the BASE form of a line; levelling and
stones are the player's work, exactly as for the exclusives. No event is emulated: the partner simply owns a Mew with the "fateful encounter" bit set, without which the game
refuses to trade it (trade.c) and it disobeys (battle_util.c). With these and the trade evolutions, all 151 Kanto species can be had."""
from knowledge.exclusives import FIRERED_ONLY

MEW = 151
# species id -> (level the partner's one has: the level the game itself hands it out at, why one save cannot get it)
ONE_PER_SAVE: dict[int, tuple[int, str]] = {
    1: (5, "one save gets one of the three starters"),
    4: (5, "one save gets one of the three starters"),
    7: (5, "one save gets one of the three starters"),
    106: (25, "the Fighting Dojo gives one of Hitmonlee / Hitmonchan"),
    107: (25, "the Fighting Dojo gives one of Hitmonlee / Hitmonchan"),
    133: (25, "one gift Eevee, so only one of the three Eeveelutions"),
    138: (5, "one of the two Mt. Moon fossils can be taken"),
    140: (5, "one of the two Mt. Moon fossils can be taken"),
    MEW: (30, "Mew only ever came from an event"),
}

# species id -> level the partner holds it at
STOCK: dict[int, int] = {**{s: lv for s, (lv, _where) in FIRERED_ONLY.items()}, **{s: lv for s, (lv, _why) in ONE_PER_SAVE.items()}}


def why(sid: int) -> str:
    """Why the partner holds `sid`, in the player's terms ('' when it does not)."""
    if sid in FIRERED_ONLY:
        lv, where = FIRERED_ONLY[sid]
        return f"a FireRed exclusive (found in FireRed at {where}, L{lv}+)"
    return ONE_PER_SAVE[sid][1] if sid in ONE_PER_SAVE else ""
