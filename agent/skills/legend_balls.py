"""quest('legend_balls'): stock up for a legendary — sell the treasure, buy Ultra Balls with the money, and say how far short the run still is.

The legend quests (zapdos, articuno, moltres, mewtwo, roamer) refuse to start without a Master Ball or knowledge.one_shot.LEGEND_BALLS_MIN Ultra Balls' worth. This is the one call that gets
there: it sells every treasure at a Mart (shop(sell=true)), buys Ultra Balls with the yen up to LEGEND_BALLS, and when the money is still not enough it names where more comes from
(trainers: quest('rematch'), quest('sweep <area>')). Resumable: call it again after each round of earning."""
from game.state import GameContext
from knowledge.one_shot import FLAG_MASTER_BALL_FROM_SILPH, LEGEND_BALLS, LEGEND_BALLS_MIN, ULTRA_PRICE, earn_line, legend_ball_stock


class LegendBallsMixin:
    def _legend_balls(self, arg: str = "") -> str:
        call = "quest('legend_balls')"
        ctx = self.reader.detect_context()
        if ctx == GameContext.IN_BATTLE:
            return "You're in a battle — finish it first."
        if ctx != GameContext.OVERWORLD:
            return "Stocking up works from the open field — finish what is on screen first (advance_dialog / close_menus)."
        bag = self.reader.read_bag()
        stock = legend_ball_stock(bag)
        if bag.get(1):
            return "You have a Master Ball: it never fails, so no Ultra Balls are needed. Go for the legendary (quest('articuno') / 'zapdos' / 'moltres' / 'mewtwo')."
        if stock >= LEGEND_BALLS:
            return f"Stocked: {stock} Ultra Balls' worth. Go for the legendary."
        notes: list[str] = []
        need = LEGEND_BALLS - stock
        sellable = self._treasure_value()
        if sellable and self.reader.read_money() < need * ULTRA_PRICE:
            notes.append(self._sell())                              # all the treasure: nothing else is ever sold
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                return notes[-1] + f" Play the battle, then call {call} again."
        afford = min(need, self.reader.read_money() // ULTRA_PRICE)
        if afford > 0:
            notes.append(self._shop_for("Ultra Ball", afford))
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                return notes[-1] + f" Play the battle, then call {call} again."
        bag = self.reader.read_bag()
        stock = legend_ball_stock(bag)
        money = self.reader.read_money()
        tail = ""
        if stock >= LEGEND_BALLS_MIN:
            tail = f"Ready: {stock} Ultra Balls' worth (at least {LEGEND_BALLS_MIN} are needed, {LEGEND_BALLS} is better). Go for the legendary."
        else:
            short = (LEGEND_BALLS_MIN - stock) * ULTRA_PRICE - money
            silph = "" if (self.reader.read_flag(FLAG_MASTER_BALL_FROM_SILPH) or bag.get(1)) else " A Master Ball needs no stock at all: quest('silph_co') gives one free."
            tail = (f"Still short: {stock} Ultra Balls' worth (need {LEGEND_BALLS_MIN}), ¥{money} in hand, ¥{max(0, short)} more for the minimum.{silph} "
                    + earn_line(362 in self.reader.read_key_items()) + f" Then call {call} again.")
        return " ".join(n for n in notes if n) + (" " if notes else "") + tail
