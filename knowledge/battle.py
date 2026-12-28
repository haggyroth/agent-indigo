# Battle analysis helpers for the observation string.
# No I/O. Pure functions over POKEMON_TYPES, MOVE_TYPE, GEN3_CATEGORY,
# and the TYPE_CHART.
from __future__ import annotations
from knowledge.type_chart import get_effectiveness
from knowledge.leafgreen_data import (
    POKEMON_TYPES, MOVE_TYPE, GEN3_CATEGORY, STATUS_MOVES,
    MOVE_POWER, SUICIDE_MOVES,
)
from game.state import can_battle


def _type_label(t: str) -> str:
    NAMES = {
        "NOR": "Normal", "FIR": "Fire",    "WAT": "Water", "ELE": "Electric",
        "GRS": "Grass",  "ICE": "Ice",     "FIG": "Fight", "POI": "Poison",
        "GRD": "Ground", "FLY": "Flying",  "PSY": "Psychic","BUG": "Bug",
        "ROC": "Rock",   "GHO": "Ghost",   "DRG": "Dragon", "DRK": "Dark",
        "STL": "Steel",
    }
    return NAMES.get(t, t)


def effectiveness_vs(move_type: str, defender_types: tuple[str, ...]) -> float:
    """Combined multiplier for move_type hitting a Pokemon with the given types."""
    mult = 1.0
    for dt in defender_types:
        mult *= get_effectiveness(move_type, dt)
    return mult


def overworld_pp_summary(move_names: list[str], pp: list[int],
                         low_threshold: int = 5) -> tuple[str, str | None]:
    """Overworld PP readout for the lead: a per-move "Name PP:n" line, plus a warning
    when the total PP left on ATTACKING (non-status) moves is at/below `low_threshold`.
    Outside battle the agent is otherwise blind to PP and will run its damaging moves
    dry across a trainer gauntlet; a Pokémon Center heal restores PP, so it should
    retreat while it still can. Returns ("", None) if the mon has no moves."""
    bits: list[str] = []
    atk_pp = 0
    for nm, p in zip(move_names, pp):
        if not nm:
            continue
        bits.append(f"{nm} PP:{p}")
        if nm not in STATUS_MOVES:
            atk_pp += p
    if not bits:
        return "", None
    line = "Lead moves: " + ", ".join(bits)
    warn = None
    if atk_pp <= low_threshold:
        warn = (f"⚠ LOW PP: only {atk_pp} PP left on your attacking moves — heal at a "
                "Pokémon Center (it restores PP) BEFORE more battles, or you'll be "
                "stuck using Struggle.")
    return line, warn


def annotate_moves(move_names: list[str],
                   opponent_name: str = "",
                   pp_list: list[int] | None = None,
                   opp_statused: bool = False,
                   disabled_slot: int | None = None,
                   disabled_turns: int = 0,
                   wild: bool | None = None,
                   foe_asleep: bool = False,
                   user_level: int = 0,
                   foe_level: int = 0,
                   hidden_power: tuple | None = None,
                   attacker_types=(),
                   foe_ability: int = 0) -> str:
    """Return a compact summary of each move with slot number, type, damage
    category, PP remaining, and effectiveness vs the opponent.

    Format: [N]Name[Type/Cat ×mult PP:cur] or [N]Name[Type/Cat PP:cur] if unknown.
    Moves with PP=0 are flagged NO PP — they cannot be selected. When the opponent
    already has a major status, status-inflicting moves are flagged WON'T STICK.
    ×0=immune  ×0.5=not very  ×1=normal  ×2=super  ×4=super super
    STAB marks a damaging move of the attacker's own type (×1.5); a status move the foe's type blocks says so.
    `foe_ability` (gBattleMons[1]) adds the type-wide immunities the chart cannot see: Levitate vs Ground, Volt Absorb, Water Absorb, Flash Fire.
    """
    from knowledge.leafgreen_data import STATUS_INFLICTING_MOVES
    from knowledge.move_semantics import ability_blocks, gets_stab, role_tag, status_blocked
    opp_types = POKEMON_TYPES.get(opponent_name.upper().strip())

    parts: list[str] = []
    for idx, name in enumerate(move_names):
        slot = idx + 1
        if not name:
            continue

        pp_cur = pp_list[idx] if (pp_list and idx < len(pp_list)) else None
        pp_tag = ""
        if pp_cur is not None:
            pp_tag = f" PP:{pp_cur}" + (" NO PP" if pp_cur == 0 else "")
        if disabled_slot is not None and idx == disabled_slot:
            pp_tag = f" DISABLED ({disabled_turns} turns) — unusable, pick another"
        if opp_statused and name in STATUS_INFLICTING_MOVES:
            pp_tag += " WON'T STICK (already statused)"

        mtype = MOVE_TYPE.get(name)
        if name == "Hidden Power" and hidden_power:
            mtype = hidden_power[0]
        role = role_tag(name, wild=wild, foe_asleep=foe_asleep, user_level=user_level, foe_level=foe_level,
                        hidden_power=hidden_power)
        role = f" — {role}" if role else ""
        if name in STATUS_MOVES:
            # No damage, so type effectiveness is meaningless (it used to read "Leech Seed ×4 SUPER").
            tl = f"{_type_label(mtype)}/" if mtype else ""
            blocked = status_blocked(name, opp_types) if opp_types else ""
            if blocked:
                role = f" — NO EFFECT on this foe: {blocked}"
            parts.append(f"[{slot}]{name}[{tl}Status — deals NO damage{role}{pp_tag}]")
            continue
        if mtype is None:
            parts.append(f"[{slot}]{name}[?{pp_tag}]")
            continue
        pp_tag = role + pp_tag
        category = GEN3_CATEGORY.get(mtype, "?")
        cat_short = "Phys" if category == "Physical" else "Spec"

        stab = " STAB" if gets_stab(name, attacker_types, hidden_power) else ""
        if (ab := ability_blocks(mtype, foe_ability)):
            parts.append(f"[{slot}]{name}[{_type_label(mtype)}/{cat_short} ×0 IMMUNE — NO EFFECT: this foe's {ab} ability{pp_tag}]")
        elif opp_types:
            mult = effectiveness_vs(mtype, opp_types)
            if mult == 0:
                stab = ""
                eff = "×0 IMMUNE — NO EFFECT"
            elif mult < 1:
                eff = f"×{mult:.1g} weak"
            elif mult == 1:
                eff = "×1"
            elif mult == 2:
                eff = "×2 SUPER"
            else:
                eff = f"×{mult:.0f} SUPER"
            parts.append(f"[{slot}]{name}[{_type_label(mtype)}/{cat_short} {eff}{stab}{pp_tag}]")
        else:
            parts.append(f"[{slot}]{name}[{_type_label(mtype)}/{cat_short}{stab}{pp_tag}]")

    return "  ".join(parts)


def _has_major_status(status: str) -> bool:
    """True if the opponent already carries a major status (sleep/poison/paralysis/
    burn/freeze) — from decode_status(). 'healthy'/'unknown'/'' are not statuses."""
    s = (status or "").lower()
    return any(k in s for k in ("asleep", "sleep", "poison", "paralyz", "burn", "frozen", "freeze"))


def battle_summary(move_names: list[str],
                   opponent_name: str,
                   player_hp_pct: float,
                   pp_list: list[int] | None = None,
                   attacker_types: tuple[str, ...] = (),
                   opponent_status: str = "",
                   disabled_slot: int | None = None,
                   disabled_turns: int = 0,
                   backup_hint: str = "",
                   wild: bool | None = None,
                   user_level: int = 0,
                   foe_level: int = 0,
                   foe_hp: int = 0,
                   user_hp_frac: float = 1.0,
                   hidden_power: tuple | None = None,
                   foe_ability: int = 0, catching: bool = False, acc_stage: int = 0) -> str:
    """Full battle analysis block injected into the obs string during IN_BATTLE.

    `attacker_types` (the acting Pokémon's types) enables a STAB bonus when
    ranking the best move. `opponent_status` (from decode_status) drives the
    "don't re-apply a status" guidance. `acc_stage` (move_semantics.net_accuracy) ranks
    the best move by its real chance to hit after accuracy / evasion changes.
    """
    lines: list[str] = []

    opp_types = POKEMON_TYPES.get(opponent_name.upper().strip())
    status_tag = ""
    opp_statused = _has_major_status(opponent_status)
    if opp_statused:
        status_tag = f" — {opponent_status.upper()}"
    if opp_types:
        type_str = "/".join(_type_label(t) for t in opp_types)
        lines.append(f"Opponent: {opponent_name} [{type_str}]{status_tag}")
    else:
        lines.append(f"Opponent: {opponent_name} [type unknown — read screenshot]{status_tag}")

    foe_asleep = "asleep" in (opponent_status or "").lower()
    lines.append("Your moves: " + annotate_moves(move_names, opponent_name, pp_list, opp_statused, disabled_slot,
                                                 disabled_turns, wild, foe_asleep, user_level, foe_level, hidden_power, attacker_types,
                                                 foe_ability))
    if pp_list is not None and move_names and not any(
            n and idx < len(pp_list) and pp_list[idx] > 0 for idx, n in enumerate(move_names)):
        lines.append("No usable move left (all out of PP or Disabled): call use_move('Struggle') — it is "
                     "automatic — or switch_pokemon to a Pokémon that still has moves.")

    if pp_list is not None and move_names:
        usable_attack = any(
            n and n not in STATUS_MOVES and n not in SUICIDE_MOVES and MOVE_POWER.get(n, 1) > 0
            and idx < len(pp_list) and pp_list[idx] > 0 and idx != disabled_slot
            for idx, n in enumerate(move_names))
        if any(n in SUICIDE_MOVES and idx < len(pp_list) and pp_list[idx] > 0
               for idx, n in enumerate(move_names)):
            lines.append("⚠ Self-Destruct/Explosion FAINT YOUR OWN Pokémon (no XP, it must be revived) — never use "
                         "one while another attack can hurt the foe; the 'Best move' line never suggests them.")
        has_pp = any(n and idx < len(pp_list) and pp_list[idx] > 0 for idx, n in enumerate(move_names))
        if has_pp and not usable_attack:
            lines.append("⚠ NO ATTACKING MOVE WITH PP — status moves deal no damage and repeating one never "
                         "wins. " + (backup_hint or "switch_pokemon to a teammate that can attack, "
                                     "flee_battle() if wild, and heal() afterwards (restores PP)."))
        elif usable_attack and pp_list and sum(
                pp_list[i] for i, n in enumerate(move_names)
                if n and n not in STATUS_MOVES and i < len(pp_list) and i != disabled_slot) <= 3:
            lines.append("⚠ Attack PP almost gone — heal() soon (a Pokémon Center restores PP).")

    if opp_types:
        # Suggest the best *damaging* move, ranked by expected damage per turn
        # (knowledge.move_semantics.move_score: power × accuracy × STAB × type effectiveness, with moves that
        # can't work right now — Dream Eater on an awake foe, one-hit KOs, counters — at zero). Skip 0-PP moves and
        # known status (non-damaging) moves so e.g. Growl is never proposed, and
        # so a strong neutral move can outrank a weak super-effective one.
        from knowledge.move_semantics import ability_blocks, hit_chance, move_score
        scored = []
        for idx, name in enumerate(move_names):
            if not name or name in STATUS_MOVES or name in SUICIDE_MOVES:
                continue
            if pp_list and idx < len(pp_list) and pp_list[idx] == 0:
                continue  # can't use — no PP
            if idx == disabled_slot:
                continue
            mt = hidden_power[0] if (name == "Hidden Power" and hidden_power) else MOVE_TYPE.get(name)
            if mt:
                eff = 0.0 if ability_blocks(mt, foe_ability) else effectiveness_vs(mt, opp_types)
                score = 0.0 if eff == 0 else move_score(name, attacker_types, opp_types, user_level=user_level, foe_level=foe_level,
                                   foe_asleep=foe_asleep, user_hp_frac=user_hp_frac, foe_hp=foe_hp,
                                   hidden_power=hidden_power, acc_stage=acc_stage)
                if score > 0 or eff == 0:          # an immune move stays in the list so the all-immune warning fires
                    scored.append((score, eff, name))
        best_move = None
        if scored and not catching:               # catching: a "best" (hardest-hitting) move is the wrong advice
            scored.sort(reverse=True)
            _score, best_eff, best_move = scored[0]
            from knowledge.move_semantics import gets_stab
            stab_note = " + STAB" if gets_stab(best_move, attacker_types, hidden_power) else ""
            hit_note = f", about {hit_chance(best_move, acc_stage):.0%} to hit now" if acc_stage < 0 else ""
            if best_eff >= 2:
                lines.append(f"Best move: {best_move} (×{best_eff:.0f} super effective{stab_note}{hit_note})")
            elif best_eff == 1:
                lines.append(f"Best move: {best_move} (no super effective option{stab_note}{hit_note})")
            elif best_eff == 0:
                lines.append("WARNING: all damaging moves immune to opponent — consider switching")
        elif pp_list and all(p == 0 for p in pp_list if p is not None):
            lines.append("WARNING: all moves have 0 PP — Struggle will be used automatically")
        # If the opponent is ALREADY statused, a second status move is wasted —
        # steer hard to a damaging attack (the agent looped Sleep Powder for turns).
        if opp_statused:
            steer = f" — attack with {best_move}" if best_move else ""
            lines.append(
                f"NOTE: opponent is already {opponent_status.upper()} — do NOT use a "
                f"status move (Sleep Powder, Poison Powder, Thunder Wave, etc.); it "
                f"will FAIL. Use a DAMAGING move{steer}.")

    if player_hp_pct < 0.30:
        lines.append(f"WARNING: HP at {player_hp_pct:.0%} — consider healing (Start > Bag) or using a Potion")

    return " | ".join(lines)


_BATTLE_SKILLS = ("use_move", "catch", "flee_battle", "switch_pokemon", "use_item")


def battle_idle_nudge(action_history: list[str], best_move: str | None, limit: int = 3) -> str:
    """A warning when the model has spent the last `limit` decisions IN battle pressing buttons /
    waiting / reading state instead of calling a battle skill (the gym-trainer stall: ~20 calls
    of press A and wait_frames between two use_moves). '' when it is acting normally. Pure."""
    if len(action_history) < limit:
        return ""
    recent = action_history[-limit:]
    if any(sk in entry for entry in recent for sk in _BATTLE_SKILLS):
        return ""
    move = f"use_move('{best_move}')" if best_move else "use_move(<move>)"
    return (f"⚠ IDLE IN BATTLE: your last {limit} actions were buttons/waits, not a battle skill. "
            f"Battle text advances by itself — call {move} now (or catch / flee_battle / "
            f"switch_pokemon). Do not press A or wait_frames.")


def xp_share_hint(party, active_species: int, foe_level: int = 0, grind_target: int = 0, active_i: int | None = None) -> str:
    """One line for model-driven battles: how to get XP into a lagging teammate. Gen III splits a kill's XP
    between every Pokémon that was on the field while the foe was out, so a weak mon that STARTS the fight and is
    switched out on turn one still shares the XP — without taking a hit. '' when the team is balanced.

    `grind_target` > 0 means a grind(<level>) session is live: its goal is the BEST Pokémon at that level, so the line says to feed
    the ace instead of pointing at the laggard. Both at once sent a watched run's model back and forth for 6,000 s (Zubat L8→L18,
    the ace L17→L19, grind(20) never finished, Zubat fainted 12 times as the lead)."""
    from knowledge.party import ace_index, lagging_mons, pick_finisher
    if grind_target > 0:
        ace = ace_index(party)
        if ace is None or party[ace].level >= grind_target:
            return ""
        best = party[ace]
        if (ace == active_i if active_i is not None else best.species_id == active_species):
            return (f"GRIND: grind({grind_target}) is raising {best.species_name} (L{best.level}, your best) — keep it fighting; "
                    "a weaker lead takes the XP away from the goal.")
        return (f"GRIND: grind({grind_target}) is raising {best.species_name} (L{best.level}, your best) — switch_pokemon('{best.species_name}') "
                "so it earns this fight's XP.")
    lag = [(i, p) for i, p in lagging_mons(party) if can_battle(p) and p.max_hp]
    if not lag:
        return ""
    top = max(p.level for p in party)
    idx = active_i if active_i is not None else next((i for i, p in enumerate(party) if p.species_id == active_species), None)
    if idx is not None and any(i == idx for i, _ in lag):
        fin = pick_finisher(party, idx, foe_level)
        if fin is None:
            return ""
        weak, strong = party[idx], party[fin]
        return (f"XP SHARE: {weak.species_name} (L{weak.level}) trails the team (top L{top}) — "
                f"switch_pokemon('{strong.species_name}') on THIS turn: {weak.species_name} still shares the XP "
                f"and is not hit. Do NOT switch it back in.")
    low = lag[0][1]
    return (f"XP SHARE: {low.species_name} L{low.level} trails the team (top L{top}). Next fight lead with it "
            f"(reorder_party('{low.species_name}') before walking) and switch to a strong teammate on turn 1 — "
            "both gain XP. Trainer battles pay 1.5×.")


def _next_foe_note(party, me, next_foe) -> str:
    """' NEXT FOE: …' — WHO the trainer has already chosen to send out (the box says only 'is about to use <it>'), its types and moves, how each of our healthy
    Pokémon fares against it and, when the one out is badly placed, the better switch-in. '' when the choice could not be read. Pure."""
    if next_foe is None or not getattr(next_foe, "species_name", ""):
        return ""
    from knowledge.matchup import Foe, better_matchup, roster
    foe = Foe(name=next_foe.species_name, level=next_foe.level, hp=next_foe.current_hp, max_hp=next_foe.max_hp,
              moves=tuple(m for m in next_foe.move_names if m), ability=getattr(next_foe, "ability", 0))
    types = "/".join(_type_label(t) for t in foe.types)
    knows = f"; knows {', '.join(foe.moves)}" if foe.moves else ""
    out = f" NEXT FOE: the trainer has already chosen {foe.name.title()} (L{foe.level}{f', {types}' if types else ''}{knows})."
    at = next((i for i, p in enumerate(party) if p is me), None)
    line = roster(party, me.species_id, foe=foe, active_i=at)
    if line:
        out += " " + line + "."
    better = better_matchup(party, me.species_id, foe=foe, active_i=at)
    return out + (" " + better if better else "")


def shift_switch_offer(party, active_idx: int, foes_left: int, foe_level: int = 0, next_foe=None) -> str:
    """The text for the trainer's 'Will you change POKéMON?' box (Battle Style SHIFT): a switch now is FREE (no turn lost). Names the lagging
    teammate worth sending in, or says to stay. '' when there is nobody healthy to switch to. Pure."""
    from knowledge.party import lagging_mons
    if not 0 <= active_idx < len(party):
        return ""
    fit = [(i, p) for i, p in enumerate(party) if i != active_idx and p.max_hp and can_battle(p)]
    if not fit:
        return ""
    head = (f"FREE SWITCH: the trainer is about to send out its next Pokémon"
            f"{f' ({foes_left} left)' if foes_left > 0 else ''} and the game asks if you want to change yours — a switch now costs NO turn.")
    me = party[active_idx]
    head += _next_foe_note(party, me, next_foe)
    trail = [(i, p) for i, p in lagging_mons(party) if i != active_idx and p.current_hp / p.max_hp >= 0.6]
    top = max(p.level for p in party)
    if trail and me.level >= top - 7:
        i, weak = max(trail, key=lambda ip: ip[1].level)             # the strongest of the laggards: the likeliest to survive
        nm = weak.nickname or weak.species_name
        return (f"{head} {me.nickname or me.species_name} (L{me.level}) is your top level (L{top}) and keeps taking the XP while {nm} (L{weak.level}) "
                f"trails — switch_pokemon('{nm}') to send it in (it takes the next fight; once it has shared the XP you can switch the ace back in), "
                f"or use_move(...) to keep {me.nickname or me.species_name} in.")
    return (f"{head} Optional: switch_pokemon('<name>') for a better type matchup or to rest a hurt Pokémon; otherwise just use_move(...) "
            f"to keep {me.nickname or me.species_name} in.")


def sure_hit_line(move_names, pp, party, active_i: int | None, foe_types: tuple = (), foe_ability: int = 0) -> str:
    """'Never misses: Swift (yours); Shock Wave (Zapper(Raichu)).' — the attacks with PP that skip the accuracy roll and can hurt this foe, the active Pokémon's first, then the living
    teammates'. '' when nobody has one. For a foe whose evasion has gone up (or our accuracy down)."""
    from knowledge.matchup import label
    from knowledge.move_semantics import ability_blocks, never_misses

    def sure(names, left) -> list[str]:
        out = []
        for n, q in zip(names or [], left or []):
            mt = MOVE_TYPE.get(n)
            if n and q > 0 and never_misses(n) and not ability_blocks(mt, foe_ability) and (not foe_types or effectiveness_vs(mt, tuple(foe_types)) > 0):
                out.append(n)
        return out
    bits = [f"{', '.join(own)} (yours)"] if (own := sure(move_names, pp)) else []
    bits += [f"{', '.join(m)} ({label(p)}, slot {i + 1})" for i, p in enumerate(party) if i != active_i and can_battle(p) and (m := sure(p.move_names, p.pp))]
    return ("Never misses: " + "; ".join(bits) + ".") if bits else ""


def no_damage_note(move: str, foe_name: str, acc_stage: int = 0, immune: bool = False, sure_hits: str = "") -> str:
    """What use_move says when the attack went off and the foe's HP did not move (a run used Strength on an evasive Muk again and again: every reply just read "Used Strength")."""
    from knowledge.move_semantics import hit_chance
    if immune:
        return f" It did NO damage: {move} has no effect on {foe_name}."
    out = f" It did NO damage: {move} missed, was blocked or failed."
    if acc_stage < 0:
        out += (f" Accuracy / evasion changes leave {move} about {hit_chance(move, acc_stage):.0%} to hit {foe_name} now."
                + (f" {sure_hits}" if sure_hits else ""))
    return out


def stat_stage_line(mine: dict[str, int], foe: dict[str, int]) -> str:
    """'Stat changes — yours: accuracy -3; foe: Attack +2. …' from two {stat: stage} dicts, '' when nothing has moved."""
    def side(d: dict[str, int]) -> str:
        return ", ".join(f"{k} {v:+d}" for k, v in d.items())
    parts = ([f"yours: {side(mine)}"] if mine else []) + ([f"foe: {side(foe)}"] if foe else [])
    if not parts:
        return ""
    line = "Stat changes (-6 to +6) — " + "; ".join(parts) + "."
    if any(v < 0 for v in mine.values()):
        line += " Switching out clears the drops on your Pokémon."
    return line


def trainer_intro(class_name: str, name: str, standing: int = 0, team_size: int = 0) -> str:
    """One line naming who the battle is against: a Gym Leader, an Elite Four member, the rival, the Champion or a route trainer.
    `class_name` / `name` are the game's own (upper-case) strings; the rival's and the Champion's table name is a placeholder, so it is not used."""
    from knowledge.leafgreen_data import GYMS
    cls, who = (class_name or "").upper().strip(), (name or "").title().strip()
    order = ("Lorelei", "Bruno", "Agatha", "Lance", "the Champion")
    if cls == "LEADER":
        gym = next((g for g in GYMS if g["leader"].upper() == (name or "").upper().strip()), None)
        line = f"You are battling GYM LEADER {who}" + (f" of {gym['city']} ({gym['type']}-type gym, {gym['badge']})" if gym else "") + "."
    elif cls == "ELITE FOUR":
        later = order[order.index(who) + 1:] if who in order else ()
        line = f"You are battling ELITE FOUR {who}." + (f" Still to come after this: {', '.join(later)}." if later else "")
        line += " No Pokémon Center until the League is over — your Revives and Full Restores have to last."
    elif cls == "CHAMPION":
        line = "You are battling the CHAMPION — your rival. This is the last battle of the League."
    elif cls == "RIVAL":
        line = "You are battling your RIVAL."
    elif cls == "BOSS":
        line = f"You are battling {who}, the boss of Team Rocket."
    else:
        title = f"{cls.title()} {who}".strip()
        if not title:
            return ""
        line = f"You are battling {title}."
    if team_size:
        line += f" Their team: {standing} of {team_size} Pokémon still standing."
    return line
