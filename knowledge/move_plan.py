"""A move plan for the party (pure; no I/O): which moves the team is MISSING that are within reach, and what each one costs.

Moves reach a Pokémon four ways. The game offers level-up moves by itself (`knowledge.movelearn` decides which to keep) and `knowledge.bag.tm_advice`
covers TMs already in the TM Case. This covers the rest: TMs the player does not hold yet (Game Corner prizes, two NPC gifts) and the free one-time
move tutors. Without it a Raichu that evolved before level 26 never meets Thunderbolt: nothing offers it, and nothing says that 4000 coins buy it.

Every candidate is scored by `knowledge.bag.move_upgrade`, the same rule the bag advice uses (expected damage, STAB, new coverage, never a suicide move,
never the last attack), so the plan and the bag advice cannot disagree. The Celadon Dept. Store TMs stay in `knowledge.tm_plan` (they cost money, not coins)."""
from dataclasses import dataclass

from knowledge.bag import move_upgrade
from knowledge.game_corner import PRIZES
from knowledge.tmhm import TMHM
from knowledge.tmhm_learnsets import LEARNSETS, can_learn
from knowledge.tutors import TUTORS

NUDGE_GAIN = 40            # an upgrade this big (score points) earns a readiness line when it is doable right now…
NUDGE_VALUE = 90           # …and the move itself is strong (a free slot makes any move look like a gain: Mega Punch on a L16 Sandshrew is not worth a nag)
FLAG_GOT_TM29 = 0x245      # Mr. Psychic, Saffron City
FLAG_GOT_TM27 = 0x25B      # the little girl on Route 12 (north entrance, 2F)

# NPC gift TMs the Bag cannot show before they are collected: item id -> (flag, giver, place). Gym leaders hand theirs over at the fight and
# the Celadon Dept. Store is `tm_plan`, so only the two worth walking to are here.
GIFTS: dict[int, tuple[int, str, str]] = {
    289 + 28: (FLAG_GOT_TM29, "Mr. Psychic", "Mr. Psychic's House in Saffron City"),
    289 + 26: (FLAG_GOT_TM27, "the little girl", "the Route 12 gate house, north entrance 2F"),
}
# Where each giver stands (pokefirered map.json): item id -> ((bank, id), (x, y)). `tutor(move)` walks there, so the advice is something the model can call.
GIFT_NPCS: dict[int, tuple[tuple[int, int], tuple[int, int]]] = {
    289 + 28: ((14, 8), (7, 4)),
    289 + 26: ((23, 1), (7, 5)),
}


def gift_for(move: str) -> int | None:
    """The gift TM item id for a move name or TM label ('Psychic', 'TM29'), else None."""
    key = str(move).strip().lower()
    return next((iid for iid in GIFTS if key in (TMHM[iid][0].lower(), TMHM[iid][1].lower())), None)


@dataclass(frozen=True)
class Upgrade:
    mon: str
    species: str
    move: str
    source: str            # 'prize' | 'tutor' | 'gift'
    gain: float
    value: float
    ready: bool            # doable now: coins in hand, or free
    text: str


def _who(mon) -> str:
    return getattr(mon, "nickname", "") or mon.species_name


def plan(party, coins: int | None = None, owned_labels=(), tutors_done=(), gifts_done=(), limit: int = 3) -> list[Upgrade]:
    """The best reachable upgrades, biggest gain first, at most `limit`, one per Pokémon and one per source item.
    `coins` is the Coin Case balance (None = no Coin Case yet), `owned_labels` the TM labels already in the TM Case ('TM24'),
    `tutors_done` the TUTORS keys already used, `gifts_done` the item ids of the NPC gifts already collected."""
    from knowledge.leafgreen_data import SUICIDE_MOVES
    cands: list[tuple[float, int, Upgrade, str]] = []        # (gain, party slot, upgrade, source item key)
    have = set(owned_labels or ())

    def offer(slot, mon, move, move_id, source, key, ready, where, how_to):
        up = move_upgrade(mon, move, move_id)
        if up is None or move in SUICIDE_MOVES:
            return
        value, forget, old, how = up
        who = _who(mon)
        call = how_to.format(pokemon=mon.species_name, forget=f", forget='{forget}'" if forget else "")
        text = f"{who}: {move} (~{value:.0f}) {how} — {where} → {call}"
        cands.append((value - old, slot, Upgrade(who, mon.species_name, move, source, value - old, value, ready, text), key))

    for slot, mon in enumerate(party):
        for p in PRIZES:
            if p.kind != "tm" or p.id not in TMHM or TMHM[p.id][0] in have or not can_learn(mon.species_id, p.id):
                continue
            label, move, move_id = TMHM[p.id]
            if coins is None:
                where, ready = f"{label} costs {p.coins} coins at the Celadon Game Corner (needs the Coin Case: quest('coin_case'))", False
            elif coins >= p.coins:
                where, ready = f"{label} costs {p.coins} coins at the Celadon Game Corner and you have enough", True
            else:
                where, ready = (f"{label} costs {p.coins} coins at the Celadon Game Corner, you have {coins} "
                                f"({p.coins - coins} more: game_corner('slots', N))"), False
            offer(slot, mon, move, move_id, "prize", label, ready, where,
                  f"shop(item='{label}') then teach_move('{label}', pokemon='{{pokemon}}'{{forget}})")
        for iid, (_flag, giver, place) in GIFTS.items():
            label, move, move_id = TMHM[iid]
            if iid in gifts_done or label in have or not can_learn(mon.species_id, iid):
                continue
            offer(slot, mon, move, move_id, "gift", label, True, f"{label} is a free gift from {giver} ({place})",
                  f"tutor(move='{move}', pokemon='{{pokemon}}'{{forget}})")          # one call: it goes there, takes the TM and teaches it
        for key, (move, idx, _map, _xy, _flag, place, note) in TUTORS.items():
            if key in tutors_done or not (LEARNSETS.get(mon.species_id, 0) >> idx & 1):
                continue
            offer(slot, mon, move, 0, "tutor", f"tutor:{key}", not note,
                  f"free one-time tutor at {place}" + (f" ({note})" if note else ""),
                  f"tutor(move='{move}', pokemon='{{pokemon}}'{{forget}})")
    cands.sort(key=lambda c: -c[0])
    out, used_mon, used_key = [], set(), set()
    for _gain, slot, up, key in cands:
        if slot in used_mon or key in used_key:
            continue
        used_mon.add(slot)
        used_key.add(key)
        out.append(up)
        if len(out) >= limit:
            break
    return out


def line(party, coins=None, owned_labels=(), tutors_done=(), gifts_done=()) -> str:
    """The team_report block ('' when nothing reachable would help)."""
    rows = plan(party, coins, owned_labels, tutors_done, gifts_done)
    if not rows:
        return ""
    return "Move plan (moves the team is missing that are within reach):\n" + "\n".join("  " + r.text for r in rows)


def nudge(party, coins=None, owned_labels=(), tutors_done=(), gifts_done=()) -> str:
    """One readiness line for the single biggest upgrade that can be done right now ('' when none is big or ready enough)."""
    for up in plan(party, coins, owned_labels, tutors_done, gifts_done, limit=6):
        if up.ready and up.gain >= NUDGE_GAIN and up.value >= NUDGE_VALUE:
            return f"move upgrade — {up.text}"
    return ""
