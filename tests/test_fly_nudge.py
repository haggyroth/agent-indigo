"""The FLY line: HM02 is a free gift, and the model is told so (and how to use it) until a Pokémon knows Fly."""
from knowledge.flight import fly_nudge


def test_no_line_before_the_thunder_badge_or_once_someone_knows_fly():
    assert fly_nudge(False, False, None, ["Pidgeotto"], True) == ""
    assert fly_nudge(True, True, "Pidgeotto", ["Pidgeotto"], True) == ""


def test_without_hm02_it_says_get_it_first_and_where():
    line = fly_nudge(True, False, None, ["Pidgeotto"], True)
    assert "quest('fly') FIRST" in line and "Route 16 house" in line and "fly_to" in line and "quest('cut')" not in line
    assert "quest('cut')" in fly_nudge(True, False, None, [], False)


def test_with_hm02_but_no_knower_it_says_teach_it_and_to_whom():
    line = fly_nudge(True, True, None, ["Pidgeotto", "Pidgeotto"], True)
    assert "teach_move('Fly')" in line and "Pidgeotto can learn it" in line
    assert "nobody in the party can learn it" in fly_nudge(True, True, None, [], True)
