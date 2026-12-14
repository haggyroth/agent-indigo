"""quest('town_map' | 'route1_potion' | 'everstone' | 'amulet_coin' | 'powder_jar' | 'nugget' | 'rock_smash' | 'thirsty_girl' | 'gift_coins' | 'vs_seeker' | 'rival_route22'):
the one-off rewards the completionist target asks for (knowledge/gifts.py). Each travels there, takes the gift and reports; a battle on the way is the model's."""
from game.state import GameContext
from knowledge import gifts

ROUTE22 = (3, 41)
RIVAL_TRIGGER = (33, 5)
VENDING_STAND = (10, 4)            # below the roof's first vending machine at (10,3)


class GiftsMixin:
    def _gift_quest(self, key: str, auto_trainers: bool = False) -> str:
        call = f"quest('{key}')"
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "You're in a battle — finish it first."
        if key == gifts.RIVAL:
            return self._route22_rival(call, auto_trainers)
        gift = gifts.BY_KEY[key]
        if self._gift_collected(gift):
            return f"You already have {gift.what}."
        if (why := gifts.blocker(gift, self.reader.read_flag, self.reader.read_var, self.reader.read_pokedex()[0])):
            return f"Not yet — {why} Then call {call} again."
        fetch = {"thirsty_girl": self._thirsty_girl, "gift_coins": self._gift_coins}.get(key, self._take_gift)
        if (msg := fetch(gift, call, auto_trainers)):
            return msg
        return f"Got {gift.what}. {gift.note}".strip()

    def _gift_collected(self, gift) -> bool:
        return gifts.collected(gift, self.reader.read_flag, self.reader.read_var)

    def _take_gift(self, gift, call: str, auto_trainers: bool) -> str | None:
        if (msg := self._sv_at(gift.map, call, gift.what, auto_trainers)):
            return msg
        for _ in range(2):                                       # a wandering giver can step away while we walk up
            if self._gift_collected(gift):
                return None
            if (msg := self._sv_talk(gift.tile, call, gift.what)):
                return msg
        return None if self._gift_collected(gift) else f"Talked to the giver but {gift.what} wasn't handed over — call {call} again."

    # ── the thirsty girl ────────────────────────────────────────────────────
    def _await_choice(self) -> bool:
        """Press A until a Yes/No box or a list is up. Probes several times before each A: an A on a live list would pick the highlighted row."""
        for _ in range(16):
            for _wait in range(3):
                self.mgba.tick(30)
                if self._menus.choice_live():
                    return True
            self.mgba.tap("A")
        return False

    def _buy_drink(self, row: int, item: int) -> bool:
        """Buy one drink from the roof's vending machine."""
        self._walk_to(*VENDING_STAND)
        if tuple(self.reader.read_player_pos()) != VENDING_STAND:
            return False
        before = self.reader.count_item(item)
        self.mgba.tap("Up")
        self.mgba.tick(8)
        self.mgba.tap("A")
        picked = self._await_choice() and self._menu_pick(row)
        self._leave_clerk()                                      # B: past the can popping out, then out of the list it opens again
        return picked and self.reader.count_item(item) > before

    def _thirsty_girl(self, gift, call: str, auto_trainers: bool) -> str | None:
        wanted = [(row, d) for row, d in enumerate(gifts.DRINKS) if not self.reader.read_flag(d[3])]
        price = sum(d[2] for _row, d in wanted if not self.reader.count_item(d[0]))
        if self.reader.read_money() < price:
            return f"The drinks cost ¥{price} and you have ¥{self.reader.read_money()} — call {call} when you can pay."
        if (msg := self._sv_at(gift.map, call, gift.what, auto_trainers)):
            return msg
        for row, (item, name, _price, flag) in wanted:
            if not self.reader.count_item(item) and not self._buy_drink(row, item):
                return f"Couldn't buy a {name} from the vending machine — call {call} again."
            held = [d[0] for d in gifts.DRINKS if self.reader.count_item(d[0])]        # her list offers the drinks you carry, in this order
            tx, ty = self._trainer_live_pos(*gift.tile)
            if not self._approach_adjacent(tx, ty):
                return f"Couldn't walk up to the thirsty girl — call {call} again."
            px, py = self.reader.read_player_pos()
            if (face := self._facing_dir(px, py, *self._trainer_live_pos(*gift.tile))):
                self.mgba.tap(face)
                self.mgba.tick(8)
            self.mgba.tap("A")
            if self._await_choice():                             # 'Give her a drink?'
                self._menus.answer_prompt("yes")
                if self._await_choice():                         # 'Which one?'
                    self._menu_pick(held.index(item))
            if (msg := self._sv_settle(call, gift.what)):
                return msg
            if not self.reader.read_flag(flag):
                return f"Offered the girl a {name} but got no TM — call {call} again."
        return None

    # ── the Game Corner's coins ─────────────────────────────────────────────
    def _gift_coins(self, gift, call: str, auto_trainers: bool) -> str | None:
        if (msg := self._sv_at(gift.map, call, gift.what, auto_trainers)):
            return msg
        for flag, tile in gifts.GAMBLERS:
            if not self.reader.read_flag(flag) and (msg := self._sv_talk(tile, call, "the gambler with coins to give")):
                return msg
        _found, problems = self._pick_every_hidden_here()
        if self._gift_collected(gift):
            return None
        left = sum(1 for f in gift.flags if not self.reader.read_flag(f))
        return f"{left} of the coin piles and gifts are still to get ({'; '.join(problems) or 'the game gave nothing'}) — call {call} again."

    # ── the Route 22 rival ──────────────────────────────────────────────────
    def _route22_rival(self, call: str, auto_trainers: bool) -> str:
        """The optional early rival fight: it starts by walking across x=33, and is gone for good once the story moves past it."""
        if any(self.reader.read_flag(f) for f in gifts.RIVAL_ROUTE22_FLAGS):
            return "You already beat the rival on Route 22."
        stage = self.reader.read_var(gifts.VAR_ROUTE22)
        if stage >= 2:
            return "The early Route 22 fight is gone for good (the story moved past it)."
        if stage < 1:
            return "The rival isn't waiting on Route 22 yet: he shows up once Prof. Oak has given you the Pokédex."
        label = "the rival on Route 22"
        if (msg := self._sv_at(ROUTE22, call, label, auto_trainers)):
            return msg
        if self.reader.read_var(gifts.VAR_ROUTE22) == 1 and (msg := self._sv_walk(RIVAL_TRIGGER, call, label)):
            return msg
        return f"Walked to the rival's spot on Route 22 but no fight started — call {call} again."
