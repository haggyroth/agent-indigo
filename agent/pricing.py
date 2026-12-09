"""What a run cost in dollars (dependency-free). No endpoint says: Ollama's /v1 and native chat replies, headers and /api/show carry token counts and nothing else
(checked live 2026-12-09), and OpenAI-compatible servers in general report usage, not price. So the cost is computed from the token counts at the provider's published rates.

Rates are dollars per MILLION tokens: (input, cached input, output). Ollama Cloud publishes its table at ollama.com/pricing (per-token billing since 2026-08-31); a few models there
have a cheaper OFF-PEAK rate, which the page states as "outside 12:00 and 18:00 UTC on weekdays and all day on weekends" — read here as: PEAK = weekdays 12:00-18:00 UTC, an inference
from that wording. Any other provider (or a changed rate) is set with PRICE_INPUT_PER_M / PRICE_OUTPUT_PER_M (+ PRICE_CACHED_PER_M), which win over the table."""
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class Rates:
    input: float
    cached: float
    output: float
    off_peak: "Rates | None" = None
    source: str = ""


# Ollama Cloud, ollama.com/pricing (read 2026-12-09), keyed by the model name before the ":tag". gemma4's row is the family's; the page lists no row for the "31b" tag itself.
OLLAMA_CLOUD: dict[str, Rates] = {
    "deepseek-v4.1-flash": Rates(0.30, 0.006, 1.20, Rates(0.15, 0.003, 0.60), "Ollama Cloud"),
    "deepseek-v4-pro": Rates(1.32, 0.044, 3.96, Rates(0.66, 0.022, 1.98), "Ollama Cloud"),
    "glm-5.3-flash": Rates(0.15, 0.03, 0.50, None, "Ollama Cloud"),
    "gemma4": Rates(0.14, 0.05, 0.40, None, "Ollama Cloud (gemma4 family row)"),
}


def is_peak(when: datetime) -> bool:
    """Weekdays 12:00-18:00 UTC (Ollama's stated off-peak window is everything else)."""
    t = when.astimezone(timezone.utc)
    return t.weekday() < 5 and 12 <= t.hour < 18


def resolve(model: str, base_url: str = "", input_per_m: float = -1.0, output_per_m: float = -1.0, cached_per_m: float = -1.0) -> tuple[Rates | None, str]:
    """(rates, note): the rates to bill `model` at, or (None, why) when there are none.
    An explicit PRICE_* override wins; a local endpoint is free; a model in the Ollama Cloud table uses it; anything else has no price."""
    if input_per_m >= 0 and output_per_m >= 0:
        return Rates(input_per_m, input_per_m if cached_per_m < 0 else cached_per_m, output_per_m, None, "PRICE_* override"), ""
    name = (model or "").lower()
    base = name.split(":")[0].split("/")[-1]
    if base in OLLAMA_CLOUD and ("cloud" in name or "ollama.com" in (base_url or "")):
        return OLLAMA_CLOUD[base], ""
    host = (base_url or "").split("//")[-1].split("/")[0].split(":")[0]
    if host in ("localhost", "127.0.0.1", "::1", "[::1]") and "cloud" not in name:
        return Rates(0.0, 0.0, 0.0, None, "local"), ""
    return None, f"no price known for {model or 'this model'} — set PRICE_INPUT_PER_M and PRICE_OUTPUT_PER_M (dollars per million tokens)"


def call_cost(rates: Rates | None, prompt: int, completion: int, cached: int = 0, when: datetime | None = None) -> float:
    """Dollars for one call. `cached` prompt tokens bill at the cached rate, the rest of the prompt at the input rate."""
    if rates is None:
        return 0.0
    r = rates.off_peak if rates.off_peak is not None and not is_peak(when or datetime.now(timezone.utc)) else rates
    cached = max(0, min(cached or 0, prompt))
    return ((prompt - cached) * r.input + cached * r.cached + max(0, completion) * r.output) / 1_000_000


def money(usd: float | None) -> str:
    """'$0.0123' for a cost, 'n/a' when none could be worked out. Small costs keep four decimals so a cheap run is not shown as $0.00."""
    if usd is None:
        return "n/a"
    return f"${usd:,.2f}" if usd >= 1 else f"${usd:.4f}"
