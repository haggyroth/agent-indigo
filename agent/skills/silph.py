"""quest('silph_co'): Silph Co. in Saffron City — the Card Key, the Lapras, Giovanni and the Master Ball.

Eleven floors joined by stairs and teleport pads, with card-key doors. knowledge.silph_route solves the building as a search over (floor, tile)
(decomp data via tools/gen_silph.py); this driver executes its FIRST action (walk / unlock a door / take a stairs or pad), re-reads the real state
(which doors are open, who is in the way) and plans again, so a Rocket or a dropped input only costs a re-plan. Order:
  1. the Card Key — an item ball on 5F at (22,21) (key item 355; FLAG_HIDE_SILPH_CO_5F_CARD_KEY 0x192 once taken) — the doors need it;
  2. the Lapras — the worker at 7F (0,7) gives a level-25 one (FLAG_GOT_LAPRAS_FROM_SILPH 0x246); the rival's trigger tiles (2,4)/(2,5) sit beside him;
  3. Giovanni — stepping on 11F (5,15) or (6,15) starts the scene and the battle (FLAG_HIDE_SAFFRON_ROCKETS 0x3E is set when it ends);
  4. the President at 11F (9,9) gives the Master Ball (FLAG_GOT_MASTER_BALL_FROM_SILPH 0x250)."""
from agent.skills.newgame import nickname_by_model
from game.state import GameContext, can_battle
from knowledge import silph_route as route
from knowledge.silph_data import FLOORS

CARD_KEY_ITEM = 355
FLAG_GIOVANNI_DONE = 0x3E            # FLAG_HIDE_SAFFRON_ROCKETS, set at the end of the 11F scene
FLAG_LAPRAS, FLAG_MASTER_BALL = 0x246, 0x250
FLAG_RESCUED_FUJI = 0x23C            # the Saffron door guard falls asleep (stops blocking the door) once Fuji is rescued
GIOVANNI_TILES = route.GIOVANNI_TILES
TRAIN_LOW_HP = 0.45                  # training on the floors: below this the lead stops for a heal() instead of walking into the next Rocket
_STEP = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}


class SilphMixin:
    def _has_card_key(self) -> bool:
        return CARD_KEY_ITEM in self.reader.read_key_items()

    def _silph_open_flags(self) -> frozenset:
        return frozenset(flag for f in FLOORS.values() for flag, _t in f["doors"] if self.reader.read_flag(flag))

    def _silph_trainers_left(self, skip=()) -> list:
        """[(flag, floor, x, y)] of Silph Co.'s floor trainers not beaten yet (the Rocket grunts and scientists — not the rival or Giovanni, who are scripted scenes)."""
        from knowledge.area_sweeps import AREAS
        from knowledge.sweeps import gone_trainers
        skip = {*skip, *gone_trainers("Silph Co.", self.reader.read_flag)}               # they all leave when Giovanni falls
        return [(f, tuple(m), x, y) for f, m, x, y in AREAS["Silph Co."]["trainer_pos"] if f not in skip and not self.reader.read_flag(f)]

    def _silph_boss_tiles(self) -> dict:
        """{floor: tiles} of the boss triggers still live: the rival's on 7F (until the Lapras — he waits beside its worker) and Giovanni's on 11F."""
        out = {}
        if not self.reader.read_flag(FLAG_LAPRAS):
            out.update(route.RIVAL_TILES)
        if not self.reader.read_flag(FLAG_GIOVANNI_DONE):
            out.update(route.GIOVANNI_TILES)
        return out

    def _silph_goal(self, has_key: bool, train: bool = False, skip=()):
        """(stage name, {floor: goal tiles}) for what is still to do, or (None, None) when everything is done. `train`: the Card Key, then the floor trainers
        (every one at once — the plan walks to the nearest it can reach); never the rival or Giovanni."""
        if not has_key and not self.reader.read_flag(FLAG_MASTER_BALL):
            return "the Card Key", {route.SILPH_5F: {t for t, _f in route.beside(route.CARD_KEY_BALL)}}
        if train:
            tiles: dict = {}
            for _f, fl, x, y in self._silph_trainers_left(skip):
                tiles.setdefault(fl, set()).update(t for t, _b in route.beside((x, y)))
            return ("the floor trainers", tiles) if tiles else (None, None)
        if not self.reader.read_flag(FLAG_LAPRAS):
            return "the Lapras", {route.SILPH_7F: {t for t, _f in route.beside(route.LAPRAS_WORKER)}}
        if not self.reader.read_flag(FLAG_GIOVANNI_DONE):
            return "Giovanni", GIOVANNI_TILES
        if not self.reader.read_flag(FLAG_MASTER_BALL):
            return "the President", {route.SILPH_11F: {t for t, _f in route.beside(route.PRESIDENT)}}
        return None, None

    def _silph_talk(self, stand, face, done_flag, ask_nick: bool = False) -> bool:
        """Walk to `stand`, face `face`, press A and run the talk to its end. A nickname box is declined — or, with `ask_nick`, left open for the model (`_nick_pending`).
        True once `done_flag` is set."""
        self._in_puzzle = True
        try:
            for _ in range(3):
                self._walk_to(*stand)
                if tuple(self.reader.read_player_pos()) == tuple(stand):
                    break
        finally:
            self._in_puzzle = False
        if tuple(self.reader.read_player_pos()) != tuple(stand):
            return False
        self.mgba.tap(face)
        self.mgba.tick(8)
        self.mgba.tap("A")
        self.mgba.tick(30)
        from game.naming import NamingDriver
        nd = NamingDriver(self.mgba)
        for _ in range(40):
            if self.reader.read_flag(done_flag) and self.reader.detect_context() == GameContext.OVERWORLD:
                break
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                break
            if ask_nick and not self.reader.read_flag(done_flag) and nd.active():
                self._nick_pending = "keyboard"                  # a mashed A already said YES: the naming screen is up — the model types the name
                return False
            if self._menus.choice_live():
                if ask_nick and not self.reader.read_flag(done_flag):
                    self._nick_pending = "box"                   # 'Give it a nickname?' — the model's call
                    return False
                self._menus.answer_prompt("no")                  # 'Give it a nickname?'
            else:
                self.mgba.tap("A")
            self.mgba.tick(20)
        self._advance_to_control(tries=20)
        return bool(self.reader.read_flag(done_flag))

    def _get_silph_co(self, auto_trainers: bool = False, train: str = "") -> str:
        """`train` (why the party is not ready for the bosses): fight the floor trainers for experience and stay off the rival's and Giovanni's trigger tiles."""
        if not train:
            return self._silph_run(auto_trainers)
        self._walk_avoid = self._silph_boss_tiles() or None
        try:
            out = self._silph_run(auto_trainers, train=True)
        finally:
            self._walk_avoid = None
        left = len(self._silph_trainers_left())
        head = (f"TRAINING in Silph Co. — not ready for the bosses yet ({train}). The building's Rocket trainers pay the experience: quest('silph_co') walks to them floor by floor "
                f"({left} left) and keeps off your rival's (7F) and Giovanni's (11F) trigger tiles until the team meets the bar.")
        return f"{head}\n{out}"

    def _silph_run(self, auto_trainers: bool = False, train: bool = False) -> str:
        call = "quest('silph_co')"
        if self.reader.read_flag(FLAG_MASTER_BALL) and self.reader.read_flag(FLAG_LAPRAS):
            return "Silph Co. is cleared — Giovanni is beaten and you have the Master Ball and the Lapras. Saffron's Gym is open: quest('sabrina')."
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "You're in a battle — finish it first."
        if not self.reader.read_flag(FLAG_RESCUED_FUJI):
            return "A Rocket guard blocks Silph Co.'s door until Mr. Fuji is rescued from Pokémon Tower 7F: quest('pokemon_tower')."
        stuck, last = 0, None
        led: set = set()                                                      # the bosses whose lead is already set this call
        skip: set = set()                                                     # training: trainers reached that started no battle
        beaten, walled = 0, False
        avoid = self._silph_boss_tiles() if train else None
        for _ in range(120):
            if (b := self._hideout_fight(call, "Silph Co.", auto_trainers)):
                return b
            if self.reader.detect_context() != GameContext.OVERWORLD:
                self._advance_to_control(tries=30)
            has_key = self._has_card_key()
            stage, goal = self._silph_goal(has_key, train, skip)
            if stage is None:
                break
            if train and stage == "the floor trainers":
                lead = next((p for p in self.reader.read_party() if can_battle(p)), None)
                if lead is None or (lead.max_hp and lead.current_hp / lead.max_hp < TRAIN_LOW_HP):
                    return (f"{(lead.nickname or lead.species_name) if lead else 'The team'} is worn down — heal() (the Saffron Pokémon Center; the woman on Silph Co. 9F heals too), "
                            f"then {call} again to fight the next floor's trainers.")
            here = tuple(self.reader.read_current_map())
            if here not in FLOORS:
                if (msg := self._hideout_travel("Silph Co. 1F", route.SILPH_1F, call, auto_trainers)):
                    return msg
                continue
            if stage == "the Lapras" and here == route.SILPH_7F and "rival" not in led:
                led.add("rival")
                self._set_story_boss_lead("rival_silph")                      # the rival's trigger tiles sit beside the Lapras worker: the best matchup meets him, not the XP-share laggard
            elif stage == "Giovanni" and here == route.SILPH_11F and "giovanni" not in led:
                left = len(self._silph_trainers_left())
                if left and self._completion_run() and not self._silph_order_told:
                    self._silph_order_told = True                             # said once, never a wall: the next call goes on to him
                    return (f"Giovanni is next, and {left} of Silph Co.'s trainers are still unbeaten: they all leave the building when he falls. quest('sweep Silph Co.') fights them first; "
                            f"call {call} again to face him now (your call).")
                led.add("giovanni")
                self._set_story_boss_lead("giovanni_silph")
            pos = tuple(self.reader.read_player_pos())
            opened = self._silph_open_flags()
            actions = route.plan(here, pos, opened, route.reach(goal), has_key, avoid=avoid)
            if actions is None:
                if train and stage == "the floor trainers":
                    walled = True                                             # the rest stand where the plan can't go without crossing a boss's tiles
                    break
                return (f"No route to {stage} from {pos} on floor {FLOORS[here]['name']} with the doors as they are — a trainer or worker may be in the way. "
                        f"Clear it, then call {call} again.")
            if not actions:                                                   # standing at the goal
                if stage == "the floor trainers":
                    mine = [t for t in self._silph_trainers_left(skip) if t[1] == here and pos in {b for b, _f in route.beside(t[2:])}]
                    if not mine:
                        continue
                    f, _fl, tx, ty = mine[0]
                    self._talk_to_trainer(tx, ty)
                    if (b := self._hideout_fight(call, "Silph Co.", auto_trainers)):
                        return b
                    if self.reader.read_flag(f):
                        beaten += 1
                    else:
                        skip.add(f)                                           # no battle came of it: don't walk back to it this call
                    continue
                if stage == "the Card Key":
                    _n, problem = self._pick_ball(*route.CARD_KEY_BALL)
                    if problem and not self._has_card_key():
                        return f"Couldn't pick up the Card Key: {problem}."
                elif stage == "the Lapras":
                    if not self._silph_talk(pos, dict(route.beside(route.LAPRAS_WORKER)).get(pos, "Left"), FLAG_LAPRAS, ask_nick=nickname_by_model(self._quest_opts)):
                        if self._nick_pending:
                            self._nick_pending = False
                            return self._gift_nick_handoff("Lapras", "The Silph Co. worker gave you a LAPRAS (L25)!", f"Then call {call} again to carry on.")
                        if (b := self._hideout_fight(call, "the rival", auto_trainers)):
                            return b
                        return "Couldn't get the Lapras from the worker at 7F (0,7) — walk_to (1,7), face left, press A (answer NO to the nickname)."
                elif stage == "the President":
                    if not self._silph_talk(pos, dict(route.beside(route.PRESIDENT)).get(pos, "Up"), FLAG_MASTER_BALL):
                        return "Couldn't get the Master Ball from the President at 11F (9,9) — walk_to (9,10), face up, press A."
                else:                                                         # Giovanni's tiles: the scene starts a few frames AFTER the step
                    self.mgba.tick(90)
                    self._advance_to_control(tries=40)
                    stuck += 1
                    if stuck >= 6:
                        return ("Stood on Giovanni's trigger tile (11F) but his scene never started — step off and back on, or walk to "
                                f"Giovanni at (6,11) and talk. Then call {call} again.")
                continue
            state = (here, pos, opened, actions[0])
            stuck = stuck + 1 if state == last else 0
            last = state
            if stuck >= 4:
                return f"Stuck at {pos} on {FLOORS[here]['name']}: couldn't do {actions[0]} — call {call} again, or do it by hand (walk_to / face / A)."
            kind = actions[0][0]
            if kind == "goto":
                self._walk_far(actions[0][2])
            elif kind == "unlock":
                _k, _fl, stand, face = actions[0]
                self._press_on_tile(stand, face)
            else:                                                             # warp: step onto the tile, then press its button ON it
                _k, _fl, tile, button = actions[0]
                self._take_warp(pos, tile, button, here)
        if train:
            left = self._silph_trainers_left()
            if not walled and self._silph_goal(self._has_card_key(), True, skip)[0] is not None:
                return f"Made progress on Silph Co.'s floors ({beaten} beaten this call) — call {call} again to fight the next trainer (it resumes)."
            if left:
                return (f"Every floor trainer the plan can reach is beaten ({len(left)} stand past a boss's trigger tiles or would not fight). The team is still short for "
                        f"the rival and Giovanni: train elsewhere (grind(), or a road's trainers: quest('sweep <area>')), then {call} again.")
            return (f"All of Silph Co.'s floor trainers are beaten. The team is still short for the rival and Giovanni: train elsewhere (grind(), or a road's trainers: "
                    f"quest('sweep <area>')), then {call} again.")
        stage, _g = self._silph_goal(self._has_card_key())
        if stage is not None:
            return f"Made progress in Silph Co. (next: {stage}) — call {call} again to continue (it resumes)."
        return ("Silph Co. is cleared: Giovanni beaten, Master Ball in the bag (keep it for a legendary), Lapras on your team. "
                "Saffron's Gym is open now: quest('sabrina').")
