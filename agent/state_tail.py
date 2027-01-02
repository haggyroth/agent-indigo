"""A one-line "where things stand" tail for terse tool results.

Between two tool rounds of one decision step the model sees only the tool's result string — the full observation arrives with the next step. `press_button`
("Pressed Up × 1"), `wait_frames` ("Waited 30 frames.") and friends say nothing about the screen, so a model that wants to know what happened spends a whole
LLM round on `read_game_state` (9% of all calls in the Dec 2026 run logs, 99% of them identical to the call before). The tail answers that question in the result
itself: the new context / map / position / HP when any of it changed since the model last heard, and "[unchanged]" when none did.
"""
from __future__ import annotations

from knowledge.league_rooms import LEAGUE_NEXT, LEAGUE_ROOM_MAPS

# Tools whose result text does not say what the screen looks like now. (Tools that already report their own outcome — go_to, walk_to, shop, heal, … — are left alone.)
TAIL_TOOLS = frozenset({"press_button", "wait_frames", "advance_dialog", "close_menus", "answer_prompt", "use_move", "switch_pokemon", "quest"})

UNCHANGED = "[unchanged]"


def _signature_and_text(reader) -> tuple[tuple, str]:
    s = reader.read_state()
    from knowledge.places import place_name
    where = place_name((s.map_bank, s.map_id))
    ctx = s.context.name
    party = list(s.party or [])
    lead = party[0] if party else None
    foe = None
    if ctx == "IN_BATTLE":
        from game.memory_reader import active_slot
        at = active_slot(reader, party)
        lead = party[at] if at is not None else lead       # after a switch party[0] is not the one fighting
        foe = reader.read_enemy_lead()
    parts = [ctx, f"{where} ({s.player_x},{s.player_y})"]
    sig: tuple = (ctx, s.map_bank, s.map_id, s.player_x, s.player_y)
    if lead:
        hp = "fainted" if lead.max_hp and not lead.current_hp else f"{lead.current_hp}/{lead.max_hp}"
        parts.append(f"{lead.species_name or '?'} {hp}")
        sig += (lead.species_id, lead.current_hp)
    if foe:
        from game.state import shown_name
        parts.append(f"foe {shown_name(foe) or '?'} {foe.current_hp}/{foe.max_hp}")
        sig += (foe.species_id, foe.current_hp)
    if ctx == "OVERWORLD" and (s.map_bank, s.map_id) in LEAGUE_ROOM_MAPS:
        parts.append(LEAGUE_NEXT)
    return sig, "[" + " · ".join(parts) + "]"


def foe_named(reader, text: str) -> bool:
    """Does a result that ended in a battle already say who the foe is ("A wild Zubat L8 (HP 25/25) appeared …")?"""
    try:
        from game.state import shown_name
        name = shown_name(reader.read_enemy_lead())
        return bool(name) and any(f"{w} {name}".lower() in text.lower() for w in ("wild", "foe"))
    except Exception:
        return False


def _against(reader) -> str:
    """' You are battling GYM LEADER Erika …' for a trainer battle that has just begun, '' for a wild one."""
    try:
        who = reader.read_trainer_opponent()
        if not who:
            return ""
        from knowledge.battle import trainer_intro
        team = reader.read_enemy_party()
        line = trainer_intro(who[1], who[2], sum(1 for m in team if m.current_hp > 0), len(team))
        return f" {line}" if line else ""
    except Exception:
        return ""


def state_tail(reader, last_sig, battle_began: bool = False) -> tuple[str, tuple | None]:
    """`(text, signature)` for a tool result: the state line when it differs from `last_sig`, UNCHANGED when it matches, "" when the state can't be read. When this call began a
    trainer battle, the trainer is named too.

    Never raises — a tail is a convenience and must not turn a finished tool call into a failure.
    """
    if reader is None:
        return "", last_sig
    try:
        sig, text = _signature_and_text(reader)
    except Exception:
        return "", last_sig
    if battle_began:
        return text + _against(reader), sig
    return (UNCHANGED if sig == last_sig else text), sig
