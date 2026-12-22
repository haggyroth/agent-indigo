import copy
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from config import PROGRESS_PATH
from memory.atomic import atomic_write_json

logger = logging.getLogger(__name__)

DEFAULTS = {
    "session_count": 0,   "badges_earned": 0,
    "gyms_beaten": [],    "pokemon_caught": 0,
    "towns_visited": [],  "milestones": [],
    "starter": None,
    "gym_fought": [],      # Gym trainer flags seen set before that Gym's badge (knowledge.sweeps: the Leader's script sets the rest without a fight)
    "run_mode": "",        # the RUN_MODE this journal was played in ("" = from before modes)
    "nuzlocke_id": "",     # which ledger (memory.nuzlocke_ledger) a Nuzlocke run writes to; the ledger itself is never part of the journal, so no load can rewind it
    "total_battles": 0,   "battles_won": 0,
    "battles_lost": 0,
    "battles_fled": 0,    "battles_caught": 0,
    "beat_losses": {},    # story beat -> whiteouts inside it (Silph Co., the Hideout, the Tower…): a 2nd loss raises its level bar and removes "call again to go anyway"
    "league_losses": 0,   # whiteouts in the Elite Four's rooms (the optional LEAGUE_LOSS_RULE raises the recommended levels per loss)
    "league_ending": False,   # True while the credits / soft reset / recap after the Champion are being played out: a run resumed from inside them must finish them (game.league_ending)
    "saved_badges": None, "saved_battles": 0,    # badges / battles when the game was last saved to the cartridge (save_game)
    "gym_losses": {},     # {"bank/id": party level total} — a blackout inside a gym blocks challenge_leader until the team grows (main._handle_blackout)
    "hidden_taken": [],   # "bank/id/x/y" hidden-item tiles already searched (overworld._pick_hidden_here)
    "pc_visited": [],     # "bank,id" towns whose Pokémon Center was visited on first arrival (nav._maybe_visit_new_town)
    "model_milestones": [],  # milestones the MODEL recorded by hand (record_milestone), not derived from the game — startup drops any the cartridge contradicts (#379)
    "partner_species": [],    # national numbers link_trade brought in: the Pokédex keeps no origin, and "Gotta Catch 'em All" asks for no external trades
    "dex_owned": 0,       # Kanto species caught as last read (the eval goals and the scorecard read the journal, not the emulator)
    "achievements": 0,    # RetroAchievements of the LeafGreen set unlocked as last read ('yes' only — knowledge/ra_progress.py; local tracking, #358)
    "achievement_points": 0,   # their points (of 781)
    "ra_latched": [],     # achievement ids seen earned whose evidence does not last (knowledge.ra_progress.TRANSIENT: berries regrow, Selphy asks again)
    "shop_broke_at": None,  # money at the last shop() visit that bought nothing for lack of funds (readiness stays quiet until richer)
}

# Keys that were once part of the schema and are deliberately dropped on load. Any OTHER key found in the file is kept: a
# feature that stores state in ltm.data without declaring it here used to lose it on the next load (gym_losses & co, #371).
RETIRED_KEYS = frozenset({"key_items_obtained", "notes"})        # notes: one "name: note" per milestone, never read by anything (#474)

class LongTermMemory:
    def __init__(self, path=None):
        # path overrides the default progress.json — the eval harness points it at
        # a scratch file so a scenario never mutates the real long-term memory.
        self.path = Path(path or PROGRESS_PATH)
        self.data = self._load()

    def _set_aside(self, why) -> dict:
        """A progress file that cannot be used must never crash startup: rename it aside (keeping it for forensics) and start from DEFAULTS."""
        bak = self.path.with_name(f"{self.path.name}.corrupt-{datetime.now().strftime('%Y%m%d-%H%M%S')}.bak")
        try:
            os.replace(self.path, bak)
            logger.warning("%s was unusable (%s); moved to %s, starting fresh.", self.path.name, why, bak.name)
        except OSError:
            logger.warning("%s was unusable (%s) and could not be renamed; starting fresh.", self.path.name, why)
        return copy.deepcopy(DEFAULTS)

    def _load(self) -> dict:
        if not self.path.exists():
            return copy.deepcopy(DEFAULTS)
        try:
            with open(self.path) as f:
                saved = json.load(f)
        except (json.JSONDecodeError, ValueError, OSError) as e:
            return self._set_aside(e)                             # truncated / corrupt (the recovery path for a crash mid-save before the atomic writer)
        if not isinstance(saved, dict):                           # valid JSON that is not an object (`null`, `[]`): `{**DEFAULTS, **saved}` would raise TypeError (#474)
            return self._set_aside(f"it holds {type(saved).__name__}, not an object")
        # deepcopy so absent keys don't alias DEFAULTS' mutable lists
        data = {**copy.deepcopy(DEFAULTS), **saved}
        # Drop only keys explicitly retired from the schema; keep everything else so undeclared keys are never lost.
        data = {k: v for k, v in data.items() if k not in RETIRED_KEYS}
        # A declared key holding the wrong kind of value (a hand edit, an old schema) would crash the first `.append` / `+= 1` on it: take the default for that key instead.
        for k, default in DEFAULTS.items():
            if default is not None and not isinstance(data[k], type(default)):
                if k == "pokemon_caught" and isinstance(data[k], list):          # the old schema stored the list itself
                    data[k] = len(data[k])
                    continue
                logger.warning("%s: %r holds %s, expected %s: using the default", self.path.name, k, type(data[k]).__name__, type(default).__name__)
                data[k] = copy.deepcopy(default)
        return data

    def save(self):
        """Atomic write (memory/atomic.py): the old file survives until the rename, so a crash mid-save can never leave a truncated progress.json."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.path, self.data, indent=2)

    def add_badge(self, gym_name: str):
        if gym_name not in self.data["gyms_beaten"]:
            self.data["gyms_beaten"].append(gym_name)
            self.data["badges_earned"] = len(self.data["gyms_beaten"])
            self.save()

    def reconcile_badges_authoritative(self, badge_bits: int) -> dict:
        """Sync LTM's badge state to EXACTLY match the live save's bitmask — adopting
        badges the save has that LTM is missing AND dropping any LTM claims that the
        save does NOT back up. Use ONLY at STARTUP: a journal from a prior run can get
        ahead of the cartridge you're now testing with, and the agent then deadlocks
        (it thinks a gym is beaten, heads for the next town, but the game's guard NPC
        blocks it and marches it back to the un-beaten gym). Non-gym milestones
        (starter_chosen, …) are untouched. Returns {'adopted': [...], 'dropped': [...]}.

        Mid-session the badge milestones are adopted one at a time by the main loop so a
        load_state() retry (RAM regresses) never un-earns a real badge.
        """
        from knowledge.leafgreen_data import badges_in_bitmask, BADGE_BIT_MILESTONE
        live = badges_in_bitmask(badge_bits)
        live_leaders = [leader for _b, leader, _m in live if leader]
        live_milestones = {m for _b, _l, m in live if m}
        gym_milestones = set(BADGE_BIT_MILESTONE.values())

        adopted: list[str] = []
        dropped: list[str] = []
        # Drop gym progress the cartridge doesn't back up.
        for leader in list(self.data["gyms_beaten"]):
            if leader not in live_leaders:
                self.data["gyms_beaten"].remove(leader)
                dropped.append(leader)
        for ms in list(self.data["milestones"]):
            if ms in gym_milestones and ms not in live_milestones:
                self.data["milestones"].remove(ms)
                dropped.append(ms)
        # Adopt anything the cartridge has that we're missing.
        for _b, leader, ms in live:
            if leader and leader not in self.data["gyms_beaten"]:
                self.data["gyms_beaten"].append(leader)
                adopted.append(leader)
            if ms and ms not in self.data["milestones"]:
                self.data["milestones"].append(ms)
                adopted.append(ms)
        self.data["badges_earned"] = len(self.data["gyms_beaten"])
        if adopted or dropped:
            self.save()
        return {"adopted": adopted, "dropped": dropped}

    def add_milestone(self, name: str, note: str = "", source: str = "derived") -> bool:
        """Record a milestone. `source="model"` marks one the model asserted by hand (record_milestone), `source="game"` one a game flag proved (adopt_proven_milestones), so startup can re-check it against the cartridge."""
        if name in self.data["milestones"]:
            return False
        self.data["milestones"].append(name)
        if source in ("model", "game"):
            self.data.setdefault("model_milestones", []).append(name)
        self.save()
        return True

    def adopt_proven_milestones(self, check) -> list[str]:
        """Record every milestone the live game proves (knowledge/milestone_evidence.py) and the journal lacks, so the story phase does not wait for the model to call
        record_milestone: a run that had Cut but never recorded it was told in Vermilion that it was stuck. Badges are left to the main loop, which celebrates each one."""
        from knowledge.milestone_evidence import EVIDENCE
        added = [ms for ms, specs in EVIDENCE.items()
                 if ms not in self.data["milestones"] and specs[0][0] != "badge" and any(check(s) for s in specs)]
        for ms in added:
            self.add_milestone(ms, "from the game", source="game")
        return added

    def reconcile_model_milestones(self, check) -> list[str]:
        """Drop the milestones recorded by hand or from the live game that the loaded cartridge contradicts (an older save, a wrong claim). `check(spec) -> bool` is the
        story chain's done-check; milestones with no RAM evidence are kept. Returns what was dropped."""
        from knowledge.milestone_evidence import verify
        dropped = []
        for ms in list(self.data.get("model_milestones", [])):
            if not verify(ms, check)[0]:
                dropped.append(ms)
                self.data["model_milestones"].remove(ms)
                if ms in self.data["milestones"]:
                    self.data["milestones"].remove(ms)
        if dropped:
            self.save()
        return dropped

    def add_beat_loss(self, key: str) -> int:
        """One more whiteout inside story beat `key`'s area; returns the running count."""
        losses = self.data.setdefault("beat_losses", {})
        losses[key] = int(losses.get(key, 0)) + 1
        self.save()
        return losses[key]

    def beat_losses(self, key: str) -> int:
        return int((self.data.get("beat_losses") or {}).get(key, 0))

    def add_league_loss(self) -> int:
        """One more whiteout in the Elite Four's rooms; returns the running count."""
        self.data["league_losses"] = int(self.data.get("league_losses", 0)) + 1
        self.save()
        return self.data["league_losses"]

    def add_town(self, town_name: str) -> bool:
        if town_name in self.data["towns_visited"]:
            return False
        self.data["towns_visited"].append(town_name)
        self.save()
        return True

    def start_fresh(self) -> Path | None:
        """A NEW GAME starts with a blank journal: a progress.json left over from an earlier run still lists milestones (delivered_oaks_parcel, beat_brock…) that the story chain reads as
        'done', so quest('new_game') would answer "already done" at the title screen. Backs the old file up next to it (progress.json.pre-newgame-<time>.bak) and resets to DEFAULTS.
        Returns the backup path (None when there was nothing to back up)."""
        backup = None
        if self.path.exists():
            backup = self.path.with_name(f"{self.path.name}.pre-newgame-{datetime.now().strftime('%Y%m%d-%H%M%S')}.bak")
            try:
                os.replace(self.path, backup)
            except OSError:
                logger.warning("could not back up %s before a new game; overwriting it", self.path.name)
                backup = None
        self.data = copy.deepcopy(DEFAULTS)
        self.save()
        return backup

    def new_session(self):
        self.data["session_count"] += 1
        self.save()
