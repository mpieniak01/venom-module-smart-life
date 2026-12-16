"""Local, deterministic Smart TV scoring. The library is the source of truth for ratings."""

from __future__ import annotations

import logging
import math
import os
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from threading import RLock

logger = logging.getLogger(__name__)
_LOCK = RLock()
# Each feature family has its own cosine space. Large casts cannot swamp a genre.
_FIELDS = {"genres": 0.26, "keywords": 0.27, "creators": 0.16, "countries": 0.03}
_STOP = frozenset(
    "the and for that from with they have jego ich się jest która który gdy ale jak przez "
    "przed już po tym tego oraz nie jako jej też czy kiedy losy podczas".split()
)
Vector = dict[str, float]


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"\w{3,}", text.casefold()) if w not in _STOP]


def _unit(vector: Vector, weight: float = 1.0) -> Vector:
    scale = math.sqrt(weight / (sum(x * x for x in vector.values()) or 1))
    return {key: value * scale for key, value in vector.items()}


def _dot(left: Vector, right: Vector) -> float:
    return sum(value * right.get(key, 0) for key, value in left.items())


@lru_cache(maxsize=1)
def _encoder(model: str):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model, device="cpu", local_files_only=True, trust_remote_code=False)


@lru_cache(maxsize=1024)
def _dense(model: str, text: str) -> Vector:
    values = _encoder(model).encode(text, normalize_embeddings=True, show_progress_bar=False)
    return {f"semantic:{i}": float(x) for i, x in enumerate(values)}


@lru_cache(maxsize=1)
def _llm(model: str):
    from llama_cpp import Llama

    return Llama(model_path=model, n_ctx=2048, n_threads=2, verbose=False)


@lru_cache(maxsize=2048)
def _motifs(model: str, overview: str) -> tuple[str, ...]:
    """Boost only terms present verbatim in the synopsis, never display generated text."""
    prompt = (
        "Wypisz tylko trzy najważniejsze słowa dotyczące tematyki filmu. "
        "Dosłownie skopiuj te słowa z opisu, oddziel przecinkami.\nOpis:\n"
        + overview[:1000]
        + "\nSłowa:"
    )
    result = _llm(model)(prompt, temperature=0, max_tokens=32, stop=["\n"])
    source = set(_words(overview))
    terms = dict.fromkeys(w for w in _words(result["choices"][0]["text"]) if w in source)
    return tuple(terms)[:3]


def clear_cache() -> None:
    """Forget local vectors and model state when deleting the profile or replacing models."""
    with _LOCK:
        for cached in (_sparse, _motifs, _dense, _encoder, _llm):
            cached.cache_clear()


@lru_cache(maxsize=4096)
def _sparse(fields: tuple, year: int | None, overview: str, motifs: tuple) -> Vector:
    """Cache only content. A rating or subscription change never invalidates metadata."""
    vec = {}
    words = []
    for (field, weight), terms in zip(_FIELDS.items(), fields, strict=True):
        normalized = [v.strip().casefold() for v in terms if v.strip()]
        vec.update(_unit(dict.fromkeys((f"{field}:{t}" for t in normalized), 1.0), weight))
        words.extend(normalized)
    if year:
        vec[f"decade:{int(year) // 10}"] = math.sqrt(0.03)
    bow = Counter(_words(" ".join([*words, overview])))
    for word in motifs:
        bow[word] += 2
    vec.update(_unit({f"text:{w}": math.sqrt(n) for w, n in bow.items()}, 0.20))
    return vec


def _vectors(titles: list[dict], context: str) -> tuple[list[Vector], Vector]:
    vectors = []
    texts = []
    model = os.getenv("SMART_TV_LLM_MODEL", "").strip()
    if model and not Path(model).is_file():
        model = ""
    encoder = os.getenv("SMART_TV_EMBEDDING_MODEL", "").strip()
    for item in titles:
        fields = tuple(tuple(item.get(field) or ()) for field in _FIELDS)
        overview = item.get("overview") or ""
        motifs = ()
        if model and overview:
            try:
                motifs = _motifs(model, overview)
            except Exception:
                logger.warning("Smart TV: local LLM unavailable; skipping enrichment")
                model = ""
        vectors.append(_sparse(fields, item.get("year"), overview, motifs))
        if encoder:
            words = [v for field in fields for v in field]
            texts.append(" ".join([item.get("title", ""), *words, overview]).strip())

    query = _unit({f"text:{w}": 1.0 for w in _words(context)})
    if encoder:
        # Apply the semantic channel to the whole library or none of it on failure.
        try:
            dense = [_dense(encoder, text) if text else {} for text in texts]
            query_dense = _dense(encoder, context) if context else {}
        except Exception:
            logger.warning("Smart TV: local encoder unavailable; using lexical vectors")
        else:
            vectors = [
                vec | _unit(embedding, 0.4) for vec, embedding in zip(vectors, dense, strict=True)
            ]
            query.update(_unit(query_dense, 0.4))
    return vectors, query


_REASONS = {
    "keywords": "Motyw „{}” pojawia się też w",
    "creators": "{} jest też wśród twórców",
    "genres": "Gatunek „{}” łączy tę propozycję z",
}
Evidence = dict[str, list[tuple[int, str]]]


def _profile(titles: list[dict], vectors: list[Vector]) -> tuple[Vector, Evidence]:
    # Shrink toward 5.5 for small histories. Keep 1-4 negative and 7-10 positive.
    ratings = [item["rating"] for item in titles if item.get("rating") is not None]
    center = max(4.5, min(6.5, (sum(ratings) + 22) / (len(ratings) + 4)))
    positive: Counter[str] = Counter()
    negative: Counter[str] = Counter()
    evidence: Evidence = {}
    dislikes: Counter[str] = Counter()
    for item, vec in zip(titles, vectors, strict=True):
        rating = item.get("rating")
        if rating is not None:
            signal = (rating - center) / (10 - center if rating >= center else center - 1)
        elif item.get("watchlist") and not item.get("watched"):
            signal = 0.12
        else:
            continue
        target = positive if signal > 0 else negative
        for key, value in vec.items():
            target[key] += abs(signal) * value
            if rating and key.partition(":")[0] in _REASONS:
                if rating >= 7:
                    # Keep only the two strongest examples for a short explanation.
                    examples = evidence.setdefault(key, [])
                    examples.append((rating, item["title"]))
                    examples.sort(reverse=True)
                    del examples[2:]
                elif rating <= 4:
                    dislikes[key] += 1

    # Normalize accumulated evidence, preserving weak signals in a short history.
    profile: Vector = {}
    for sign, channel in ((1, positive), (-1, negative)):
        scale = max(1, math.sqrt(sum(x * x for x in channel.values())))
        for key, value in channel.items():
            profile[key] = profile.get(key, 0) + sign * value / scale
    # Repeated agreement strengthens a motif. Contradictions weaken the inference
    # even if a prolific genre generated a large raw positive signal.
    for key, examples in evidence.items():
        if profile[key] > 0:
            profile[key] *= (1 + 0.25 * (len(examples) - 1)) / (1 + 0.5 * dislikes[key])
    return profile, evidence


def _quality(item: dict) -> float:
    votes = max(0, item.get("votes") or 0)
    # A title with a single perfect vote should not beat a well-established favourite.
    return (votes * (item.get("vote") or 0) + 500 * 6.5) / (votes + 500) / 10


def _reason(item: dict, vec: Vector, profile: Vector, evidence: Evidence) -> str:
    shared = {
        key: value * profile[key]
        for key, value in vec.items()
        if key in evidence and profile[key] > 0
    }
    if shared:
        # A specific connection is more informative than a broad genre.
        key = max(shared, key=lambda k: (not k.startswith("genres:"), shared[k]))
        field, _, value = key.partition(":")
        term = next(v for v in item[field] if v.strip().casefold() == value)
        examples = " i ".join(f"„{name}” ({rating}/10)" for rating, name in evidence[key])
        return f"{_REASONS[field].format(term)} {examples}."
    if item.get("watchlist"):
        return "Z Twojej listy do obejrzenia."
    return "Dostępne na Twoich platformach."


def _constraints(context: str):
    """Keep explicit format and time limits local to this one request."""
    text = context.casefold()
    movie = re.search(r"\b(?:film|filmy|movie|movies)\b", text)
    series = re.search(r"\b(?:serial|seriale|series|serie|odcinek)\b", text)
    kind = "" if bool(movie) == bool(series) else "movie-" if movie else "tv-"
    match = re.search(
        r"\b(?:do|max\.?|maks\.?|maksymalnie|up to|bis zu|mam)\s*(\d{1,3})\s*"
        r"(min(?:ut\w*)?|minutes?|godz\w*|h|hours?|stunden?)\b",
        text,
    )
    minutes = None
    if match:
        minutes = int(match[1]) * (1 if match[2].startswith("min") else 60)
    return kind, minutes


def _role_profile(titles):
    # A film rating never transfers to its cast. One observation per performance.
    ratings = []
    unresolved = {}
    for item in titles:
        for actor, role in item.get("roles", {}).items():
            person_id = role.get("tmdb_person_id") or item.get("cast_ids", {}).get(actor)
            name = actor.strip().casefold()
            if not person_id:
                unresolved.setdefault(name, set())
            ratings.append((person_id, name, role["rating"], item["title"]))

    # Resolve a legacy name only if all known credits agree. Avoid walking every
    # cast list when all saved ratings already identify a person.
    if unresolved:
        for item in titles:
            for label, person_id in item.get("cast_ids", {}).items():
                name = re.sub(r" \[TMDB \d+\]$", "", label).strip().casefold()
                if person_id and name in unresolved:
                    unresolved[name].add(person_id)
        for person_id, name, _, _ in ratings:
            if person_id and name in unresolved:
                unresolved[name].add(person_id)

    observations = {}
    for person_id, name, rating, title in ratings:
        if not person_id and len(unresolved[name]) == 1:
            person_id = next(iter(unresolved[name]))
        observations.setdefault(person_id or name, []).append((rating, title))
    result = {}
    for identity, entries in observations.items():
        # Two neutral pseudo-observations damp isolated ratings.
        strength = sum((rating - 5.5) / 4.5 for rating, _ in entries) / (len(entries) + 2)
        result[identity] = (strength, max(entries))
    return result


def _role_match(item, actors):
    if not actors:
        return 0.0, ""
    matches = []
    seen = set()
    for name in item.get("cast") or []:
        identity = item.get("cast_ids", {}).get(name) or name.strip().casefold()
        if identity in actors and identity not in seen:
            seen.add(identity)
            strength, example = actors[identity]
            matches.append((strength, example, name))
    if not matches:
        return 0.0, ""
    score = 0.16 * max(-1.0, min(1.0, sum(m[0] for m in matches)))
    _, (rating, title), actor = max(matches)
    reason = ""
    if score > 0 and rating >= 7:
        reason = f"{actor} występuje też w „{title}”. Twoja ocena roli to {rating}/10."
    return score, reason


def rank(titles: list[dict], limit: int = 5, context: str = "") -> list[dict]:
    """Rebuild the profile from current signals, including unavailable historical titles."""
    actors = _role_profile(titles)
    kind, minutes = _constraints(context)
    # Skip unavailable or seen rows that carry no preference signal, notably
    # during the second pass over just-released titles.
    relevant = []
    eligible = []
    for item in titles:
        if item.get("rating") is not None or item.get("roles"):
            relevant.append(item)
        elif not item.get("watched"):
            if (
                item.get("available")
                and item["id"].startswith(kind)
                and (minutes is None or 0 < (item.get("runtime") or 0) <= minutes)
            ):
                eligible.append(len(relevant))
            elif not item.get("watchlist"):
                continue
            relevant.append(item)
    titles = relevant
    with _LOCK:
        if not eligible or limit <= 0:
            return []
        vectors, query = _vectors(titles, context.strip())
        profile, evidence = _profile(titles, vectors)
        roles = {i: _role_match(titles[i], actors) for i in eligible}
        scores = {
            i: 0.35 * _quality(titles[i])
            + roles[i][0]
            + _dot(vectors[i], profile)
            + 1.5 * _dot(vectors[i], query)
            for i in eligible
        }
        # Penalize near-duplicates after each selection, retaining secondary interests.
        result = []
        overlap = dict.fromkeys(eligible, 0.0)
        while scores and len(result) < limit:
            best = max(scores, key=lambda i: (scores[i], titles[i]["id"]))
            item, vec = titles[best], vectors[best]
            result.append(
                {
                    **item,
                    "reason": roles[best][1] or _reason(item, vec, profile, evidence),
                    "score": round(scores.pop(best), 6),
                }
            )
            if len(result) == limit:
                break
            for i in scores:
                similarity = _dot(vectors[i], vec)
                if similarity > overlap[i]:
                    scores[i] -= 0.22 * (similarity - overlap[i])
                    overlap[i] = similarity
        return result
