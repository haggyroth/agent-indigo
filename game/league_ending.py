"""What the game does by itself after the Champion falls, played out: the Hall of Fame → the credits → a soft reset → the title screen → Continue → the quest-log recap → Oak in Pallet Town.

Nothing in it is a decision, and nearly all of it lies to the other readers, so no skill and no model turn may see it (a watched run won the League and then booked the win as loss #10):
  • the credits have their own callback and read as IN_MENU, on a tour of maps the player is not on (a false "new town: Pallet Town");
  • the soft reset clears RAM for a moment (no party, every flag off);
  • the recap replays the League's rooms on the FIELD callback — Bruno's room reads as OVERWORLD, with the game-clear flag off — and then puts the player in Pallet Town,
    which to quest('elite_four') looked exactly like a whiteout."""
from game.constants import Addr
from game.state import GameContext

HALL_OF_FAME_MAP = (1, 80)          # also what the map reads at the title screen after the credits: the Hall of Fame's own save is loaded
MAX_FRAMES = 150_000                # the whole sequence is well under half of this
MAX_BOOT_FRAMES = 3_600             # how long to wait for the save to load after the reset (it takes about 200): past this there is no save to Continue from
CALM_AFTER_RECAP = 10               # consecutive free-field reads that end it …
CALM_WITHOUT_RECAP = 80             # … and the much longer wait while no recap has been seen (the warp between the Hall of Fame and the credits crosses the field callback)


def booting(reader) -> bool:
    """No map and no party: the frames right after the soft reset, before the save is loaded. A new game looks the same, so this alone never means the ending is on;
    the caller has to know that it was (LeagueMixin keeps that in the journal, which is saved beside every checkpoint)."""
    try:
        return tuple(reader.read_current_map()) == (0, 0) and not reader.read_party_fresh()
    except Exception:
        return False


def ending_live(mgba, reader) -> bool:
    """True in the Hall of Fame, during the credits, at the title screen that follows them, and during a quest-log recap. (The few frames of boot right after the soft reset
    are not recognised here: see booting().)"""
    try:
        if mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.CB2_CREDITS:
            return True
        if mgba.read8(Addr.QUEST_LOG_STATE) in Addr.QUEST_LOG_PLAYBACK:
            return True
        return tuple(reader.read_current_map()) == HALL_OF_FAME_MAP
    except Exception:
        return False


def play_out(mgba, reader, max_frames: int = MAX_FRAMES) -> bool:
    """Run the sequence to its end, pressing only what each screen needs. True once the player is free in the field; False if it never got there."""
    frames, calm, recap_seen, boot = 0, 0, False, 0

    def run(n: int, button: str = "") -> None:
        nonlocal frames
        if button:
            mgba.tap(button)
            frames += 16
        mgba.run_frames(n)
        frames += n

    while frames < max_frames:
        boot = boot + 76 if booting(reader) else 0
        if boot > MAX_BOOT_FRAMES:
            return False
        cb2 = mgba.read32(Addr.GMAIN_CALLBACK2)
        if mgba.read8(Addr.QUEST_LOG_STATE) in Addr.QUEST_LOG_PLAYBACK:
            recap_seen, calm = True, 0
            run(20, "B")                                       # B ends the playback (A would only skip to its next scene)
        elif cb2 == Addr.CB2_CREDITS:
            calm = 0
            run(120)                                           # nothing to press: they end in the soft reset
        elif tuple(reader.read_current_map()) == HALL_OF_FAME_MAP:
            calm = 0
            run(30, "A")                                       # Oak's speech and the team's screens; after the reset: the title, then Continue
        elif cb2 == Addr.CB2_OVERWORLD:
            calm = calm + 1 if reader.detect_context() == GameContext.OVERWORLD else 0
            if calm >= (CALM_AFTER_RECAP if recap_seen else CALM_WITHOUT_RECAP):
                return True
            run(20, "B")                                       # Oak's welcome home in Pallet Town
        else:
            calm = 0
            run(60)                                            # booting, or between screens. No input: until the save is loaded an A could choose New Game
    return False
