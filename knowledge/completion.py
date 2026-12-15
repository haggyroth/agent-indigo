"""What is left after the Hall of Fame (pure data + logic; no I/O) — information for the model, never a wall (#357).

`RUN_MODE=completionist` keeps a run going past the Hall of Fame; this module says what "complete" means and describes the remainder, ordered by what is available now.
The target (decided 2026-12-14): the Hall of Fame, every Kanto species, 171 species in the National Pokédex, every side quest, every sweep area cleared (trainers, item balls, one-time
hidden items) and every achievement of the RetroAchievements set except the ones that hang on luck or a very long grind, and two no script can earn: "Gotta Catch 'em All" (171 species without an
external trade is every one the cartridge has, Day Care breeding included) and the Togepi egg. Whatever a passed point of no return took is reported, never waited for."""
from typing import NamedTuple

from knowledge import objectives
from knowledge import story_beats as sb
from knowledge.area_sweeps import AREAS
from knowledge.ra_set import ACHIEVEMENTS

KANTO_DEX = 151
NATIONAL_TARGET = 171              # species in the National Pokédex, the trade partner's included (the set's own "Gotta Catch 'em All" bars them)
NATIONAL_DEX_FLAG = 0x840          # FLAG_SYS_NATIONAL_DEX (set by EnableNationalPokedex, with nationalMagic 0xB9 and VAR_NATIONAL_DEX 0x6258)
ONE_ISLAND_FLAG = 0x89B            # FLAG_WORLD_MAP_ONE_ISLAND: Oak's National Dex scene needs it (the Sevii Islands visited) AND 60 species caught, after the Hall of Fame
NATIONAL_DEX_CAUGHT = 60
# Listed like the others, never waited for: 7-7-7 on the slots, a record Magikarp, a record Heracross, Mystery Gift (the Mart questionnaire's phrase), every VS Seeker ladder at its top,
# 171 species without an external trade (decided 2026-12-14: it needs breeding) and the Togepi egg (it needs maximum friendship).
OPTIONAL_ACHIEVEMENTS = frozenset({541989, 541962, 541982, 541903, 541992, 34809, 541981})


class Remaining(NamedTuple):
    """What still stands between the run and the target."""
    kanto: tuple                   # Kanto species ids not caught and still obtainable
    national: int                  # species short of NATIONAL_TARGET
    areas: tuple                   # sweep areas with something left to do
    achievements: tuple            # achievement ids still to earn

    def __bool__(self) -> bool:
        return bool(self.kanto or self.national or self.areas or self.achievements)

    def text(self) -> str:
        """'12 Kanto species, 5 more for the National Pokédex's 171, 3 areas, 9 achievements' ('' when nothing is left)."""
        parts = []
        if self.kanto:
            parts.append(f"{len(self.kanto)} Kanto species")
        if self.national:
            parts.append(f"{self.national} more species for the National Pokédex's {NATIONAL_TARGET} (quest('dex'))")
        if self.areas:
            parts.append(f"{len(self.areas)} area{'s' if len(self.areas) > 1 else ''} not cleared (quest('todo all'))")
        if self.achievements:
            parts.append(f"{len(self.achievements)} achievement{'s' if len(self.achievements) > 1 else ''} (quest('achievements'))")
        return ", ".join(parts)


def remaining(g: objectives.Game) -> Remaining:
    """What is left of the target from a snapshot of the game (knowledge.objectives.Game with its achievements and national species read)."""
    lost = objectives.lost_species(g)
    kanto = tuple(s for s in range(1, KANTO_DEX + 1) if s not in g.owned and s not in lost)
    areas = tuple(a for a in AREAS if any(objectives.area_left(a, g)))
    gone = objectives.lost_achievements(g)
    achievements = tuple(aid for aid, *_ in ACHIEVEMENTS
                         if aid not in OPTIONAL_ACHIEVEMENTS and aid not in gone and g.achievements.get(aid) not in ("yes", "probably"))
    return Remaining(kanto, max(0, NATIONAL_TARGET - len(g.national)), areas, achievements)


def open_side_quests(status: dict, ctx: sb.SideCtx) -> list[str]:
    """Keys of the side quests (not post-game) that are neither done nor out of reach: the ones a completion run still has to do."""
    sq = sb.side_quests(status, ctx)
    return [b.key for b in sq["now"] if b.tier == "side"] + [b.key for b, _why in sq["locked"] if b.tier == "side"]


def reached(g: objectives.Game, status: dict, ctx: sb.SideCtx) -> bool:
    """The completion target: the Hall of Fame, every side quest done and nothing left of the rest."""
    return bool(ctx.game_clear) and not open_side_quests(status, ctx) and not remaining(g)


def post_game_text(dex_owned: int, national: bool, status: dict, ctx: sb.SideCtx, left: Remaining | None = None) -> str:
    """The post-game briefing (one paragraph, information only): what is left, ordered by availability now. `left` adds what the completion target still asks for."""
    parts = [f"POST-GAME (the game is cleared — nothing forces you to stop): Pokédex {dex_owned}/{KANTO_DEX} caught"]
    now = [b for b in sb.side_quests(status, ctx)["now"]]
    if now:
        parts.append("side quests open now: " + ", ".join(b.key for b in now[:6]) + (f" (+{len(now) - 6} more)" if len(now) > 6 else ""))
    more = len(open_side_quests(status, ctx)) - len([b for b in now if b.tier == "side"])
    if more > 0:
        parts.append(f"{more} more not open yet (quest() says why)")
    if not national:
        need = []
        if dex_owned < NATIONAL_DEX_CAUGHT:
            need.append(f"{NATIONAL_DEX_CAUGHT - dex_owned} more species caught")
        if ONE_ISLAND_FLAG not in ctx.flags:
            need.append("a visit to the Sevii Islands (One Island)")
        parts.append("the National Pokédex: talk to Prof. Oak once you have " + (" and ".join(need) if need else "everything it asks for — he is waiting in Pallet Town"))
    if left:
        parts.append("to complete the run: " + left.text())
    parts.append("quest() runs the legendaries and the Sevii beats it lists; quest('roamer') hunts the roaming beast once Celio's machine is linked")
    return "; ".join(parts) + "."
