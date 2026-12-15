"""Reads the game into the RetroAchievements progress (knowledge.ra_progress): the glue that answers one check spec from the reader. No I/O beyond what the reader already exposes (#358)."""
from agent.story import make_done_check, story_status
from knowledge import ra_progress, sweeps

VAR_SELPHY_MON, VAR_SELPHY_REWARD = 0x4036, 0x403B                      # VAR_RESORT_GORGEOUS_REQUESTED_MON / _REWARD
# the parts of an area each spec kind reads (knowledge.sweeps.progress): "every item" counts the one-time hidden ones too
SWEEP_PARTS = {"sweep": ("trainers", "items"), "sweep_trainers": ("trainers",), "sweep_items": ("items",),
               "sweep_full": ("trainers", "items", "hidden"), "items_full": ("items", "hidden")}


def make_check(reader, ltm):
    """check(spec) -> bool for one spec of knowledge/ra_map.py."""
    done = make_done_check(reader, ltm)
    status = None
    tower = None

    fought = None

    def flag(n) -> bool:
        return bool(reader.read_flag(n))

    def beat_trainer(n) -> bool:
        """A trainer flag that means "this run fought them": a Gym trainer's is also set by the Leader's script, so those go by what was seen before the badge."""
        nonlocal fought
        if n not in sweeps.ALL_GYM_TRAINER_FLAGS:
            return flag(n)
        if fought is None:
            fought = set((getattr(ltm, "data", None) or {}).get("gym_fought", [])) | sweeps.gym_trainers_beaten_now(reader.read_badges()[1], flag)
        return n in fought

    def check(spec) -> bool:
        nonlocal status, tower
        kind, value = spec
        if kind in ("flag", "item", "badge"):
            return done(spec)
        if kind == "trainer":
            return any(beat_trainer(f) for f in value)
        if kind == "trainer_all":
            return all(beat_trainer(f) for f in value)
        if kind == "var_is":                             # a script var holds a value: (var, value)
            var, want = value
            return reader.read_var(var) == want
        if kind == "var_set":
            return reader.read_var(value) != 0
        if kind == "selphy":                             # Lady Selphy: a reward was chosen and nothing is asked for — true only between a fulfilled request and the next one
            return reader.read_var(VAR_SELPHY_REWARD) != 0 and reader.read_var(VAR_SELPHY_MON) == 0
        if kind == "caught":
            return bool(reader.read_dex_owned_national(value))
        if kind == "caught_any":
            return any(reader.read_dex_owned_national(n) for n in value)
        if kind == "dex_no_trade":                       # at least this many species registered that count without an external trade
            from knowledge.dex_plan import trade_free_count
            delivered = (getattr(ltm, "data", None) or {}).get("partner_species", [])
            return trade_free_count(reader.read_dex_national_ids(), delivered) >= value
        if kind == "stat":                               # a game stat reached a value: (constants/game_stat.h index, minimum)
            index, least = value
            return (reader.read_game_stat(index) or 0) >= least
        if kind == "fame_full":                          # the Fame Checker holds all 6 flavor texts of all 16 people
            return all(len(texts) == 6 for texts in reader.read_fame_checker().values())
        if kind == "rematch_top":                        # every VS Seeker ladder is at its top party
            from knowledge import rematches
            return rematches.status(flag)["at_top"] == len(rematches.REMATCHES)
        if kind == "tower":
            if tower is None:
                tower = reader.read_trainer_tower()
            return bool(tower[value]["prize"])
        if kind == "beat":
            if status is None:
                status = story_status(reader, ltm)
            return status.get(value) == "done"
        if kind in SWEEP_PARTS:
            parts = SWEEP_PARTS[kind]
            prog = sweeps.progress(value, beat_trainer if kind == "sweep_trainers" else flag)
            return sweeps.complete({k: v for k, v in prog.items() if k in parts}, hidden=True)
        return False
    return check


def states(reader, ltm) -> dict:
    """{achievement id: 'yes' | 'probably' | 'no' | 'unknown'} for the whole set, from the live game. An achievement whose evidence does not last (ra_progress.TRANSIENT) is latched in the
    journal the first time it is seen, as the site's own unlock would be."""
    out = ra_progress.evaluate(make_check(reader, ltm))
    data = getattr(ltm, "data", None)
    if data is None:
        return out
    latched = set(data.get("ra_latched", []))
    new = {aid for aid in ra_progress.TRANSIENT if out.get(aid) in ("yes", "probably") and aid not in latched}
    for aid in ra_progress.TRANSIENT:
        if aid in latched | new:
            out[aid] = "yes"
    if new:
        data["ra_latched"] = sorted(latched | new)
    return out
