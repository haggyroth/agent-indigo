"""One resolver for 'which Pokémon?' (pure)."""
from types import SimpleNamespace as P

from knowledge.targets import resolve_mon

PARTY = [P(species_name="Bulbasaur", nickname="Bulby"), P(species_name="Pidgey", nickname=""),
         P(species_name="Rattata", nickname=""), P(species_name="Pidgey", nickname="Zippy"), P(species_name="Raticate", nickname="")]


def test_slot_numbers_are_one_based_and_checked():
    assert resolve_mon("1", PARTY).index == 0 and resolve_mon(5, PARTY).index == 4
    for bad in ("0", "6"):
        r = resolve_mon(bad, PARTY)
        assert r.index is None and "no slot" in r.error


def test_species_and_nicknames_both_work_case_insensitively():
    assert resolve_mon("bulbasaur", PARTY).index == 0 and resolve_mon("BULBY", PARTY).index == 0
    assert resolve_mon("zippy", PARTY).index == 3


def test_two_of_a_species_is_ambiguous_until_named_by_slot_or_nickname():
    r = resolve_mon("Pidgey", PARTY)
    assert r.index is None and "slots 2, 4" in r.error and "slot number" in r.error
    assert resolve_mon("Zippy", PARTY).index == 3 and resolve_mon("2", PARTY).index == 1


def test_partial_matches_must_be_unique_too():
    assert resolve_mon("bulba", PARTY).index == 0
    r = resolve_mon("rat", PARTY)                                  # Rattata and Raticate
    assert r.index is None and "slots 3, 5" in r.error
    assert "Couldn't find" in resolve_mon("Charmander", PARTY).error and "Which Pokémon" in resolve_mon("", PARTY).error


def test_punctuation_and_spaces_are_not_part_of_a_name():
    """'nidoran f', 'farfetchd', 'mrmime' used to fail for Nidoran-F / Farfetch'd / Mr. Mime (every other spelling worked)."""
    party = [P(species_name="Nidoran-F", nickname=""), P(species_name="Farfetch'd", nickname=""), P(species_name="Mr. Mime", nickname=""), P(species_name="Pidgey", nickname="Bird")]
    for ref, slot in [("nidoran f", 0), ("nidoranf", 0), ("farfetchd", 1), ("farfetch'd", 1), ("mr mime", 2), ("mrmime", 2), ("MR. MIME", 2), ("bird", 3)]:
        assert resolve_mon(ref, party).index == slot, ref
    assert resolve_mon("nidoran", party).index == 0 and resolve_mon("zubat", party).index is None


def test_two_names_that_differ_only_by_punctuation_are_still_ambiguous():
    party = [P(species_name="Nidoran-F", nickname=""), P(species_name="Nidoran-M", nickname="")]
    pick = resolve_mon("nidoran", party)
    assert pick.index is None and "slots 1, 2" in pick.error
