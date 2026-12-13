"""What a Nuzlocke run can never take back: which areas used their encounter, who died, and whether the run is over.

One file per run, logs/nuzlocke/<run id>.json. The journal (memory.long_term) holds only the run id: checkpoints snapshot the journal and RESUME restores it, so a ledger kept inside it would be
rewound with the game — a death undone by loading a state. Nothing here has a remove or undo."""
import json
import uuid
from datetime import datetime
from pathlib import Path

from memory.atomic import atomic_write_json


def new_run_id() -> str:
    return f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"


class NuzlockeLedger:
    def __init__(self, run_id: str, root):
        self.path = Path(root) / f"{run_id}.json"
        self.data = {"id": run_id, "started": False, "over": "", "areas": {}, "deaths": {}}
        if self.path.exists():
            # No "start fresh if unreadable" here (unlike the journal): that would silently bring the dead back and reopen every area.
            self.data.update(json.loads(self.path.read_text()))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.path, self.data, indent=2)

    # ── the latches ──
    @property
    def started(self) -> bool:
        """True from the first Poké Balls: the rules count from there."""
        return self.data["started"]

    def start(self) -> None:
        if not self.data["started"]:
            self.data["started"] = True
            self.save()

    @property
    def over(self) -> str:
        """Why the run ended ('' while it is alive)."""
        return self.data["over"]

    def end(self, why: str) -> None:
        if not self.data["over"]:
            self.data["over"] = why
            self.save()

    # ── encounters ──
    def encounter(self, area: str) -> dict | None:
        return self.data["areas"].get(area)

    def record_encounter(self, area: str, pid: int, species: str, level: int) -> None:
        if area not in self.data["areas"]:
            self.data["areas"][area] = {"pid": pid, "species": species, "level": level, "caught": False}
            self.save()

    def mark_caught(self, area: str, pid: int) -> None:
        rec = self.data["areas"].get(area)
        if rec and rec["pid"] == pid and not rec["caught"]:
            rec["caught"] = True
            self.save()

    # ── deaths (keyed by personality value: it survives boxing, nicknames and evolution) ──
    def is_dead(self, pid: int) -> bool:
        return str(pid) in self.data["deaths"]

    def record_death(self, pid: int, name: str, species: str, level: int, area: str) -> bool:
        """True when this is news."""
        if self.is_dead(pid):
            return False
        self.data["deaths"][str(pid)] = {"name": name, "species": species, "level": level, "area": area}
        self.save()
        return True

    @property
    def deaths(self) -> list[dict]:
        return list(self.data["deaths"].values())
