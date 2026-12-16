from __future__ import annotations

import sys
from copy import deepcopy
from types import SimpleNamespace

import pytest

from venom_module_smart_home.smart_tv import engine


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.delenv("SMART_TV_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("SMART_TV_LLM_MODEL", raising=False)
    engine.clear_cache()
    yield
    engine.clear_cache()


def title(number, genre="", **kwargs):
    return {
        "id": f"movie-{number}",
        "title": f"Tytuł {number}",
        "available": True,
        "genres": [genre] if genre else [],
        **kwargs,
    }


def ids(library, **kwargs):
    return [t["id"] for t in engine.rank(library, **kwargs)]


def test_cold_start_eligibility_and_neutral_history():
    library = [
        title(1, "Dramat", vote=10, votes=1),
        title(2, "Komedia", vote=8, votes=2000),
    ]
    baseline = engine.rank(library)
    history = [
        title(3, "Dramat", watched=True),
        title(4, "Dramat", available=False),
        title(5, "Komedia", available=False, watched=True, watchlist=True),
    ]
    assert ids(library) == ["movie-2", "movie-1"]
    assert engine.rank(library + history) == baseline
    assert not engine.rank(history)
    assert not engine.rank(library, limit=0)


def test_current_rating_replaces_previous_signal_even_when_unavailable():
    history = title(1, "Dokument", available=False, watched=True, rating=9)
    library = [history, title(2, "Dokument"), title(3, "Komedia")]
    original = deepcopy(library)
    ranked = engine.rank(library)
    assert library == original
    assert ranked[0]["id"] == "movie-2"
    assert history["title"] in ranked[0]["reason"]
    history["rating"] = 1
    assert ids(library)[0] == "movie-3"
    history["rating"] = None
    assert engine.rank(library) == engine.rank(library[1:])


@pytest.mark.parametrize("field", ["keywords", "creators", "genres"])
def test_shared_metadata_explains_high_ratings_only(field):
    shared = {field: ["Astronomia"]}
    rated = title(1, rating=10)
    related = title(2)
    rated.update(shared)
    related.update(shared)
    library = [rated, related, title(3)]
    result = engine.rank(library)
    assert len(result) == 2  # A rating alone also excludes self-recommendations.
    assert "Astronomia" in result[0]["reason"]
    rated["rating"] = 2
    assert all(rated["title"] not in item["reason"] for item in engine.rank(library))


def test_rating_scale_is_adaptive():
    related = title(1, "Przygoda")
    viewer = [title(2, "Przygoda", rating=7), related]
    strict = viewer + [title(i, rating=4) for i in range(3, 10)]
    generous = viewer + [title(i, rating=9) for i in range(3, 10)]
    assert engine.rank(strict)[0]["score"] > engine.rank(generous)[0]["score"]


def test_watchlist_signal_is_weaker_than_rating_and_context_is_temporary():
    library = [
        title(1, "Dramat", watchlist=True, available=False),
        title(2, "Dramat"),
        title(3, "Horror", rating=9),
        title(4, "Horror"),
        title(5, overview="Komedia romantyczna"),
    ]
    assert ids(library)[:2] == ["movie-4", "movie-2"]
    assert ids(library, context="romantyczna")[0] == "movie-5"
    assert ids(library, limit=1) == ["movie-4"]
    library[0]["available"] = True
    assert "listy" in next(t for t in engine.rank(library) if t["id"] == "movie-1")["reason"]


def test_diverse_top_two_outperform_popularity_on_fixed_holdout():
    training = [title(1, "Dokument", rating=9), title(2, "Thriller", rating=9)]
    unseen = [
        title(3, "Romans", vote=9, votes=20000),
        title(4, "Horror", vote=8.5, votes=15000),
        title(5, "Dokument", year=1990),
        title(6, "Dokument", year=1991),
        title(7, "Thriller"),
    ]
    # Equal-interest fixtures: the held-out user likes one representative of each genre.
    held_out = {"Dokument", "Thriller"}

    def recall(ranking):
        found = {row["genres"][0] for row in ranking}
        return len(found & held_out) / len(held_out)

    picks = engine.rank(training + unseen, limit=2)
    popular = sorted(unseen, key=lambda x: x.get("votes", 0), reverse=True)[:2]
    assert recall(picks) == 1 > recall(popular)


def test_local_only_encoder_cache_tracks_model_text_and_profile_deletion(monkeypatch):
    calls = []

    class Encoder:
        def __init__(self, model, **options):
            assert options == {
                "device": "cpu",
                "local_files_only": True,
                "trust_remote_code": False,
            }
            self.name = model

        def encode(self, text, **kwargs):
            calls.append((self.name, text))
            return [1.0, 0.0] if "Kosmos" in text or "Space" in text else [0.0, 1.0]

    monkeypatch.setitem(
        sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=Encoder)
    )
    monkeypatch.setenv("SMART_TV_EMBEDDING_MODEL", "v1")
    library = [title(1, overview="Kosmos", rating=10), title(2, overview="Space"), title(3)]
    assert ids(library)[0] == "movie-2"
    engine.rank(library)
    assert len(calls) == 3
    library[1]["overview"] = "Space flight"
    engine.rank(library, context="Space")
    assert len(calls) == 5
    monkeypatch.setenv("SMART_TV_EMBEDDING_MODEL", "v2")
    engine.rank(library)
    assert len(calls) == 8
    engine.clear_cache()
    engine.rank(library)
    assert len(calls) == 11


def test_optional_llm_only_boosts_words_from_synopsis(monkeypatch, tmp_path):
    model = tmp_path / "model.gguf"
    model.touch()
    monkeypatch.setenv("SMART_TV_LLM_MODEL", str(model))

    def fake_llm(**options):
        assert options["model_path"] == str(model)
        return lambda *a, **k: {"choices": [{"text": "astronomia, inne, fikcja"}]}

    monkeypatch.setitem(sys.modules, "llama_cpp", SimpleNamespace(Llama=fake_llm))
    synopsis = "Astronomia historia"
    library = [title(1, overview=synopsis), title(2, overview="historia astronomia")]
    assert engine.rank(library, context="astronomia")
    assert engine._motifs(str(model), synopsis) == ("astronomia",)
    assert engine._motifs.cache_info().hits == 1


def test_unavailable_models_are_non_fatal(monkeypatch, tmp_path):
    library = [title(1, overview="Nauka"), title(2, "Sport")]
    expected = engine.rank(library, context="Nauka")
    monkeypatch.setenv("SMART_TV_EMBEDDING_MODEL", "offline")
    monkeypatch.setenv("SMART_TV_LLM_MODEL", str(tmp_path / "missing"))
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setitem(sys.modules, "llama_cpp", None)
    assert engine.rank(library, context="Nauka") == expected
    (tmp_path / "missing").touch()
    assert engine.rank(library, context="Nauka") == expected


def test_context_constraints_are_temporary_and_skip_unknown_lengths():
    titles = [title(1, runtime=90), title(2, runtime=91), title(3), title(4, id="tv-4", runtime=40)]
    assert ids(titles, context="film do 90 minut") == ["movie-1"]
    assert ids(titles, context="serial do 1 godziny") == ["tv-4"]
    assert ids(titles, context="mam 30 min") == []
    assert len(ids(titles)) == 4


def test_repeated_motifs_are_preferred_and_reasons_follow_rating_edits():
    history = [
        title(1, "Thriller", title="Devs", rating=8, keywords=["AI"]),
        title(2, "Thriller", title="Ex Machina", rating=9, keywords=["AI"]),
        title(3, "Thriller", rating=9, keywords=["Szpiegostwo"]),
    ]
    candidates = [
        title(4, "Thriller", keywords=["AI"]),
        title(5, "Thriller", keywords=["Szpiegostwo"]),
    ]
    library = history + candidates
    first = engine.rank(library)[0]
    assert first["id"] == "movie-4"
    assert first["reason"] == "Motyw „AI” pojawia się też w „Ex Machina” (9/10) i „Devs” (8/10)."
    history[1]["rating"] = 1
    updated = engine.rank(library)
    assert updated[0]["id"] == "movie-5"
    assert all("Ex Machina" not in t["reason"] for t in updated)
    assert engine._sparse.cache_info().hits >= len(library)
    engine.clear_cache()
    assert engine._sparse.cache_info().currsize == 0


def test_new_releases_skip_irrelevant_catalog_rows_and_refresh_changed_metadata():
    historical = title(1, rating=9, creators=["Alex Garland"], available=False)
    new = title(2, creators=["Alex Garland"])
    titles = [historical, new] + [
        title(i, overview=str(i), available=False) for i in range(3, 3003)
    ]
    assert "Alex Garland" in engine.rank(titles)[0]["reason"]
    assert engine._sparse.cache_info().misses == 1
    new["creators"].clear()
    assert "Alex Garland" not in engine.rank(titles)[0]["reason"]
    assert engine._sparse.cache_info().misses == 2


def test_semantic_vectors_do_not_modify_cached_lexical_content(monkeypatch):
    titles = [title(1, rating=9), title(2)]
    baseline = engine.rank(titles)
    monkeypatch.setenv("SMART_TV_EMBEDDING_MODEL", "local")
    with monkeypatch.context() as patch:
        patch.setattr(engine, "_dense", lambda *_: {"semantic:1": 1.0})
        assert engine.rank(titles)[0]["score"] > baseline[0]["score"]
    monkeypatch.delenv("SMART_TV_EMBEDDING_MODEL")
    assert engine.rank(titles) == baseline


def test_cast_is_neutral_without_explicit_role_ratings():
    source = title(1, rating=10, cast=["A", "B"], available=False)
    candidates = [title(2, cast=["A"]), title(3, cast=["B"]), title(4)]
    neutral = engine.rank([source, *candidates])
    assert len({x["score"] for x in neutral}) == 1
    assert all("występuje" not in x["reason"] for x in neutral)
    source["roles"] = {"A": {"rating": 10}}
    result = engine.rank([source, *candidates])
    assert result[0]["id"] == "movie-2"
    assert "ocena roli to 10/10" in result[0]["reason"]
    assert result[1]["score"] == result[2]["score"]
    source["roles"]["A"]["rating"] = 1
    assert ids([source, *candidates])[-1] == "movie-2"
    source["roles"].clear()
    assert engine.rank([source, *candidates]) == neutral


def test_role_only_and_contradictory_evidence():
    good = title(1, roles={"Actor": {"rating": 10}})
    bad = title(2, roles={"Actor": {"rating": 1}})
    candidate = title(3, cast=["ACTOR"])
    assert ids([good, candidate]) == ["movie-3"]
    assert engine.rank([good, bad, candidate]) == engine.rank([candidate])


def test_same_name_different_tmdb_actor_is_not_a_match():
    source = title(1, roles={"Actor": {"rating": 10}}, cast_ids={"Actor": 11})
    wrong = title(2, cast=["Actor"], cast_ids={"Actor": 12})
    right = title(3, cast=["Actor"], cast_ids={"Actor": 11})
    assert engine.rank([source, wrong]) == engine.rank([wrong])
    assert ids([source, wrong, right])[0] == "movie-3"
