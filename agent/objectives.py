"""Reads the game into the completionist objective list (knowledge/objectives.py). No I/O beyond what the reader already exposes."""
from agent import ra
from agent.story import side_ctx, story_status
from knowledge import objectives, story_beats, sweeps

FLAG_NETWORK_MACHINE = 0x844          # FLAG_SYS_CAN_LINK_WITH_RS: Celio's script sets it and releases the roaming beast in the same breath


def gym_fought(reader, ltm) -> frozenset:
    """Gym trainer flags this run really fought: latched in the journal while the badge was still missing, plus those set right now without the badge."""
    seen = set((getattr(ltm, "data", None) or {}).get("gym_fought", []))
    return frozenset(seen | sweeps.gym_trainers_beaten_now(reader.read_badges()[1], reader.read_flag))


def snapshot(reader, ltm, achievements: bool = True, hidden: bool = False) -> objectives.Game:
    """`achievements=False` skips the RetroAchievements checklist (a few hundred reads) for the every-tick line; `hidden` counts hidden items (a completionist run)."""
    status = story_status(reader, ltm)
    quests = tuple((b.key, b.title, b.where) for b in story_beats.side_quests(status, side_ctx(reader))["now"])
    roamer = reader.read_roamer()
    return objectives.Game(flag=reader.read_flag, var=reader.read_var, badges=int(reader.read_badges()[1]), owned=frozenset(reader.read_dex_owned_ids()),
                           here=tuple(reader.read_current_map()), fought=gym_fought(reader, ltm), achievements=ra.states(reader, ltm) if achievements else {}, quests=quests, hidden=hidden,
                           national=frozenset(reader.read_dex_national_ids()), roamer_gone=bool(reader.read_flag(FLAG_NETWORK_MACHINE)) and roamer is not None and not roamer["active"])


def read(reader, ltm, achievements: bool = True, hidden: bool = False) -> list:
    return objectives.objectives(snapshot(reader, ltm, achievements, hidden))
