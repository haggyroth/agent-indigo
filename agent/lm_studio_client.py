from agent.skills.base import log_once
import base64
import json
import time
from openai import OpenAI
from agent.usage import cached_prompt_tokens
from agent.llm_retry import call_with_retry, check_completion, fatal_reason, is_context_overflow, LLMFatalError
from agent.tool_args import parse_args, repair_args, replayable_args, signature
from agent.tools import SAFARI_CONTEXT, tool_schema, tools_for, normalize_button
from agent.history import (trim_messages, strip_control_tokens, split_think, estimate_tokens, strip_images, last_user_group, fit_to_budget)
from game.memory_reader import LeafGreenReader
from typing import TYPE_CHECKING
from memory.long_term import LongTermMemory
from memory.run_log import NullRunLog
from knowledge.leafgreen_data import MILESTONES
from config import (LLM_BASE_URL, LLM_API_KEY, MODEL_NAME, TEMPERATURE, MAX_TOKENS,
                    ENABLE_THINKING, SCREENSHOT_PATH, LLM_TIMEOUT, LLM_RETRIES, prompt_token_budget)
from agent import events
from agent.state_tail import TAIL_TOOLS, foe_named, state_tail
from agent.skills.base import NO_RESUME, SkillBase, call_text
from knowledge.run_modes import HALL_OF_FAME, NUZLOCKE_HIDDEN, hidden_tools
from knowledge.places import place_name
from agent.skills.gamecorner import GameCornerMixin
from agent.skills.selling import SellMixin
from agent.skills.legend_balls import LegendBallsMixin
from agent.skills.deleter import MoveDeleterMixin
from agent.skills.linkpartner import LinkPartnerMixin
from agent.skills.league import LeagueMixin
from agent.skills.fishing import FishingMixin
from agent.skills.bike import BikeMixin
from agent.skills.tutor import TutorMixin
from agent.skills.gymquest import GymQuestMixin
from agent.skills.legends import LegendsMixin
from agent.skills.gifts import GiftsMixin
from agent.skills.hunt import HuntMixin
from agent.skills.long_tail import LongTailMixin
from agent.skills.newgame import NewGameMixin
from agent.skills.services import ServicesMixin
from agent.skills.state import SkillState
from agent.skills.sweep import SweepMixin
from agent.skills.nav import NavMixin
from agent.skills.errands import ErrandsMixin
from agent.skills.gyms import GymPuzzleMixin
from agent.skills.hideout import HideoutMixin
from agent.skills.mansion import MansionMixin
from agent.skills.silph import SilphMixin
from agent.skills.victory import VictoryMixin
from agent.skills.tower import TowerMixin
from agent.skills.quests import QuestMixin
from agent.skills.ttower import TrainerTowerMixin
from agent.skills.ferry import FerryMixin
from agent.skills.sevii import SeviiMixin
from agent.skills.safari import SafariMixin
from agent.skills.fossil import FossilMixin
from agent.skills.gift_nickname import GiftNicknameMixin
from agent.skills.trade import TradeMixin
from agent.skills.rematch import RematchMixin
from agent.skills.fame import FameMixin
from agent.skills.party import PartyMixin
from agent.skills.pc import PCMixin
from agent.skills.overworld import OverworldMixin
from agent.skills.battle import BattleMixin
from agent.skills.movelearn import MoveLearnMixin
from agent.skills.evolution import EvolutionMixin
from agent.skills.menu import MenuMixin
from agent.skills.items import FieldItemMixin
from agent.skills.hm import HMMixin
from agent.skills.tmhm import TMHMMixin



if TYPE_CHECKING:
    from game.mgba_core import NativeMGBAClient


class AgentClient(SkillBase, SkillState, SweepMixin, SellMixin, LegendBallsMixin, MoveDeleterMixin, LinkPartnerMixin, LeagueMixin, FishingMixin, BikeMixin, TutorMixin, GymQuestMixin, LegendsMixin, NewGameMixin, ServicesMixin, GameCornerMixin, PCMixin, PartyMixin, QuestMixin, LongTailMixin, GiftsMixin, HuntMixin, TrainerTowerMixin, FerryMixin, SeviiMixin, SafariMixin, FossilMixin, GiftNicknameMixin, TradeMixin, FameMixin, RematchMixin, HideoutMixin, ErrandsMixin, TowerMixin, MansionMixin, SilphMixin, VictoryMixin, GymPuzzleMixin, NavMixin, OverworldMixin, BattleMixin, MoveLearnMixin, EvolutionMixin, MenuMixin, FieldItemMixin, HMMixin, TMHMMixin):

    def __init__(self, mgba: "NativeMGBAClient", reader: LeafGreenReader, ltm: LongTermMemory):
        self.llm    = OpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY, max_retries=0)      # agent.llm_retry does the retrying: the SDK's own two on top made LLM_RETRIES=0 send three requests
        self.mgba   = mgba
        self.reader = reader
        self.ltm    = ltm
        from game.tilemap_reader import TilemapReader
        self.tilemap = TilemapReader(mgba)   # for walk_to pathfinding
        self.messages: list[dict] = []
        self._current_opponent: str = ""  # set by set_opponent tool call
        # Cumulative LLM usage for spend tracking (#64). resp.usage may be absent
        # on some endpoints, so token totals are best-effort; call count is exact.
        self.llm_calls = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_cached_tokens = 0         # prompt tokens the server served from its prompt cache (when it reports them)
        self.total_cost_usd = 0.0            # dollars, from the token counts at the provider's published rates (agent/pricing.py); the API reports no price

    total_cost_usd = 0.0                     # class default: tests build the client without __init__

    def _price(self):
        """The rates this run bills at (resolved once from MODEL_NAME / LLM_BASE_URL / the PRICE_* overrides); None when unknown."""
        if not self._rates_resolved:
            import config
            from agent.pricing import resolve
            self._rates, self._rates_note = resolve(config.MODEL_NAME, config.LLM_BASE_URL, config.PRICE_INPUT_PER_M,
                                                    config.PRICE_OUTPUT_PER_M, config.PRICE_CACHED_PER_M)
            self._rates_resolved = True
        return self._rates

    @property
    def cost_usd(self):
        """Dollars spent so far, or None when there is no price for the model (see cost_note)."""
        return self.total_cost_usd if self._price() is not None else None

    @property
    def cost_note(self) -> str:
        self._price()
        return self._rates_note

    @property
    def total_tokens(self) -> int:
        return self.total_prompt_tokens + self.total_completion_tokens

    run_log = NullRunLog()   # class default; main.run_episode swaps in a real RunLog
    run_mode = HALL_OF_FAME  # class default; main.build_runtime sets the run's mode (and `nuzlocke` with it)

    def poll_state(self) -> None:
        """What must be latched while it is still true: a Nuzlocke's deaths, and which Gym trainers were fought before the Leader's script marks them all beaten. Called after every tool and every tick."""
        self.nuzlocke_tick()
        try:
            from knowledge.sweeps import gym_trainers_beaten_now
            seen = gym_trainers_beaten_now(self.reader.read_badges()[1], self.reader.read_flag)
            new = seen - set(self.ltm.data.get("gym_fought", []))
            if new:
                self.ltm.data["gym_fought"] = sorted(set(self.ltm.data.get("gym_fought", [])) | new)
                self.ltm.save()
        except Exception:
            log_once("client.poll_state", "client.poll_state: could not read the gym trainers (will poll again)")

    def nuzlocke_tick(self) -> None:
        """Latch deaths / the first Poké Balls / a wipe, and announce what is new."""
        if self.nuzlocke:
            for line in self.nuzlocke.tick():
                events.emit("nuzlocke", line)

    MAX_HISTORY = 20  # keep last ~10 user/assistant turns (text only for old turns)
    MAX_TOOL_ROUNDS = 6  # cap model tool-call rounds per decision step, then re-observe
    OBS_TRUNCATE_CHARS = 2500   # last rung of the overflow ladder: the current observation is cut to this

    def set_system(self, prompt: str):
        if self.messages and self.messages[0]["role"] == "system":
            self.messages[0] = {"role": "system", "content": prompt}
        else:
            self.messages = [{"role": "system", "content": prompt}]
        # Trim only at user-turn boundaries so a tool_calls/tool-response group
        # is never split (which the API rejects with a 400).
        self.messages = trim_messages(self.messages, self.MAX_HISTORY)

    @staticmethod
    def _strip_images(content) -> str:
        """Extract only text from a (possibly multipart) message content.
        Images in older history turns are removed to keep the context window lean —
        the model only needs the current screenshot, not a history of game frames."""
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            texts = [part["text"] for part in content
                     if isinstance(part, dict) and part.get("type") == "text"]
            return " ".join(texts)
        return str(content)

    def _trim_image_history(self):
        """Strip image_url parts from all user messages except the most recent one.
        Called just before sending to the API. Each screenshot is ~8K tokens;
        keeping only the latest one makes the context ~10x smaller."""
        latest_user_idx = None
        for i in range(len(self.messages) - 1, -1, -1):
            if self.messages[i]["role"] == "user":
                latest_user_idx = i
                break
        for i, msg in enumerate(self.messages):
            if msg["role"] != "user":
                continue
            if i == latest_user_idx:
                continue  # keep images in the most recent user turn
            if isinstance(msg.get("content"), list):
                # Replace multipart content with text-only string
                self.messages[i] = {**msg,
                                     "content": self._strip_images(msg["content"])}

    def capture_screenshot(self) -> str | None:
        """The current frame as base64 PNG, or None when it cannot be had (never a stale image). Encoded in memory when the emulator can; otherwise the emulator
        writes it to SCREENSHOT_PATH and a failed write is a failure, not a cue to read back the previous frame."""
        try:
            png = getattr(self.mgba, "framebuffer_png", None)
            if png is not None:
                return base64.b64encode(png()).decode()
            if self.mgba.screenshot(SCREENSHOT_PATH) is False:
                log_once("client.capture_screenshot", "client.capture_screenshot: the emulator could not write the frame (no screenshot this tick)")
                return None
            with open(SCREENSHOT_PATH, "rb") as f:
                return base64.b64encode(f.read()).decode()
        except Exception:
            log_once("client.capture_screenshot", "client.capture_screenshot: tolerated failure (continuing with a default)")
            return None

    def _extract_response(self, msg) -> tuple[str, str]:
        """Parse a model reply into (reasoning, content_for_history).

        Reasoning NEVER reaches history, whatever ENABLE_THINKING says: replaying <think> text costs thousands of tokens a turn and LM Studio
        rejects it with a 400. Inline <think>…</think> blocks (also an unclosed one from a reply cut off by MAX_TOKENS) and the separate
        `reasoning_content` / `reasoning` fields (LM Studio, DeepSeek, OpenRouter) are all taken out of the stored content. ENABLE_THINKING only
        decides whether step() shows it: the run log always gets it (a log without the model's reasons cannot answer "why did it do that?").

        Returns
        -------
        reasoning : str
            The thinking text (display / log only). Empty when the model (or its server) sent none.
        clean_content : str
            msg.content with all reasoning removed — safe to store in message history and replay to the API.
        """
        thinking, clean = split_think(strip_control_tokens(msg.content or ""))
        if not thinking:
            extra = getattr(msg, "model_extra", {}) or {}
            for field in ("reasoning_content", "reasoning"):
                v = extra.get(field) or getattr(msg, field, None)
                if isinstance(v, str) and v.strip():
                    thinking = v.strip()
                    break
        return thinking, clean

    def step(self, observation: str, screenshot_b64: str | None = None) -> tuple[str, list[str]]:
        """Run one decision step. Returns (reasoning_text, actions)."""
        if screenshot_b64:
            user_content: list[dict] = [{"type": "text", "text": observation},
                                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{screenshot_b64}"}}]
        else:
            user_content = observation

        self.messages.append({"role": "user", "content": user_content})
        appended = 1                        # messages this step added (roll back exactly these if it fails, #69; counted from the END because fitting may drop older turns from the front)
        self._trim_image_history()
        actions: list[str] = []
        last_reasoning = ""
        _, self._tail_sig = state_tail(getattr(self, "reader", None), None)     # the observation just told the model this much; tails only report what moves

        # Bounded tool-call loop: a model can otherwise keep calling tools forever
        # within a single decision (making MAX_STEPS meaningless and acting on a
        # stale screenshot). After MAX_TOOL_ROUNDS we return control so the main
        # loop re-observes (fresh screenshot + observation).
        for _round in range(self.MAX_TOOL_ROUNDS):
            flush = getattr(getattr(self, "mgba", None), "flush_viewer", None)
            if flush:
                flush()           # the window only presents ~60×/s: show the latest frame before we wait on the LLM
            try:
                resp = self._chat()
            except LLMFatalError:
                del self.messages[len(self.messages) - appended:]
                raise
            except Exception as e:
                if _round == 0:
                    # A failed first call must not leave a dangling user turn in history: the API would reject the next request,
                    # and each retried step would pile on another, inflating token cost (#69).
                    del self.messages[len(self.messages) - appended:]
                    raise
                # Later rounds: the earlier rounds' tool calls already moved the game and their messages are complete
                # tool_calls/tool groups, so KEEP them — the model must still know what it just did. The next tick re-observes.
                events.emit("note", f"LLM call failed after {_round} round(s) ({type(e).__name__}) — keeping what was done, re-observing", log=False)
                return last_reasoning, actions
            self.llm_calls += 1
            usage = getattr(resp, "usage", None)
            if usage:
                self.total_prompt_tokens     += getattr(usage, "prompt_tokens", 0) or 0
                self.total_completion_tokens += getattr(usage, "completion_tokens", 0) or 0
            cached = cached_prompt_tokens(usage)
            self.total_cached_tokens += cached or 0
            call_usd = 0.0
            if usage:
                from agent.pricing import call_cost
                call_usd = call_cost(self._price(), getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0, cached or 0)
                self.total_cost_usd += call_usd
            msg = resp.choices[0].message

            # Split thinking from the actual response BEFORE storing in history.
            # <think>...</think> blocks must never be replayed to the API —
            # LM Studio rejects them with a 400 parse error on subsequent turns.
            reasoning, clean_content = self._extract_response(msg)
            last_reasoning = (reasoning if ENABLE_THINKING else "") or clean_content

            self.run_log.event(
                "llm", n=self.llm_calls, round=_round,
                prompt_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
                completion_tokens=getattr(usage, "completion_tokens", None) if usage else None,
                cached_tokens=cached, cost_usd=round(call_usd, 6),
                reasoning=(reasoning or "")[:1500], content=(clean_content or "")[:500],
                tool_calls=[[tc.function.name, tc.function.arguments]
                            for tc in (msg.tool_calls or [])])
            if getattr(resp.choices[0], "finish_reason", None) == "length":
                events.emit("note", f"the reply was cut off by MAX_TOKENS={MAX_TOKENS} — raise it (or turn thinking off) if this repeats", log=False)
                if not clean_content and not msg.tool_calls:
                    clean_content = "(my reply was cut off by the token limit before I acted)"    # the reasoning was dropped; keep the turn well-formed
            history_entry: dict = {"role": "assistant", "content": clean_content}
            if msg.tool_calls:
                history_entry["tool_calls"] = [self._history_call(tc) for tc in msg.tool_calls]
            self.messages.append(history_entry)
            appended += 1

            if not msg.tool_calls:
                return last_reasoning, actions

            skipped_for = ""                # what stopped the rest of this message's calls ("" = nothing did)
            for tc in msg.tool_calls:
                if skipped_for:
                    # The call before it started a battle: running this one on the model's old picture of the screen could press into the fight.
                    # It still gets its tool response (an unanswered tool_call 400s every later request), and the model re-decides from the fresh observation.
                    self.messages.append({"role": "tool", "tool_call_id": tc.id,
                                          "content": f"Not run: {skipped_for} The screen changed since you chose this call — read the observation and decide again."})
                    appended += 1
                    continue
                # A malformed/truncated tool call (bad JSON args, missing keys)
                # must NOT raise out of this loop: the assistant message carrying
                # tool_calls is already in history, so bailing here would orphan it
                # and every subsequent API request would 400 (tool_calls without
                # matching tool responses). Instead, turn any failure into a tool
                # response the model can see and recover from.
                _t0 = time.time()
                _cost0 = self._cost()
                _was_battle = self._in_battle()
                try:
                    result = self._execute(tc.function.name, tc.function.arguments)
                except Exception as e:
                    log_once("client.step", "client.step: tolerated failure (continuing with a default)")
                    result = self._failure_text(tc.function.name, tc.function.arguments, e)
                _cost1 = self._cost()
                result = self._with_state_tail(tc.function.name, result, battle_began=not _was_battle and self._in_battle())
                self._log_tool(tc.function.name, tc.function.arguments, result,
                               time.time() - _t0, cost=(_cost1[0] - _cost0[0], _cost1[1] - _cost0[1]))
                events.tool(tc.function.name, tc.function.arguments, result, time.time() - _t0)
                events.observe(getattr(self, "reader", None))
                self.poll_state()
                self.messages.append({
                    "role": "tool", "tool_call_id": tc.id, "content": str(result)
                })
                appended += 1
                try:
                    args, _problem = repair_args(tc.function.name, parse_args(tc.function.arguments), tool_schema(tc.function.name))      # a bare "A" is a button too
                except ValueError:
                    args = {}
                if tc.function.name == "press_button":
                    actions.append(f"press:{args.get('button', '?')}")
                else:
                    actions.append(tc.function.name)
                if not _was_battle and self._in_battle():
                    skipped_for = f"{tc.function.name} ended in a battle."

        return last_reasoning, actions

    @staticmethod
    def _history_call(tc) -> dict:
        """One tool call as it goes into the history: the model's own, with arguments every later request can carry (see replayable_args)."""
        call = tc.model_dump()
        call["function"] = {**call["function"], "arguments": replayable_args(tc.function.name, tc.function.arguments, tool_schema(tc.function.name))}
        return call

    def _in_battle(self) -> bool:
        """Is a battle on screen right now? False when the screen cannot be read (no emulator, a transition frame): the caller then just carries on."""
        try:
            from game.state import GameContext
            return self.reader.detect_context() == GameContext.IN_BATTLE
        except Exception:
            return False

    def _with_state_tail(self, name: str, result, battle_began: bool = False):
        """Terse results (a button press, a wait, a battle that ended) get the new screen state appended, so the model does not spend an LLM round on read_game_state to learn it.
        So does any call that ended in a new battle, unless it named the foe itself: "a gym battle started" had the model guess its first move."""
        covered = name in TAIL_TOOLS
        if name != "read_game_state" and not covered and not battle_began:
            return result
        text, sig = state_tail(getattr(self, "reader", None), self._tail_sig, battle_began=battle_began)
        if battle_began and not covered and foe_named(getattr(self, "reader", None), str(result)):
            return result
        self._tail_sig = sig
        if name == "read_game_state" or not text:
            return result
        return f"{result} {text}"

    def _prompt_budget(self) -> int:
        """The prompt-token ceiling in force: the configured one (CONTEXT_TOKENS), the one learned from an overflow, or the smaller of the two; 0 = unknown."""
        known = [b for b in (prompt_token_budget(), self._learned_budget) if b]
        return min(known) if known else 0

    def _chat(self):
        """One chat completion, fitted to the context window and with the failures told apart (#372):
        fatal (credentials, quota, unknown model) → LLMFatalError, stop the run now; transient → backed off inside call_with_retry;
        context overflow → shrink and resend (images, then old turns, then the observation) instead of repeating the identical request."""
        rung = 0
        while True:
            hidden = hidden_tools(self.run_mode)
            tools = [t for t in tools_for(self._tool_context()) if t["function"]["name"] not in hidden]
            tool_tokens = estimate_tokens(tools)
            budget = self._prompt_budget()
            if budget:
                self.messages, did = fit_to_budget(self.messages, budget, int(tool_tokens * self._tok_ratio), self._tok_ratio)
                if did:
                    events.emit("note", f"context: {', '.join(did)} to fit ~{budget} prompt tokens", log=False)
            raw_est = estimate_tokens(self.messages) + tool_tokens
            try:
                resp = call_with_retry(
                    lambda: check_completion(self.llm.chat.completions.create(
                        model=MODEL_NAME, messages=self.messages, tools=tools, tool_choice="auto",
                        temperature=TEMPERATURE, max_tokens=MAX_TOKENS,
                        timeout=LLM_TIMEOUT or None,   # bound a single call (see config)
                    )),
                    tries=LLM_RETRIES,
                    on_retry=lambda e, n, wait: events.emit("note", f"LLM call failed ({type(e).__name__}) — retry {n}/{LLM_RETRIES} in {wait:.0f}s", log=False),
                )
            except Exception as e:
                why = fatal_reason(e)
                if why:
                    raise LLMFatalError(why, e) from e
                if is_context_overflow(e) and rung < 3:
                    ceiling = int(raw_est * self._tok_ratio * 0.8)
                    self._learned_budget = min(self._learned_budget or ceiling, ceiling)
                    changed = False
                    while rung < 3 and not changed:         # skip rungs that would change nothing (no images to drop, one turn already) — resending the identical request is the bug
                        rung += 1
                        changed = self._shrink_for_overflow(rung)
                    events.emit("note", f"context overflow (~{int(raw_est * self._tok_ratio)} prompt tokens) — "
                                        f"{('dropped images', 'kept only the current turn', 'truncated the observation')[rung - 1] if changed else 'nothing left to cut'}; "
                                        f"ceiling now ~{self._learned_budget}", log=False)
                    continue
                raise
            usage = getattr(resp, "usage", None)
            sent = getattr(usage, "prompt_tokens", 0) or 0
            if sent and raw_est:                      # calibrate the estimator against what the server counted
                self._tok_ratio = min(4.0, max(0.3, 0.5 * self._tok_ratio + 0.5 * sent / raw_est))
            return resp

    def _shrink_for_overflow(self, rung: int) -> bool:
        """The overflow ladder, one rung per failure: 1 images out · 2 only the current user turn (and what it started) · 3 the observation cut short.
        True when the messages actually changed."""
        before = self.messages
        if rung == 1:
            self.messages = strip_images(self.messages)
        elif rung == 2:
            self.messages = last_user_group(strip_images(self.messages))
        else:
            self.messages = last_user_group(strip_images(self.messages))
            for i in range(len(self.messages) - 1, -1, -1):
                m = self.messages[i]
                if m.get("role") == "user" and isinstance(m.get("content"), str) and len(m["content"]) > self.OBS_TRUNCATE_CHARS:
                    self.messages[i] = {**m, "content": m["content"][:self.OBS_TRUNCATE_CHARS] + "\n…[observation truncated to fit the context window]"}
                    break
        return self.messages != before

    def _tool_context(self):
        """The screen the tool list is gated on (re-read every round: a go_to can turn into a battle mid-step). Any
        failure to read it means 'offer everything'."""
        try:
            from game.state import GameContext
            ctx = self.reader.detect_context()
            if ctx == GameContext.IN_BATTLE:
                try:
                    if self._in_safari_battle():
                        return SAFARI_CONTEXT
                except Exception:
                    log_once("client._tool_context.safari", "client._tool_context: could not tell if this is a Safari battle")
            return ctx
        except Exception:
            log_once("client._tool_context", "client._tool_context: tolerated failure (continuing with a default)")
            return None

    @staticmethod
    def _failure_text(name: str, args_json: str, error: Exception) -> str:
        """'Tool X failed: …' — and for a missing argument (a bare KeyError such as "'move'") the tool's own signature and what was sent, so the model can fix the call."""
        if isinstance(error, KeyError):
            try:
                sent = parse_args(args_json)
            except ValueError:
                sent = {}
            _args, problem = repair_args(name, sent, tool_schema(name))
            if problem:
                return f"Tool {name} failed: {problem}"
            return f"Tool {name} failed: missing argument {error} — {signature(name, tool_schema(name) or {})}"
        return f"Tool {name} failed: {error}"

    def _cost(self) -> tuple[int, int]:
        """(button presses, frames) the emulator has run so far — 0, 0 where the client does not count them."""
        m = getattr(self, "mgba", None)
        p, f = getattr(m, "press_count", 0), getattr(m, "frame_count", 0)
        return (p if isinstance(p, int) else 0, f if isinstance(f, int) else 0)

    def _log_tool(self, name: str, args_json: str, result, secs: float, cost: tuple[int, int] | None = None) -> None:
        """Run-log one tool execution with a cheap post-call state snapshot. `cost` = (presses, frames) the call spent: tools/analyze_run.py reports which tools cost the most."""
        snap = {}
        try:
            st = self.reader.read_state()
            snap = {"ctx": st.context.name, "map": [st.map_bank, st.map_id],
                    "pos": [st.player_x, st.player_y],
                    "hp": [[p.current_hp, p.max_hp] for p in st.party]}
        except Exception:
            log_once("client._log_tool", "client._log_tool: tolerated failure (continuing with a default)")
            pass
        shot = self._failure_shot(name, result)
        stall = self._stall_snapshot(name, result)
        self.run_log.event("tool", name=name, args=args_json, secs=round(secs, 2),
                           result=str(result)[:800], **({"presses": cost[0], "frames": cost[1]} if cost else {}),
                           **({"shot": shot} if shot else {}), **({"stall": stall} if stall else {}), **snap)

    def _stall_snapshot(self, name: str, result) -> str:
        """On the 5th identical failing result in a row, save the emulator state under `<run dir>/stalls/` (loadable as a live-test fixture) and return its path relative to the run dir."""
        from agent.failure_shots import note_stall
        try:
            run_dir, save = getattr(self.run_log, "dir", None), getattr(self.mgba, "save_state_file", None)
            if not note_stall(self._stall_log, name, result) or not run_dir or save is None:
                return ""
            rel = f"stalls/{time.time() - self.run_log.t0:08.1f}_{name}.ss1"
            (run_dir / "stalls").mkdir(parents=True, exist_ok=True)
            save(str(run_dir / rel))
            events.emit("note", f"stall: {name} failed the same way {self._stall_log['run']}× — state saved to {rel}", log=False)
            return rel
        except Exception:
            log_once("client._stall_snapshot", "client._stall_snapshot: could not save a stall snapshot (ignored)")
            return ""

    def _failure_shot(self, name: str, result) -> str:
        """When a tool's result reads like a failure, save the current frame under the run directory and return its path relative to it ('' when not saved)."""
        from agent.failure_shots import should_save
        try:
            run_dir, grab = getattr(self.run_log, "dir", None), getattr(self.mgba, "screenshot", None)
            if not run_dir or grab is None or not should_save(self._shot_log, name, result, time.time()):
                return ""
            rel = f"shots/{time.time() - self.run_log.t0:08.1f}_{name}.png"
            (run_dir / "shots").mkdir(parents=True, exist_ok=True)
            grab(str(run_dir / rel))
            return rel
        except Exception:
            log_once("client._failure_shot", "client._failure_shot: could not save a failure screenshot (ignored)")
            return ""

    def _progress_signature(self):
        """What 'making progress' means to the watchdog: location, party growth, money, and (in a
        battle) the foe's species/HP. Deliberately NOT our own HP/PP or the menu state — a stalemate
        like Growl-spam or a Bag<->Run bounce keeps changing those while nothing real advances."""
        r = self.reader
        sig = (r.read_current_map(), r.read_player_pos(),
               tuple((p.species_id, p.level) for p in r.read_party()), r.read_money(), r.read_coins(), self._paced)
        from game.state import GameContext
        if r.detect_context() == GameContext.IN_BATTLE:
            foe = r.read_enemy_lead()
            if foe:
                sig += (foe.species_id, foe.current_hp)
        return sig

    def _execute(self, name: str, args_json: str) -> str:
        """Run one tool. The credits and what follows them are played out here, around the tool: before it (the call was chosen for a screen that is gone, so it does not run)
        and after it (the call walked into them)."""
        if ending := self._finish_league_ending():
            return f"{name} was not run. {ending}"
        was_in_battle = self._in_battle()
        foe_items = self._foe_items_watch()
        result = self._execute_budgeted(name, args_json)
        self._settle_new_battle(name, was_in_battle)
        if foe_items is not None:
            result += self._foe_item_note(name, result)
        if ending := self._finish_league_ending():
            return f"{result}\n{ending}"
        return result

    def _settle_new_battle(self, name: str, was_in_battle: bool) -> None:
        """A travel / quest tool hands a battle back as soon as the battle screen is up, before the game has read the party: gBattleMons still holds the LAST battle's Pokémon,
        so the state tail, the observation and use_move showed the model another Pokémon's moves and HP (a gym trainer met with "Water Pulse has no PP" and a full-HP lead
        "fainted"). Press the intro through to the first turn. Only for a battle that began during this call, never for the model's own button presses.
        The test is the battle engine's turn-selection state: the controller func can already read "at the menu" while "Wild X appeared!" is still waiting."""
        from agent.budgets import EXEMPT
        from game.constants import Addr
        if was_in_battle or name in EXEMPT:
            return
        def choosing() -> bool:
            return self.mgba.read32(Addr.BATTLE_MAIN_FUNC) == Addr.BATTLE_MAIN_ACTION_SELECT
        try:
            for _ in range(60):                     # Oak's tutorial in the first rival fight is ~35 text boxes
                if not self._in_battle() or choosing():
                    return
                self._wait_idle()
                if choosing():
                    return
                self._battle_advance()
        except Exception:
            log_once("client._settle_new_battle", "client._settle_new_battle: tolerated failure (the hand-off is left as it was)")

    def _execute_budgeted(self, name: str, args_json: str) -> str:
        """Run one tool under a frame budget: a skill that spins (or stops making progress) is cut off
        with an explanation instead of running for half an hour with no model in the loop."""
        from agent.budgets import budget_for
        from game.watchdog import FrameWatchdog, SkillBudgetExceeded
        budget = budget_for(name)
        setter = getattr(self.mgba, "set_watchdog", None)
        if budget is None or setter is None:
            return self._execute_inner(name, args_json)
        setter(FrameWatchdog(budget[0], budget[1], probe=self._progress_signature))
        try:
            return self._execute_inner(name, args_json)
        except SkillBudgetExceeded as e:
            self.run_log.event("watchdog", tool=name, reason=e.reason, frames=e.frames,
                               stalled=e.stalled)
            where = ""
            try:
                st = self.reader.read_state()
                where = (f" Now: {st.context.name} in {place_name((st.map_bank, st.map_id))} at "
                         f"({st.player_x},{st.player_y}).")
            except Exception:
                log_once("client._execute", "client._execute: tolerated failure (continuing with a default)")
                pass
            if e.stalled:
                return (f"{name} was stopped: {e.reason}.{where} Whatever it was doing isn't working — "
                        "read the observation (close_menus / advance_dialog if a menu or text box is "
                        "stuck) and try a different approach.")
            return (f"{name} hit its time limit ({e.reason}) while still making progress.{where} Nothing "
                    f"was lost — call {name} again to continue, or do something else first.")
        finally:
            setter(None)

    _ABANDONS_GRIND = frozenset({"go_to", "go_to_map", "walk_to", "heal", "shop", "challenge_leader", "fly_to",
                                 "quest", "pc", "pick_up_items",
                                 "use_hm", "teach_move", "forget_move", "trade_evolve", "link_trade", "fish", "tutor", "rename_pokemon", "daycare", "load_state"})

    def _refused_by_rules(self, name: str) -> str:
        """Why the run's rules stop this tool before it starts ('' = go ahead)."""
        if self.nuzlocke:
            self.nuzlocke_tick()
            if self.nuzlocke.over:
                return f"NUZLOCKE OVER: {self.nuzlocke.over}. The run has ended — nothing more can be done."
        if name in hidden_tools(self.run_mode):
            return f"{name} does not exist in a Nuzlocke run: {NUZLOCKE_HIDDEN[name]}."
        return ""

    def _execute_inner(self, name: str, args_json: str) -> str:
        if refusal := self._refused_by_rules(name):
            return refusal
        args = parse_args(args_json)
        args, _problem = repair_args(name, args, tool_schema(name))       # a renamed / stringified argument is the model's habit, not an error; a truly missing one still raises (see _failure_text)
        events.observe(getattr(self, "reader", None))      # register a battle already under way before the tool runs
        self._tool_call = "" if name in NO_RESUME else call_text(name, args)
        if name in self._ABANDONS_GRIND and self._grind_run:
            self._grind_abandon()              # the model moved on: a stale session must not pin the floor
        match name:
            case "press_button":
                # Clamp defensively — a model can ignore the schema's maximum.
                times = max(1, min(int(args.get("times", 1)), 10))
                # Accept compass synonyms (West→Left, N→Up, …) the model emits.
                button = normalize_button(args["button"])
                # In battle, short taps are dropped during text printing/animations —
                # the game only accepts input once idle. Use the reliable path so
                # the model's FIGHT/move/A presses actually register.
                from game.state import GameContext
                from game.menu import _healthy_roster, forced_party_screen
                if forced_party_screen(self.mgba, self.reader):        # a fainted lead: A/B cannot get out of this screen
                    return (f"Your Pokémon fainted — the game is forcing a replacement; button presses will not leave this "
                            f"screen. Call switch_pokemon('<name or slot>'). Healthy: {_healthy_roster(self.reader)}.")
                in_battle = self.reader.detect_context() == GameContext.IN_BATTLE
                for done in range(times):
                    if not in_battle:
                        self.mgba.tap(button)
                    elif self._battle_press(button) is False:
                        return f"Pressed {button} × {done}: the battle screen went away first, so nothing more was pressed"
                return f"Pressed {button} × {times}"
            case "walk_to":
                return self._walk_to_tool(int(args["x"]), int(args["y"]))
            case "go_to_map":
                return self._go_to_map(args["direction"])
            case "go_to":
                return self._go_to_tool(args.get("destination", ""), bool(args.get("force", False)),
                                        bool(args.get("auto_trainers", False)))
            case "quest":
                return self._quest_tool(str(args.get("name", "") or ""), bool(args.get("auto_trainers", False)))
            case "inspect_pokemon":
                return self._inspect_pokemon(str(args["pokemon"]))
            case "team_report":
                from knowledge.team import team_report
                return team_report(self.reader.read_party(), self.reader.read_boxes(),
                                   self.ltm.data.get("gyms_beaten", []), "\n".join(n for n in (self._money_note(), self._tm_shop_note(), self._move_plan_note(), self._dex_note()) if n))
            case "pc":
                return self._pc_tool(str(args.get("action", "") or ""), str(args.get("pokemon", "") or ""),
                                     str(args.get("box_pokemon", "") or ""), bool(args.get("detail", False)),
                                     bool(args.get("force", False)))
            case "reorder_party":
                second = str(args.get("second", "") or "")
                return (self._reorder_party(str(args["first"]), second) if second else self._set_lead(str(args["first"])))
            case "teach_move":
                return self._teach_move(str(args["tm"]), str(args.get("pokemon", "") or ""),
                                        str(args.get("forget", "") or ""), bool(args.get("confirm", False)))
            case "tutor":
                return self._tutor(str(args["move"]), str(args.get("pokemon", "") or ""), str(args.get("forget", "") or ""))
            case "fish":
                return self._fish(int(args.get("casts", 3) or 3))
            case "rename_pokemon":
                return self._rename_pokemon(str(args["pokemon"]), str(args["nickname"]))
            case "daycare":
                return self._daycare(str(args["action"]), str(args.get("pokemon", "") or ""))
            case "trade_evolve":
                return self._trade_evolve(str(args["pokemon"]))
            case "link_trade":
                return self._link_trade(str(args["want"]), str(args["give"]))
            case "forget_move":
                return self._forget_move(str(args["pokemon"]), str(args["move"]), bool(args.get("force", False)))
            case "fly_to":
                return self._fly_to(str(args["town"]))
            case "use_hm":
                return self._use_hm(str(args["move"]))
            case "open_menu":
                return self._open_menu(str(args["menu"]))
            case "answer_prompt":
                return self._answer_prompt(str(args["answer"]))
            case "advance_dialog":
                return self._advance_dialog()
            case "close_menus":
                return self._close_menus()
            case "heal":
                return self._heal()
            case "shop":
                if args.get("sell"):
                    return self._sell(str(args.get("item", "") or ""), int(args.get("quantity", 1) or 1))
                return self._shop(str(args.get("item", "") or ""), int(args.get("quantity", 1) or 1))
            case "pick_up_items":
                return self._pick_up_items()
            case "use_item":
                from game.menu import forced_party_screen
                from game.state import GameContext
                if self.reader.detect_context() == GameContext.IN_BATTLE or forced_party_screen(self.mgba, self.reader):
                    return self._use_item(args["item"], str(args.get("move", "") or ""), str(args.get("target", "") or ""))
                if str(args["item"]).lower().strip() in ("bicycle", "bike"):
                    return self._use_bicycle()
                return self._field_use_item(args["item"], str(args.get("target", "") or ""), str(args.get("move", "") or ""))
            case "game_corner":
                return self._game_corner(str(args.get("action", "status") or "status"), int(args.get("amount", 0) or 0))
            case "save_game":
                return self._save_game()
            case "safari":
                return self._safari(str(args.get("action", "")), str(args.get("nickname", "") or ""))
            case "give_item":
                return self._give_item(str(args["item"]), str(args.get("pokemon", "") or ""))
            case "switch_pokemon":
                return self._switch_pokemon(str(args["target"]))
            case "challenge_leader":
                return self._challenge_leader()
            case "use_move":
                return self._use_move(args["move"], guard=True)
            case "flee_battle":
                return self._flee_battle()
            case "catch":
                return self._catch(str(args.get("nickname", "") or ""), str(args.get("ball", "") or ""))
            case "enter_name":
                return self._enter_name(str(args["name"]))
            case "grind":
                ab = args.get("auto_battles")              # None = not given: balancing sessions default to autopilot
                return self._grind(int(args.get("level", 0) or 0), bool(args.get("catch", True)),
                                   None if ab is None else int(ab or 0), str(args.get("pokemon") or ""))
            case "train_party":
                return self._train_party()
            case "read_game_state":
                s = self.reader.read_state()
                party_summary = [
                    {"slot": p.slot + 1, "species": p.species_name or f"#{p.species_id}",
                     "level": p.level, "hp": f"{p.current_hp}/{p.max_hp}",
                     "status": "fainted" if p.max_hp and not p.current_hp else p.status, "moves": [m for m in p.move_names if m]}
                    for p in s.party
                ]
                out = {
                    "context": s.context.name, "badges": s.badges,
                    "party": party_summary, "map": place_name((s.map_bank, s.map_id)),
                    "pos": [s.player_x, s.player_y],
                }
                foe = self.reader.read_enemy_lead() if s.context.name == "IN_BATTLE" else None
                if foe:
                    from game.state import shown_name
                    out["foe"] = {"species": shown_name(foe), "level": foe.level, "hp": f"{foe.current_hp}/{foe.max_hp}",
                                  "status": "fainted" if foe.max_hp and not foe.current_hp else foe.status}
                return json.dumps(out)
            case "save_state":
                slot = args.get("slot", 0)
                ok = self.mgba.save_state(slot)
                return f"State saved to slot {slot}." if ok else \
                       f"Save to slot {slot} FAILED (state not written)."
            case "load_state":
                slot = args.get("slot", 0)
                if hasattr(self.mgba, "saved_this_session") and not self.mgba.saved_this_session(slot):
                    return (f"Slot {slot} has no state saved THIS session — loading a leftover file from an older run would reset "
                            "the game. save_state(slot) first (before a gym leader or a risky fight); after a loss you can load it.")
                loaded = self._load_slot(slot)
                return loaded + (self._reroll_after_load(slot) if loaded.startswith("State loaded") else "")
            case "wait_frames":
                # Advance the emulator. The native backend only progresses when
                # frames are stepped, so a real-time sleep would leave the game
                # frozen; tick() advances both backends (native steps frames, the
                # HTTP backend sleeps while its emulator runs on its own).
                # Clamp defensively — a model can ignore the schema's maximum and
                # a huge/negative frame count would freeze the run (HTTP) or fast-
                # forward the game thousands of steps (native).
                asked = int(args.get("frames", 30))
                frames = max(0, min(asked, 120))
                self.mgba.tick(frames)
                return f"Waited {frames} frames." + (f" (120 is the most per call — you asked for {asked}; call it again, or advance_dialog() / the tool you are waiting on.)" if asked > 120 else "")
            case "record_milestone":
                ms_name = args.get("name", "")
                if ms_name not in MILESTONES:
                    return f"Invalid milestone '{ms_name}'. Valid: {', '.join(MILESTONES)}"
                from agent.story import make_done_check
                from knowledge.milestone_evidence import verify, is_verifiable
                ok, why = verify(ms_name, make_done_check(self.reader, self.ltm))
                if not ok:
                    return f"Not recorded: {why}"
                added = self.ltm.add_milestone(ms_name, args.get("note", ""), source="model")
                return (f"Milestone '{ms_name}' {'recorded' if added else 'already recorded'}"
                        + ("" if is_verifiable(ms_name) else " (the game has no signal for this one — taken on your word)") + ".")
            case _:
                return f"Unknown tool: {name}"
