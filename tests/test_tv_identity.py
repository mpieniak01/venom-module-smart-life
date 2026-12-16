"""Regression tests for Smart TV role identity and explicit IMDb media filters."""

import asyncio

import pytest

from venom_module_smart_home.smart_tv import engine, store, tmdb
from venom_module_smart_home.smart_tv.importers import parse_csv


def _candidate(key, person_id, name="Actor"):
    return {
        "id": f"movie-{key}",
        "title": f"Film {key}",
        "available": True,
        "cast": [name],
        "cast_ids": {name: person_id},
    }


def test_same_name_in_one_cast_survives_storage_and_drives_independent_scores(tmp_path):
    credits = [
        {"id": 11, "name": "Actor", "character": "Alan"},
        {"id": 12, "name": "Actor", "character": "Betty"},
        {"id": 11, "name": "Actor", "character": "Carol"},
        {"name": "Support"},
        {},
    ]
    title = tmdb._metadata(
        {
            "id": 1,
            "title": "Source",
            "credits": {"cast": credits},
            "watch/providers": {"results": {}},
        },
        "movie",
    )
    first, second, extra = title["cast"]
    assert extra == "Support"
    assert title["cast_ids"] == {first: 11, second: 12}
    assert title["characters"] == {first: "Alan / Carol", second: "Betty"}
    with store.database(tmp_path / "roles.sqlite", write=True) as db:
        store.save(db, title)
        store.rate_role(db, title["id"], first, 10)
        store.rate_role(db, title["id"], second, 1)
        (source,) = store.library(db)
    assert source["roles"][first]["tmdb_person_id"] == 11
    assert source["roles"][second]["tmdb_person_id"] == 12
    ranked = engine.rank([source, _candidate(2, 11), _candidate(3, 12), _candidate(4, 13)])
    assert [row["id"] for row in ranked] == ["movie-2", "movie-4", "movie-3"]
    assert ranked[0]["score"] > ranked[1]["score"] > ranked[2]["score"]


def test_opposite_ratings_for_same_person_cancel_under_different_names():
    a = dict(_candidate(1, 11), roles={"Actor": {"rating": 10}})
    b = dict(_candidate(2, 11, "Alias"), roles={"Alias": {"rating": 1}})
    candidate = _candidate(3, 11)
    assert engine.rank([a, b, candidate]) == engine.rank([candidate])


def test_legacy_name_fallback_requires_unique_person():
    old = {"title": "Old", "roles": {"Actor": {"rating": 10}}}
    candidate = _candidate(2, 11)
    assert "10/10" in engine.rank([old, candidate])[0]["reason"]
    other = _candidate(3, 12)
    assert engine.rank([old, candidate, other]) == engine.rank([candidate, other])
    old.update(tmdb._cast([{"name": "Actor", "id": 11}, {"name": "Actor", "id": 12}]))
    assert engine.rank([old, candidate]) == engine.rank([candidate])


@pytest.mark.parametrize(("kind", "other"), [("movie", "TV Series"), ("tv", "Movie")])
def test_explicit_import_kind_excludes_conflicting_imdb_ids(kind, other):
    (row,) = parse_csv(f"Const,Title Type\ntt7654321,{other}\n".encode(), kind, False)
    assert row["kind"] == "unsupported"
    assert asyncio.run(tmdb.TMDB("unused").resolve(row)) is None
    assert parse_csv(b"Title\nExample", kind, False)[0]["kind"] == kind
    assert parse_csv(b"Title,Title Type\nExample,", kind, False)[0]["kind"] == kind
