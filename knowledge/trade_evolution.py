"""The TRADE EVOLUTION line: Kadabra, Machoke, Graveler and Haunter evolve only by trade, and the model has a tool for it (trade_evolve) that nothing else points at.

Their level-up moves are the same before and after (Alakazam swaps Role Play for Calm Mind at L33), so waiting for a level gains nothing; the evolved form is +90-100 base stats. The
nudge therefore shows from the moment one is on the team. Pure: the caller says which party members qualify and whether the Cable Club partner can run."""


def trade_evolution_nudge(candidates: list, ready: bool) -> str:
    """`candidates`: [(name to call it by, how to show it, level, evolved name, base-stat gain)] for the party's trade-evolution Pokémon; `ready`: Pokédex given, two or more Pokémon in the party, and the partner
    save and link module present (otherwise the tool would answer with an error — a nudge into a dead end). '' when there is nothing to do."""
    if not candidates or not ready:
        return ""
    one = candidates[0]
    names = ", ".join(f"{shown} (L{lv}) -> {to}" for _n, shown, lv, to, _g in candidates)
    gain = max(g for *_x, g in candidates)
    more = "" if len(candidates) == 1 else " Do the others the same way."
    return (f"TRADE EVOLUTION: {names} evolve only by trade — about +{gain} base stats, same moves. trade_evolve('{one[0]}') does it in one call: it goes to a Pokémon Center's Cable "
            f"Club (2F) and back, no partner needed.{more}")
