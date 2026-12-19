"""Deterministic filtering, OTT alias matching, and ranking tool.

Separates subscription (flatrate/free/ads) providers strictly from rent/buy stores
so e.g. 'Amazon Video' (rent) never falsely matches 'Amazon Prime Video' (subscription).
"""
import re
from typing import Any
from pydantic import BaseModel, Field


class CandidateItem(BaseModel):
    title: str = Field(description="Exact title of the movie or TV show.")
    tmdb_id: int | None = Field(default=None, description="TMDB numeric ID if known.")
    rating: float = Field(default=0.0, description="TMDB rating out of 10.")
    providers: list[str] = Field(
        default_factory=list,
        description="Subscription / flatrate / free streaming providers (e.g. ['Netflix', 'JioHotstar']).",
    )
    rent_buy_providers: list[str] = Field(
        default_factory=list,
        description="Rent or buy platforms only (e.g. ['Apple TV Store', 'Amazon Video']).",
    )
    buzz_summary: str = Field(default="", description="Short audience/critic buzz summary if fetched.")


# Canonical OTT alias groups for India (IN) & global platforms
OTT_ALIAS_GROUPS: dict[str, list[str]] = {
    "jiohotstar": ["jiohotstar", "hotstar", "disney+ hotstar", "disney plus hotstar", "jiocinema"],
    "netflix": ["netflix", "netflix basic with ads", "netflix standard with ads"],
    "amazon prime video": ["amazon prime video", "prime video", "amazon prime", "prime"],
    "apple tv+": ["apple tv+", "apple tv plus"],
    "zee5": ["zee5", "zee 5"],
    "sony liv": ["sony liv", "sonyliv"],
    "crunchyroll": ["crunchyroll"],
    "mubi": ["mubi"],
    "lionsgate play": ["lionsgate play", "lionsgate"],
}


def _norm_provider(name: str) -> str:
    cleaned = name.strip().lower()
    cleaned = re.sub(r"\s+india$", "", cleaned)
    cleaned = re.sub(r"\s+with\s+ads$", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _canonical_ott(name: str) -> str:
    norm = _norm_provider(name)
    for canonical, aliases in OTT_ALIAS_GROUPS.items():
        if norm == canonical or norm in aliases:
            return canonical
    return norm


def _coerce_provider_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [p.strip() for p in re.split(r"[,;/]", value) if p.strip()]
    if isinstance(value, dict):
        # Defensively handle {flatrate: [...]} dicts if an LLM passes raw provider output
        out: list[str] = []
        for k in ("flatrate", "free", "ads"):
            sub = value.get(k)
            if isinstance(sub, list):
                out.extend(str(x).strip() for x in sub if str(x).strip())
        return out
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return [str(value).strip()]


def _coerce_rating(value: Any) -> float:
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return 0.0


def filter_and_rank_watchlist(
    candidates: list[dict[str, Any]],
    preferred_ott: str | None = None,
    min_rating: float = 7.0,
) -> dict[str, Any]:
    """Deterministically filter and rank watchlist candidates by OTT availability and rating.

    Args:
        candidates: List of CandidateItem dicts (title, tmdb_id, rating, providers, rent_buy_providers, buzz_summary).
        preferred_ott: Optional subscription platform to filter by (e.g. 'Netflix', 'Hotstar', 'Prime').
        min_rating: Minimum TMDB rating (0.0 to 10.0). Defaults to 7.0.
    """
    if not candidates or not isinstance(candidates, list):
        return {
            "error": (
                "No candidates provided. Fetch trending titles and their OTT providers first, "
                "then call filter_and_rank_watchlist."
            )
        }

    try:
        min_r = float(min_rating)
    except (TypeError, ValueError):
        min_r = 7.0

    normalized: list[dict[str, Any]] = []
    available_platforms: set[str] = set()
    for raw in candidates:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        if not title:
            continue
        sub_providers = _coerce_provider_list(raw.get("providers"))
        rb_providers = _coerce_provider_list(raw.get("rent_buy_providers"))
        available_platforms.update(sub_providers)
        rating = _coerce_rating(raw.get("rating"))
        buzz = str(raw.get("buzz_summary") or "").strip()
        # Simple deterministic score: TMDB rating + small bonus for having subscription availability & buzz
        score = round(rating + (0.3 if sub_providers else 0.0) + (0.2 if buzz else 0.0), 2)
        normalized.append(
            {
                "title": title,
                "tmdb_id": raw.get("tmdb_id"),
                "rating": rating,
                "score": score,
                "providers": sub_providers,
                "rent_buy_providers": rb_providers,
                "buzz_summary": buzz,
            }
        )

    if not normalized:
        return {"error": "Candidates list contained no valid items with a 'title'."}

    target_ott = _canonical_ott(preferred_ott) if preferred_ott and preferred_ott.strip() else None

    matches: list[dict[str, Any]] = []
    for item in normalized:
        if item["rating"] < min_r:
            continue
        if target_ott:
            sub_canon = {_canonical_ott(p) for p in item["providers"]}
            if target_ott not in sub_canon:
                continue
        matches.append(item)

    matches.sort(key=lambda x: (x["score"], x["rating"]), reverse=True)
    normalized.sort(key=lambda x: (x["rating"], x["score"]), reverse=True)

    if not matches:
        closest = normalized[0]
        criteria = f"rating >= {min_r}"
        if preferred_ott:
            criteria += f" on subscription '{preferred_ott}'"
        return {
            "matches": [],
            "criteria": criteria,
            "closest_runner_up": closest,
            "available_subscription_platforms": sorted(available_platforms),
            "message": (
                f"No titles matched {criteria}. Closest runner-up is '{closest['title']}' "
                f"(rating {closest['rating']}, providers: {closest['providers'] or 'none'}). "
                f"Subscription platforms seen: {sorted(available_platforms) or 'none'}."
            ),
        }

    return {
        "matches": matches,
        "count": len(matches),
        "criteria": {
            "preferred_ott": preferred_ott,
            "canonical_ott": target_ott,
            "min_rating": min_r,
        },
        "available_subscription_platforms": sorted(available_platforms),
    }
