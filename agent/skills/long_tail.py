"""The completionist long tail: quest('roamer'), quest('selphy') and quest('trainer_card').

* The roaming beast (src/roamer.c): once the Network Machine is linked one of Raikou / Entei / Suicune (by starter) wanders Kanto's routes. Walking inside a map never moves it; crossing into a
  connected map moves it to a neighbouring route, and going through a DOOR (or flying) puts it on a random route. So the hunt stands where a door and tall grass are a few tiles apart (Route 6's
  Underground Path), goes in and out until the beast is on that route, then walks the grass until it shows — the battle is the model's (it flees on its first turn).
* Selphy (Five Island, Resort Gorgeous): she asks for a Pokémon you have SEEN; the request is kept until it is shown or 250 steps pass, so the script walks a request away until she asks for one
  that is in the party, then shows it.
* The photo printer (Celadon Game Corner): ¥50 prints the party onto the Trainer Card."""
from game.constants import Addr
from game.state import GameContext
from knowledge.map_graph import MAP_WARPS
from knowledge.one_shot import ROAMERS
from knowledge.places import place_name

FLAG_NETWORK_MACHINE = 0x844
ROAMER_HOME, ROAMER_HOME_NAME, ROAMER_DOOR = (3, 24), "Route 6", (19, 13)     # the Underground Path's door, with the grass three tiles below it
DOOR_TRIPS = 120                   # the beast picks one of 24 other routes per door: ~24 trips on average
GRASS_STEPS = 600

# found in the Lost Cave (set for good) / not yet inside her house. NOT 0x094, her sprite at the resort: walking home hides it, so it reads set both before the rescue and after.
FLAG_SELPHY_FOUND, FLAG_SELPHY_NOT_HOME = 0x093, 0x095
RESORT_GORGEOUS, SELPHY_HOUSE, SELPHY_TILE = (3, 54), (39, 0), (4, 4)
LOST_CAVE_ROOM = (2, 22)                  # Lost Cave Room 10
VAR_SELPHY_MON, VAR_SELPHY_REWARD = 0x4036, 0x403B
SELPHY_ROUNDS = 6                  # requests walked away per call (~250 steps, one to two minutes of game time each)

_STEPS = (("Down", (0, 1)), ("Up", (0, -1)), ("Left", (-1, 0)), ("Right", (1, 0)))

GAME_CORNER, PRINTER_STAND = (10, 14), (16, 13)
VAR_PHOTO_ICON, PHOTO_FEE = 0x4043, 50


class LongTailMixin:
    # ── the roaming beast ───────────────────────────────────────────────────
    def _roamer_quest(self) -> str:
        call = "quest('roamer')"
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "You're in a battle — finish it first (a ROAMING beast: throw your best ball as your first action)."
        if not self.reader.read_flag(FLAG_NETWORK_MACHINE):
            return "No beast is roaming yet: one is let loose when the Network Machine is linked (quest('network_machine'), after the Sevii chain)."
        roamer = self.reader.read_roamer()
        if not roamer or not roamer["active"]:
            species = (roamer or {}).get("species")
            if species and self.reader.read_dex_owned_national(species):
                return f"You already caught {ROAMERS.get(species, 'the roaming beast')}."
            return "The roaming beast is gone for good (it fainted, or a Roar sent it away)."
        name = ROAMERS.get(roamer["species"], "the roaming beast")
        self._wear_off_repel()                          # a Repel hides the beast from any lead above its level
        if (msg := self._ball_gate(name)):
            return msg
        if (msg := self._go_to_map_tuple(ROAMER_HOME, ROAMER_HOME_NAME, call)):
            return msg
        for _ in range(DOOR_TRIPS):
            if tuple(self.reader.read_roamer()["map"]) == ROAMER_HOME:
                if (msg := self._roamer_grass(call)):
                    return msg
                continue
            if (msg := self._roamer_door_trip(call)):
                return msg
        return f"{name} hasn't come by yet after {DOOR_TRIPS} trips through the door — call {call} again to keep waiting."

    def _roamer_door_trip(self, call: str) -> str | None:
        """Into the Underground Path's entrance and out again: each of the two warps puts the beast on a random route."""
        if tuple(self.reader.read_current_map()) == ROAMER_HOME:
            self._walk_to(*ROAMER_DOOR)
            if (msg := self._long_tail_battle(call)):
                return msg
        inside = tuple(self.reader.read_current_map())
        if inside == ROAMER_HOME:
            return None                                  # cut short on the way (a battle that was run from): try again
        doormat = sorted((x, y) for x, y, dest in MAP_WARPS.get(inside, []) if tuple(dest[:2]) == ROAMER_HOME)
        out = doormat[len(doormat) // 2] if doormat else None          # a three-tile doormat: only the middle tile is sure to leave
        if out is None:
            return f"Ended up in {place_name(inside)} instead — go_to('{ROAMER_HOME_NAME}') and call {call} again."
        self._walk_to(*out)
        return None

    def _roamer_grass(self, call: str) -> str | None:
        """The beast is on this route: pace the grass until something shows. Walking inside the map never moves it."""
        for _ in range(GRASS_STEPS):
            if (msg := self._long_tail_battle(call)):
                return msg
            if tuple(self.reader.read_current_map()) != ROAMER_HOME:
                return None
            if tuple(self.reader.read_roamer()["map"]) != ROAMER_HOME:
                return None
            if self.tilemap.is_tall_grass(*self.reader.read_player_pos()):
                self._pace()
            else:
                grass = self._nearest_grass()
                if grass is None:
                    return f"No grass is reachable here — walk back to Route 6's grass and call {call} again."
                self._walk_to(*grass)
        return None

    def _long_tail_battle(self, call: str) -> str | None:
        """A battle met on the way: hand the beast (or a trainer, a shiny, a protected catch) to the model; run from the rest."""
        for _ in range(12):
            if self.reader.detect_context() != GameContext.TRANSITIONING:
                break
            self.mgba.tick(20)
        if self.reader.detect_context() != GameContext.IN_BATTLE:
            return None
        if self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER or self._wild_shiny() or self._protected_wild():
            if not self._wild_roamer():
                return self._quest_battle(call, "a battle")
            found = self._quest_battle(call, "the roaming beast")
            return found and ("THE ROAMING BEAST APPEARED — it flees at the end of its first turn, so throw your best ball FIRST (catch(ball='Master Ball') if you have it); never knock it out, "
                              "never use Roar or Whirlwind. " + found)
        fled = self._flee_battle()
        if fled.startswith(self.FLEE_FAINTED):
            return f"Tried to run from a wild battle on the way. {fled} When it is over, call {call} again."
        return self._quest_battle(call, "a wild battle")          # None once the escape worked

    # ── Selphy ──────────────────────────────────────────────────────────────
    def _selphy_quest(self) -> str:
        call = "quest('selphy')"
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "You're in a battle — finish it first."
        if self.reader.read_var(VAR_SELPHY_REWARD) and not self.reader.read_var(VAR_SELPHY_MON):
            return "You already brought Selphy a Pokémon she asked for."
        if not self.reader.read_flag(FLAG_SELPHY_FOUND):                       # lost at the far end of Five Island's Lost Cave: walking in starts her scene, and a battle
            if (msg := self._sv_at(LOST_CAVE_ROOM, call, "Selphy's rescue")):
                return msg
            if (msg := self._sv_settle(call, "Selphy's rescue")):
                return msg
            if not self.reader.read_flag(FLAG_SELPHY_FOUND):
                return f"Selphy's scene didn't finish — call {call} again."
        if self.reader.read_flag(FLAG_SELPHY_NOT_HOME):                        # she walks home the next time you step onto the Resort Gorgeous map
            if (msg := self._go_to_map_tuple(RESORT_GORGEOUS, "Resort Gorgeous", call)):
                return msg
            self._advance_dialog()
        if (msg := self._go_to_map_tuple(SELPHY_HOUSE, f"map:{SELPHY_HOUSE[0]},{SELPHY_HOUSE[1]}", call)):
            return msg
        for _ in range(SELPHY_ROUNDS):
            wanted = self.reader.read_var(VAR_SELPHY_MON)
            if wanted in (0, 0xFFFF):
                if not self._talk_selphy():
                    return "Couldn't talk to Selphy — walk_to the tile below her, face up and press A."
                wanted = self.reader.read_var(VAR_SELPHY_MON)
            if wanted in {p.species_id for p in self.reader.read_party()}:
                if not self._talk_selphy():
                    return "Couldn't talk to Selphy — walk_to the tile below her, face up and press A."
                if not self.reader.read_var(VAR_SELPHY_MON) and self.reader.read_var(VAR_SELPHY_REWARD):
                    return "Showed Selphy the Pokémon she asked for and took her present."
                return f"Selphy didn't take it — call {call} again."
            if not self._walk_off_request():
                return f"Couldn't pace in Selphy's house — call {call} again."
        return (f"Selphy hasn't asked for anything in your party yet ({SELPHY_ROUNDS} requests). She only asks for Pokémon you've seen: a wider party "
                f"(different species) raises the odds — call {call} again.")

    def _talk_selphy(self) -> bool:
        """Face her and talk until the dialogue (and the butler's present) is over."""
        if not self._approach_adjacent(*SELPHY_TILE):
            return False
        px, py = self.reader.read_player_pos()
        if (face := self._facing_dir(px, py, *SELPHY_TILE)):
            self.mgba.tap(face)
            self.mgba.tick(10)
        self.mgba.tap("A")
        self.mgba.tick(30)
        self._advance_to_control(tries=40)
        return True

    def _walk_off_request(self) -> bool:
        """Pace until her request has expired (250 steps): the next talk samples a new one."""
        for _ in range(400):
            if self.reader.read_var(VAR_SELPHY_MON) in (0, 0xFFFF):
                return True
            self._pace()
        return False

    def _pace(self) -> None:
        """One wander step of a loop that paces on purpose: a step that moved counts as progress to the watchdog. A short press that changes direction only turns the player, so
        after facing someone (indoors, no running) every direction of _wander_step can turn without walking: then press each one twice."""
        before = tuple(self.reader.read_player_pos())
        self._wander_step()
        if tuple(self.reader.read_player_pos()) == before:
            warps = self._warp_tiles()
            for button, (dx, dy) in _STEPS:
                if (before[0] + dx, before[1] + dy) in warps:
                    continue
                for _ in range(2):                   # turn, then walk
                    if self.reader.detect_context() == GameContext.OVERWORLD and tuple(self.reader.read_player_pos()) == before:
                        self.mgba.tap(button)
                if tuple(self.reader.read_player_pos()) != before:
                    self._wander_dir = button
                    break
        if tuple(self.reader.read_player_pos()) != before:
            self._paced += 1

    # ── the photo printer ───────────────────────────────────────────────────
    def _trainer_card_quest(self) -> str:
        call = "quest('trainer_card')"
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "You're in a battle — finish it first."
        if self.reader.read_var(VAR_PHOTO_ICON):
            return "Your party is already printed on your Trainer Card."
        if self.reader.read_money() < PHOTO_FEE:
            return f"The printer costs ¥{PHOTO_FEE}."
        if (msg := self._go_to_map_tuple(GAME_CORNER, f"map:{GAME_CORNER[0]},{GAME_CORNER[1]}", call)):
            return msg
        self._walk_to(*PRINTER_STAND)
        if tuple(self.reader.read_player_pos()) != PRINTER_STAND:
            return f"Couldn't reach the printer — walk_to {PRINTER_STAND}, face right and press A."
        self.mgba.tap("Right")
        self.mgba.tick(10)
        for _ in range(30):                              # YES and the first print style are the defaults: A takes both
            if self.reader.read_var(VAR_PHOTO_ICON):
                break
            self.mgba.tap("A")
            self.mgba.tick(40)
        if not self.reader.read_var(VAR_PHOTO_ICON):
            self._close_menus()
            return f"The photo didn't print — call {call} again."
        self._close_menus()
        return f"Printed your party onto your Trainer Card (¥{PHOTO_FEE})."
