"""The one-off rewards the completionist target asks for that no story step hands over (pure data + logic; no I/O): quest('<key>') fetches each (agent/skills/gifts.py).

Maps, tiles, flags and vars are the decomp's (data/maps/*, include/constants/flags.h, vars.h)."""
from typing import NamedTuple

FLAG_SYS_GOT_BERRY_POUCH, FLAG_SYS_NATIONAL_DEX, FLAG_GOT_COIN_CASE, FLAG_VISITED_ONE_ISLAND = 0x847, 0x840, 0x243, 0x89B
VAR_RIVALS_HOUSE = 0x4058          # 1: Daisy has the Town Map for you (you delivered the parcel); 2: you have it
VAR_ROUTE22 = 0x4054               # 1: the early rival waits on Route 22; 2 and up: fought, or gone for good
RIVAL_ROUTE22_FLAGS = (0x649, 0x64A, 0x64B)        # the early Route 22 rival's three trainer flags (one per starter)

# The thirsty girl: (item id, drink, price at the roof's vending machine, the flag of the TM she trades for it). The order is the machine's and her list's.
DRINKS = ((26, "Fresh Water", 200, 0x296), (27, "Soda Pop", 300, 0x295), (28, "Lemonade", 350, 0x294))
# The Game Corner's gift coins: (flag, the gambler's tile), and its twelve hidden piles.
GAMBLERS = ((0x26E, (4, 7)), (0x26F, (13, 7)), (0x270, (16, 10)))
HIDDEN_COIN_FLAGS = tuple(range(1051, 1063))


class Gift(NamedTuple):
    key: str
    achievement: int
    what: str                      # read in "Got …" / "You already have …"
    map: tuple                     # (bank, id)
    tile: tuple = ()               # the giver
    flags: tuple = ()              # every one set = collected
    var_done: tuple = ()           # or (var, minimum) = collected
    needs: tuple = ()              # ((("flag", n) | ("var", n, minimum), what to do about it), …)
    owned: int = 0                 # species that must be CAUGHT
    note: str = ""


GIFTS = (
    Gift("town_map", 541900, "the Town Map from Daisy", (4, 2), (5, 4), var_done=(VAR_RIVALS_HOUSE, 2),
         needs=((("var", VAR_RIVALS_HOUSE, 1), "Daisy (Gary's sister, Pallet Town) hands it over once Prof. Oak has given you the Pokédex."),)),
    Gift("route1_potion", 541901, "the free Potion from the Mart clerk on Route 1", (3, 19), (6, 28), flags=(0x230,)),
    Gift("everstone", 541920, "the Everstone from Oak's Aide on Route 10", (21, 0), (12, 5), flags=(0x2FA,), owned=20,
         note="give_item('Everstone', ...) stops a Pokémon evolving."),
    Gift("amulet_coin", 541941, "the Amulet Coin from Oak's Aide on Route 16", (25, 2), (10, 6), flags=(0x2FD,), owned=40,
         note="give_item('Amulet Coin', <a Pokémon that fights>) doubles trainers' prize money."),
    Gift("powder_jar", 541928, "the Powder Jar from the man in Cerulean", (7, 9), (7, 4), flags=(0x2BB,),
         needs=((("flag", FLAG_SYS_GOT_BERRY_POUCH), "He only gives it to someone with a Berry Pouch: pick up any Berry first (Berry Forest, or a hidden one)."),)),
    Gift("nugget", 541974, "the Nugget from the miner in Three Isle Path", (2, 34), (23, 2), flags=(0x2E2,),
         needs=((("flag", FLAG_SYS_NATIONAL_DEX), "He strikes gold only once you have the National Pokédex (quest('national_dex'))."),), note="shop(sell=True) sells a Nugget."),
    Gift("rock_smash", 541969, "HM06 Rock Smash from the man in the Ember Spa", (2, 57), (10, 5), flags=(0x2EF,),
         needs=((("flag", FLAG_VISITED_ONE_ISLAND), "The Ember Spa is on One Island: quest('sevii_one_island') first."),), note="teach_move('Rock Smash') to a Pokémon."),
    Gift("thirsty_girl", 541990, "the thirsty girl's three TMs (Celadon Dept. Store roof)", (10, 5), (5, 4), flags=tuple(d[3] for d in DRINKS),
         note="TM16 Light Screen, TM20 Safeguard and TM33 Reflect are in the TM Case."),
    Gift("gift_coins", 541923, "every gift and hidden coin in the Celadon Game Corner", (10, 14), flags=tuple(f for f, _t in GAMBLERS) + HIDDEN_COIN_FLAGS,
         needs=((("flag", FLAG_GOT_COIN_CASE), "The coins need the Coin Case (quest('coin_case'))."),)),
    Gift("vs_seeker", 541927, "the VS Seeker from the woman in Vermilion's Pokémon Center", (9, 1), (6, 4), flags=(0x292,), note="quest('rematch') uses it."),
)
BY_KEY = {g.key: g for g in GIFTS}
RIVAL = "rival_route22"
ALIASES = {"hm06": "rock_smash", "potion": "route1_potion", "route22_rival": RIVAL, "coins": "gift_coins", "drinks": "thirsty_girl"}
# achievement id -> the quest() that earns it, for the achievements view
QUEST_FOR = {**{g.achievement: g.key for g in GIFTS}, 34777: RIVAL, 34812: "selphy"}


def resolve(word: str) -> str:
    """The errand key `word` names ('' when none does)."""
    key = ALIASES.get(word, word)
    return key if key in BY_KEY or key == RIVAL else ""


def collected(g: Gift, flag, var) -> bool:
    """`flag(n)` -> bool and `var(n)` -> int read the game."""
    if g.var_done and var(g.var_done[0]) >= g.var_done[1]:
        return True
    return bool(g.flags) and all(flag(f) for f in g.flags)


def blocker(g: Gift, flag, var, owned: int) -> str:
    """Why it cannot be had yet ('' = go and get it)."""
    for need, why in g.needs:
        if not (flag(need[1]) if need[0] == "flag" else var(need[1]) >= need[2]):
            return why
    if g.owned > owned:
        return f"the Aide wants {g.owned} species CAUGHT and you have caught {owned} — catch {g.owned - owned} more."
    return ""
