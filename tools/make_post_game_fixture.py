"""Build the post-game eval start, saves/live/post_hof_played.ss1, from a state a REAL run saved at the Hall of Fame (e.g. logs/runs/<ts>/checkpoints/ckpt_*.ss1).

    python tools/make_post_game_fixture.py logs/runs/<ts>/checkpoints/ckpt_00101_TRANSITIONING.ss1

It plays through the credits, Continues into Pallet Town and saves there. A played state is used because hand-set flags make games that cannot exist: a fixture with the League beaten
but no Tea locks Saffron for good (after the Hall of Fame the Tea woman no longer gives it). The checks below refuse such a source."""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# flag -> what a finished game cannot be without
REQUIRED = {0x82C: "the Hall of Fame", 0x2A6: "the Tea (Saffron's gates)", 0x239: "HM03 Surf", 0x23A: "HM04 Strength", 0x89A: "a visit to Saffron", 0x897: "a visit to Fuchsia"}
OUT = ROOT / "saves" / "live" / "post_hof_played.ss1"


def missing(reader) -> list[str]:
    return [what for flag, what in REQUIRED.items() if not reader.read_flag(flag)]


def settle(m, reader, tries: int = 100) -> None:
    """Run frames, pressing nothing, until the field is back and nothing has moved for a while."""
    last, still = None, 0
    for _ in range(tries):
        m.tick(12)
        now = (reader.detect_context().name, tuple(reader.read_current_map()), tuple(reader.read_player_pos()))
        still = still + 1 if now == last else 0
        last = now
        if still >= 8 and now[0] == "OVERWORLD":
            return


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="a save state from a real run, at or after the Hall of Fame")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    import main as agent
    from game.mgba_core import NativeMGBAClient
    from game.memory_reader import LeafGreenReader
    m = NativeMGBAClient()
    r = LeafGreenReader(m, decrypt=True)
    try:
        if not m.load_state_file(args.source):
            print(f"could not load {args.source}")
            return 1
        m.tick(2)
        if (gone := missing(r)):
            print(f"not a finished game: {args.source} lacks {', '.join(gone)}")
            return 1
        if tuple(r.read_current_map()) != (3, 0):                # not in Pallet Town yet: the credits roll, the game soft-resets, Continue lands there
            for i in range(120):
                m.tick(240)
                if i % 6 == 0 and i < 60:
                    m.tap("A")                                   # Oak's speech
                if tuple(r.read_current_map()) == (0, 0) and not r.read_party():
                    break
            if not agent.drive_into_gameplay(m, r):
                print("never regained control after the credits")
                return 1
        # Gaining control presses a direction or two, and can leave a step through the front door half taken: a state saved then resumes indoors.
        settle(m, r)
        for _ in range(6):
            if tuple(r.read_current_map()) != (4, 0):
                break
            m.tap("Down")
            settle(m, r)
        here = tuple(r.read_current_map())
        if here != (3, 0) or r.detect_context().name != "OVERWORLD" or missing(r):
            print(f"ended on map {here}, not a finished game in Pallet Town")
            return 1
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        m.save_state_file(args.out)
        print(f"wrote {args.out}: {r.read_badges()[0]} badges, {r.read_pokedex()[0]} species caught, "
              f"party {[(p.species_name, p.level, list(p.move_names)) for p in r.read_party()]}")
        print(f"Fly flag {bool(r.read_flag(0x238))}; key items {r.read_key_items()}; money {r.read_money()}")
        return 0
    finally:
        m.close()


if __name__ == "__main__":
    sys.exit(main())
