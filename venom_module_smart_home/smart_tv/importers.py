"""Read local Filmweb2Letterboxd and IMDb ratings/list exports without credentials."""

from __future__ import annotations

import csv
import io
import re
from datetime import date

_TV_TYPES = {
    "tv series",
    "tv mini series",
    "tv mini-series",
    "tv special series",
    "tvseries",
    "tvminiseries",
}
_MOVIE_TYPES = {"movie", "short", "tv movie", "tv special", "tv short", "video", "tvmovie"}


def _parse_row(row: dict[str, str], kind: str, watchlist: bool) -> dict:
    imdb = row.get("const") or row.get("imdb id", "")
    if imdb and not re.fullmatch(r"tt[0-9]{7,12}", imdb):
        raise ValueError("invalid_imdb_id")
    title = row.get("title") or row.get("original title", "")
    year = row.get("year", "")
    if (not title and not imdb) or len(title) > 500:
        raise ValueError("invalid_title")
    if year and not re.fullmatch(r"[12][0-9]{3}", year):
        raise ValueError("invalid_year")
    score = row.get("rating10") or row.get("your rating", "")
    if score and not re.fullmatch(r"10|[1-9]", score):
        raise ValueError("invalid_rating")
    when = row.get("watcheddate") or row.get("date rated", "")
    if when:
        when = date.fromisoformat(when).isoformat()
    title_type = row.get("title type", "").lower()
    if title_type:
        detected = "unsupported"
        if title_type in _TV_TYPES:
            detected = "tv"
        elif title_type in _MOVIE_TYPES:
            detected = "movie"
        # An explicit media filter applies even when the row has an exact IMDb ID.
        kind = detected if kind in ("auto", detected) else "unsupported"
    return {
        "title": title,
        "year": int(year) if year else None,
        "kind": kind,
        "imdb_id": imdb,
        "rating": int(score) if score and not watchlist else None,
        "date": when,
        "watchlist": watchlist,
    }


def parse_csv(data: bytes, kind: str, watchlist: bool) -> list[dict]:
    """Accept an explicit list mode so a watchlist never creates a viewing by accident."""
    if kind not in {"auto", "movie", "tv"} or len(data) > 4 * 1024 * 1024 or b"\0" in data:
        raise ValueError("invalid_import")
    stream = io.StringIO(data.decode("utf-8-sig"), newline="")
    header = stream.readline()
    stream.seek(0)
    delimiter = ";" if header.count(";") > header.count(",") else ","
    reader = csv.reader(stream, delimiter=delimiter, strict=True)
    parsed = []
    try:
        columns = [field.strip().lower() for field in next(reader, [])]
        if not {"title", "original title", "const", "imdb id"}.intersection(columns) or len(
            set(columns)
        ) != len(columns):
            raise ValueError("invalid_columns")
        for fields in reader:
            if not fields or not any(field.strip() for field in fields):
                continue
            if len(parsed) >= 10_000:
                raise ValueError("too_many_rows")
            row = dict(zip(columns, (field.strip() for field in fields), strict=True))
            parsed.append(_parse_row(row, kind, watchlist))
    except (csv.Error, ValueError) as exc:
        raise ValueError(f"invalid_csv_line_{reader.line_num}") from exc
    if not parsed:
        raise ValueError("empty_import")
    return parsed
