"""Reads what `knowledge.move_plan` needs from the running game (the Coin Case balance, which tutors and gift TMs are already used up)."""
from knowledge.move_plan import GIFTS
from knowledge.tmhm import TMHM
from knowledge.tutors import TUTORS

FLAG_GOT_COIN_CASE = 0x243


def plan_inputs(reader) -> dict:
    """The keyword arguments of `move_plan.plan/line/nudge` for the current game."""
    coins = reader.read_coins() if reader.read_flag(FLAG_GOT_COIN_CASE) else None
    owned = [TMHM[i][0] for i, _q in reader.read_tmhm_pocket() if i in TMHM]
    return {"coins": coins, "owned_labels": owned,
            "tutors_done": {k for k, row in TUTORS.items() if reader.read_flag(row[4])},
            "gifts_done": {iid for iid, (flag, _who, _place) in GIFTS.items() if reader.read_flag(flag)}}
