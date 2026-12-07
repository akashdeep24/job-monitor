"""Shared keyword, experience, and location filtering for both discovery sources.

AI classification is intentionally not used. Keyword rules decide relevance.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.config import SearchProfile, Settings
from app.schemas.job import RawOpportunity

# Same city. Matching either name excludes the opportunity when that city is configured.
_GURGAON_NAMES = {"gurgaon", "gurugram"}

_INDIA_PLACES: list[tuple[str, str]] = [
    ("new delhi", "New Delhi"),
    ("navi mumbai", "Navi Mumbai"),
    ("bangalore", "Bangalore"),
    ("bengaluru", "Bengaluru"),
    ("hyderabad", "Hyderabad"),
    ("mumbai", "Mumbai"),
    ("chennai", "Chennai"),
    ("kolkata", "Kolkata"),
    ("ahmedabad", "Ahmedabad"),
    ("chandigarh", "Chandigarh"),
    ("coimbatore", "Coimbatore"),
    ("thiruvananthapuram", "Thiruvananthapuram"),
    ("visakhapatnam", "Visakhapatnam"),
    ("vadodara", "Vadodara"),
    ("lucknow", "Lucknow"),
    ("indore", "Indore"),
    ("jaipur", "Jaipur"),
    ("nagpur", "Nagpur"),
    ("bhopal", "Bhopal"),
    ("noida", "Noida"),
    ("pune", "Pune"),
    ("surat", "Surat"),
    ("kochi", "Kochi"),
    ("delhi", "Delhi"),
    ("india", "India"),
]

_RANGE_WITH_UNIT = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:-|–|—|to)\s*(\d+(?:\.\d+)?)\s*\+?\s*(?:years|yrs|yoe)\b",
    re.IGNORECASE,
)
_RANGE_AFTER_LABEL = re.compile(
    r"(?:experience|exp\.?|yoe)\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*(?:-|–|—|to)\s*(\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)
_PLUS_YEARS = re.compile(
    r"(\d+(?:\.\d+)?)\s*\+\s*(?:years|yrs|yoe)\b",
    re.IGNORECASE,
)
_MIN_YEARS = re.compile(
    r"(?:min(?:imum)?|at least)\s*(\d+(?:\.\d+)?)\s*(?:years|yrs|yoe)\b",
    re.IGNORECASE,
)
_UP_TO_YEARS = re.compile(
    r"(?:up to|max(?:imum)?)\s*(\d+(?:\.\d+)?)\s*(?:years|yrs|yoe)\b",
    re.IGNORECASE,
)
_SINGLE_YEARS = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:years|yrs|yoe)\b",
    re.IGNORECASE,
)
_REMOTE = re.compile(r"\b(remote|wfh|work from home)\b", re.IGNORECASE)
_NOT_REMOTE = re.compile(r"\b(?:not|no|non)[\s-]+remote\b", re.IGNORECASE)
_HYBRID = re.compile(r"\bhybrid\b", re.IGNORECASE)
_FRESHER = re.compile(r"\b(fresher|freshers|intern|internship)\b", re.IGNORECASE)
_NOT_FRESHER = re.compile(
    r"\b(?:no|not|non)[\s-]+(?:for\s+)?(?:freshers?|interns?|internship)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class FilterDecision:
    accept: bool
    reason: str
    title: str | None
    experience: str
    location: str


@dataclass(frozen=True)
class ExperienceRequirement:
    low: float
    high: float | None
    raw: str


def normalize_text(value: str) -> str:
    text = value.lower()
    text = text.replace("full-stack", "full stack").replace("fullstack", "full stack")
    text = text.replace("back-end", "backend").replace("back end", "backend")
    text = re.sub(r"\s+", " ", text)
    return text


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    words = phrase.split()
    parts = [re.escape(word) for word in words[:-1]]
    last = re.escape(words[-1])
    last_pattern = last if words[-1].endswith("s") else last + r"s?"
    parts.append(last_pattern)
    return re.compile(r"\b" + r"\s+".join(parts) + r"\b", re.IGNORECASE)


def phrase_in_text(phrase: str, text: str) -> bool:
    normalized_phrase = normalize_text(phrase)
    normalized_text = normalize_text(text)
    if not normalized_phrase:
        return False
    if _phrase_pattern(normalized_phrase).search(normalized_text):
        return True
    swapped = None
    if "developer" in normalized_phrase:
        swapped = normalized_phrase.replace("developer", "engineer")
    elif "engineer" in normalized_phrase:
        swapped = normalized_phrase.replace("engineer", "developer")
    if swapped and _phrase_pattern(swapped).search(normalized_text):
        return True
    return False


def match_job_title(text: str, titles: list[str]) -> str | None:
    """Return the longest configured title that appears in the text.

    A seniority prefix is not added unless the text itself contains it.
    """
    ordered = sorted(titles, key=len, reverse=True)
    for title in ordered:
        if phrase_in_text(title, text):
            return title
    for title in ordered:
        short = re.sub(r"^(senior|junior|lead)\s+", "", title, flags=re.IGNORECASE).strip()
        if short and short.lower() != title.lower() and phrase_in_text(short, text):
            return short
    return None


def parse_experience(text: str) -> ExperienceRequirement | None:
    if not text or not text.strip():
        return None
    for pattern in (_RANGE_WITH_UNIT, _RANGE_AFTER_LABEL):
        match = pattern.search(text)
        if match:
            low = float(match.group(1))
            high = float(match.group(2))
            if low > high:
                low, high = high, low
            return ExperienceRequirement(low=low, high=high, raw=_clean_raw(match.group(0)))
    match = _PLUS_YEARS.search(text) or _MIN_YEARS.search(text)
    if match:
        return ExperienceRequirement(
            low=float(match.group(1)),
            high=None,
            raw=_clean_raw(match.group(0)),
        )
    match = _UP_TO_YEARS.search(text)
    if match:
        return ExperienceRequirement(low=0, high=float(match.group(1)), raw=_clean_raw(match.group(0)))
    match = _SINGLE_YEARS.search(text)
    if match:
        years = float(match.group(1))
        return ExperienceRequirement(low=years, high=years, raw=_clean_raw(match.group(0)))
    return None


def _clean_raw(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def experience_overlaps(requirement: ExperienceRequirement, minimum: float, maximum: float) -> bool:
    high = requirement.high if requirement.high is not None else 100.0
    return not (high < minimum or requirement.low > maximum)


def excluded_terms(names: list[str]) -> list[str]:
    terms: list[str] = []
    for name in names:
        key = name.strip().lower()
        if not key:
            continue
        terms.append(key)
        if key in _GURGAON_NAMES:
            terms.extend(sorted(_GURGAON_NAMES))
    unique: list[str] = []
    for term in terms:
        if term not in unique:
            unique.append(term)
    return unique


def _term_present(term: str, text: str) -> bool:
    return re.search(rf"\b{re.escape(term)}\b", text, flags=re.IGNORECASE) is not None


class FilteringService:
    def __init__(self, profile: SearchProfile, settings: Settings):
        self.profile = profile
        self.settings = settings
        self._excluded = excluded_terms(settings.excluded_location_names())

    def evaluate(self, draft: RawOpportunity) -> FilterDecision:
        combined = "\n".join(
            part
            for part in (
                draft.title,
                draft.company,
                draft.location,
                draft.experience,
                draft.description,
            )
            if part
        )
        matched_title = match_job_title(combined, self.profile.job_titles)
        if matched_title is None:
            return FilterDecision(
                accept=False,
                reason="title_not_relevant",
                title=draft.title,
                experience="unspecified",
                location="unknown",
            )

        title = _display_title(draft.title, matched_title)
        experience_label, experience_ok, experience_reason = self._experience_decision(combined)
        if not experience_ok:
            return FilterDecision(
                accept=False,
                reason=experience_reason,
                title=title,
                experience=experience_label,
                location=self._location_label(combined),
            )

        allowed, location_label, location_reason = self._location_decision(combined)
        if not allowed:
            return FilterDecision(
                accept=False,
                reason=location_reason,
                title=title,
                experience=experience_label,
                location=location_label,
            )

        return FilterDecision(
            accept=True,
            reason="relevant",
            title=title,
            experience=experience_label,
            location=location_label,
        )

    def _experience_decision(self, text: str) -> tuple[str, bool, str]:
        requirement = parse_experience(text)
        if requirement is None:
            if _FRESHER.search(text) and not _NOT_FRESHER.search(text):
                return "fresher", False, "experience_out_of_range"
            return "unspecified", True, "experience_unspecified"
        if experience_overlaps(requirement, self.settings.min_experience, self.settings.max_experience):
            return requirement.raw, True, "experience_ok"
        return requirement.raw, False, "experience_out_of_range"

    def _location_decision(self, text: str) -> tuple[bool, str, str]:
        remote = _is_remote(text)
        hybrid = _HYBRID.search(text) is not None
        hit = self._excluded_hit(text)
        if hit and not (remote and not hybrid):
            return False, _title_case(hit), "excluded_location"
        if hit and remote and not hybrid:
            # Remote role. A Gurgaon headquarters mention does not exclude it.
            return True, self._location_label(text, prefer_remote=True), "remote_allowed"
        if remote and not self.settings.remote_enabled and not self._india_cities(text):
            return False, "Remote", "remote_disabled"
        return True, self._location_label(text), "location_ok"

    def _excluded_hit(self, text: str) -> str | None:
        for term in self._excluded:
            if _term_present(term, text):
                return term
        return None

    def _india_cities(self, text: str) -> list[str]:
        found: list[str] = []
        remaining = text.lower()
        for needle, label in _INDIA_PLACES:
            if needle == "india":
                continue
            if _term_present(needle, remaining) and label not in found:
                found.append(label)
                remaining = re.sub(rf"\b{re.escape(needle)}\b", " ", remaining, flags=re.IGNORECASE)
        return found

    def _location_label(self, text: str, prefer_remote: bool = False) -> str:
        remote = prefer_remote or _is_remote(text)
        cities = [city for city in self._india_cities(text) if city.lower() not in _GURGAON_NAMES]
        india_mentioned = _term_present("india", text)
        if remote:
            if cities:
                return f"Remote – {', '.join(cities[:2])}"
            if india_mentioned or prefer_remote:
                return "Remote – India"
            return "Remote"
        if cities:
            return ", ".join(cities[:2])
        if india_mentioned:
            return "India"
        return "unknown"


def _is_remote(text: str) -> bool:
    if _NOT_REMOTE.search(text):
        return False
    return _REMOTE.search(text) is not None


def _display_title(extracted: str | None, matched: str) -> str:
    if extracted:
        cleaned = re.sub(r"\s*\|\s*LinkedIn\s*$", "", extracted, flags=re.IGNORECASE).strip()
        lowered = cleaned.lower()
        if (
            cleaned
            and len(cleaned) <= 80
            and "http" not in lowered
            and "linkedin" not in lowered
            and phrase_in_text(matched, cleaned)
        ):
            return cleaned
    return matched


def _title_case(value: str) -> str:
    return " ".join(part.capitalize() for part in value.split())
