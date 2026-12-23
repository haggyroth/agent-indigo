"""Readiness assessment (pure): what a good Pokémon player would sort out BEFORE walking on.

The agent drifted into "go_to everything": travel tools were so convenient that healing, PP, catching and
levelling the whole team were only done when something broke. This module turns the party's actual state into
a short prioritised to-do list that is (a) shown to the model every overworld tick and (b) used by go_to as a
pre-flight check for the things that must not be skipped (hurt party, out of attack PP).
"""
from dataclasses import dataclass

from knowledge.leafgreen_data import GYMS, GYM_ACE_LEVEL
from knowledge.party import attack_pp, can_attack, lagging_mons
from game.state import can_battle

HURT_FRACTION = 0.5        # any member below this → heal
LEAD_FRACTION = 0.6        # the lead matters more
MIN_TEAM = 4               # below this, keep catching
MIN_BALLS, MIN_POTIONS = 5, 3
TRAINER_FIRST_LEVEL = 28   # from this top level the grass near the towns pays almost nothing: the train advice names the roads' trainers (knowledge.trainer_xp)


@dataclass(frozen=True)
class Need:
    level: str      # "must" | "should"
    code: str       # heal | shop | catch | train | level
    text: str


FLAG_SILPH_DONE = 0x3E          # FLAG_HIDE_SAFFRON_ROCKETS: Giovanni is beaten in Silph Co. — the grunt leaves Sabrina's door
SILPH_LOCKED = ("Sabrina", "Giovanni")     # gyms that cannot open before Silph Co. is cleared (Giovanni's needs Sabrina's badge)


def next_gym_target(gyms_beaten, silph_done: bool = True) -> tuple[str, int] | None:
    """(leader, recommended lead level) for the next gym still owed AND open: one level under its ace. Before Silph Co. is cleared Sabrina's door is
    blocked, so the next one is Blaine (or none: Silph Co. comes first)."""
    beaten = set(gyms_beaten or [])
    locked = () if silph_done or "Sabrina" in beaten else SILPH_LOCKED      # Sabrina beaten means Silph Co. is behind us (a fixture's patched badges may not set the flag)
    nxt = next((g for g in GYMS if g["leader"] not in beaten and g["leader"] not in locked), None)
    if nxt is None:
        return None
    return nxt["leader"], max(5, GYM_ACE_LEVEL.get(nxt["leader"], 20) - 1)


SAVE_EVERY_BATTLES = 25         # fights since the last cartridge save before it is worth mentioning again


def battles_total(data: dict) -> int:
    """Fights fought so far, from the long-term counters (won + lost + fled + caught)."""
    return sum(data.get(k, 0) for k in ("battles_won", "battles_lost", "battles_fled", "battles_caught"))


def save_note(badges: int, battles: int, saved_badges, saved_battles: int) -> str:
    """Why a cartridge save is due ('' when it is not): never saved, a new badge, or a lot of fights since the last one."""
    if saved_badges is None:
        return "" if battles < 5 and not badges else "you have never saved the game"
    if badges > saved_badges:
        return f"you earned {badges - saved_badges} badge(s) since the last save"
    if battles - saved_battles >= SAVE_EVERY_BATTLES:
        return f"{battles - saved_battles} battles since the last save"
    return ""


FLAG_POKEDEX = 0x829            # FLAG_SYS_POKEDEX_GET: Oak has the parcel — the first phase of the game (the starter, the rival, the parcel run) is over


def assess(party, balls: int = 0, potions: int = 0, money: int = 0, gyms_beaten=(), dex=None, tms=None,
           boxes=None, save_due: str = "", pokedex: bool = True, trainer_hint: str = "", silph_done: bool = True, move_nudge: str = "",
           game_clear: bool = False) -> list[Need]:
    """What to sort out before travelling on. `pokedex=False` is the opening (before Oak's Pokédex): the Viridian Mart sells nothing, Oak hands out the first Poké Balls, Brock is far away and
    the road north is shut — so the only advice is to heal. (A watched new-game run read "shop(), catch more, grind(13) first" at the Mart, shopped fruitlessly a dozen times and then
    grinded on Route 22 instead of taking the parcel to Oak.)"""
    needs: list[Need] = []
    if not party:
        return needs
    alive = [p for p in party if can_battle(p)]
    hurt = [p for p in party if p.max_hp and p.current_hp / p.max_hp < HURT_FRACTION]
    lead = party[0]
    why = []
    if lead.max_hp and lead.current_hp / lead.max_hp < LEAD_FRACTION:
        why.append(f"{lead.nickname or lead.species_name} is at {lead.current_hp}/{lead.max_hp} HP")
    elif hurt:
        why.append(f"{len(hurt)} Pokémon below half HP")
    if any(p.current_hp == 0 for p in party):
        why.append("a Pokémon has fainted")
    strikers = [p for p in alive if can_attack(p)]
    best = max(strikers, key=lambda p: (p.level, attack_pp(p)), default=None)
    if alive and best is None:
        why.append("no Pokémon has attacking PP left")
    elif best is not None and attack_pp(best) <= 2:
        why.append(f"{best.nickname or best.species_name} is almost out of attack PP")
    if why:
        needs.append(Need("must", "heal", "heal() at a Pokémon Center (HP and PP): " + "; ".join(why)))

    if not pokedex:
        return needs
    if (balls < MIN_BALLS or potions < MIN_POTIONS) and money >= 500:
        short = [f"{n} ({have}/{want})" for n, have, want in
                 (("Poké Balls", balls, MIN_BALLS), ("Potions", potions, MIN_POTIONS)) if have < want]
        from knowledge.shopping import shop_destination_note
        needs.append(Need("should", "shop", f"shop() — low on {', '.join(short)} and you have ¥{money}" + shop_destination_note(len(gyms_beaten), money)))

    if len(party) < MIN_TEAM:
        needs.append(Need("should", "catch",
                          f"only {len(party)} Pokémon — catch more: wild encounters in tall grass "
                          "(grind() catches worthwhile ones automatically; or weaken one with use_move, then catch())"))

    lag = lagging_mons(party)
    if lag:
        top = max(p.level for p in party)
        names = ", ".join(f"{p.nickname or p.species_name} L{p.level}" for _, p in lag)
        fix = "grind() with no level trains them" + (f" — but at L{top} " + trainer_hint if trainer_hint and top >= TRAINER_FIRST_LEVEL else "")
        needs.append(Need("should", "train", f"{names} trail the top L{top} by more than 7 levels — {fix}"))

    tgt = next_gym_target(gyms_beaten, silph_done)
    top_level = max((p.level for p in party), default=0)
    owed = next_gym_target(gyms_beaten)
    if tgt is None and owed and owed[0] in SILPH_LOCKED:
        from knowledge.beat_readiness import NEEDS, level_shortfall
        short = level_shortfall("silph_co", party)
        if short:
            need = NEEDS["silph_co"]
            needs.append(Need("should", "level", f"Sabrina's gym is next, but a Rocket grunt blocks its door until Silph Co. is cleared — quest('silph_co') first: "
                                                 f"it trains the team on the building's Rocket trainers (L25-37), then your rival (7F) and Giovanni (11F) want L{need.top} "
                                                 f"for the best and {need.depth} at L{need.floor}+ ({'; '.join(short)})"))
    elif tgt and top_level < tgt[1]:
        how = (f"grind({tgt[1]}) first" if top_level < 30 else
               "wild grass gives an ace this strong almost no XP: balance the weaker members with grind() (no level) and level the "
               "ace on trainers / dungeons (grind(N) is refused when no open grass reaches that level)" + (f" — {trainer_hint}" if trainer_hint else ""))
        needs.append(Need("should", "level", f"{tgt[0]}'s gym is next (ace L{GYM_ACE_LEVEL.get(tgt[0], '?')}): "
                                             f"your best is L{top_level} — {how}"))
    if not blocking(needs):
        from knowledge.team import gaps
        for g in gaps(party, boxes, gyms_beaten)[:2]:
            needs.append(Need("should", "hunt" if g.code == "gym" else "hm", f"team gap — {g.text}"))
    if boxes and not blocking(needs):
        from knowledge.mon_quality import upgrade_swaps
        for line in upgrade_swaps(party, boxes, limit=1):
            needs.append(Need("should", "upgrade", f"better specimen in the PC — {line}"))
    if tms and not blocking(needs):
        from knowledge.bag import tm_advice
        for adv in tm_advice(party, tms):
            needs.append(Need("should", "teach", f"TM upgrade — {adv.text}"))
    if move_nudge and not blocking(needs):
        needs.append(Need("should", "teach", move_nudge))
    if save_due and not blocking(needs):
        needs.append(Need("should", "save", f"save_game() — {save_due}; a real cartridge save survives a crash or a restart "
                                            "(save_state only keeps emulator slots)"))
    if dex and dex[0] < 151 and not blocking(needs) and balls >= 3:
        why = ("part of what is left now that the game is cleared: catch species you don't own yet (a full party sends them to the PC box)." if game_clear else
               "a SECONDARY goal: also catch species you don't own yet (a full party sends them to the PC box). Beating the game stays the main objective.")
        needs.append(Need("should", "dex", f"Pokédex {dex[0]}/151 caught ({dex[1]} seen) — {why}"))
    return needs


def blocking(needs) -> list[Need]:
    return [n for n in needs if n.level == "must"]


def render(needs) -> str:
    """Compact block for the observation ('' when all is well)."""
    if not needs:
        return ""
    lines = [("⛔ " if n.level == "must" else "• ") + n.text for n in needs]
    return "READINESS — sort these out before travelling on (go_to is only for travel; it won't do them):\n" + "\n".join(lines)
