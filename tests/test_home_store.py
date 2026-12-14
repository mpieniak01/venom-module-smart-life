from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from venom_module_smart_home.home_store import (
    SceneConflict,
    SceneNotFound,
    SceneStore,
    StoredScene,
)


def test_one_time_import_preserves_order_and_values(tmp_path):
    path = tmp_path / "home.sqlite3"
    raw = {
        "work": {
            "name": "Światło do pracy",
            "lights": {"light.main": {"state": "on", "brightness": 1, "color_temp_kelvin": 3000}},
        },
        "evening": {"name": "Wieczór", "entity_id": "scene.external"},
    }
    store = SceneStore(path)
    store.initialize(raw)

    assert store.list() == [StoredScene(scene_id, 1, payload) for scene_id, payload in raw.items()]
    store.update("work", 1, {"name": "Praca", "lights": {"light.main": {"state": "off"}}})
    store.delete("evening", 1)

    reopened = SceneStore(path)
    reopened.initialize(raw)
    assert [row.id for row in reopened.list()] == ["work"]
    assert reopened.get("work").revision == 2
    assert reopened.get("work").definition["name"] == "Praca"
    assert reopened.get("evening") is None


def test_empty_import_is_recorded_and_failed_import_can_be_retried(tmp_path):
    store = SceneStore(tmp_path / "empty.sqlite3")
    store.initialize({})
    store.initialize({"new": {"name": "Nowa"}})
    assert store.list() == []

    store = SceneStore(tmp_path / "rollback.sqlite3")
    with pytest.raises(ValueError):
        store.initialize({"first": {"name": "1"}, "bad": {"value": float("nan")}})
    store.initialize({"first": {"name": "2"}})
    assert store.list() == [StoredScene("first", 1, {"name": "2"})]


def test_crud_checks_revisions_including_after_id_reuse(tmp_path):
    store = SceneStore(tmp_path / "home.sqlite3")
    store.initialize({})
    first = store.create("work", {"name": "Praca"})
    store.create("evening", {"name": "Wieczór"})
    with pytest.raises(SceneConflict):
        store.create("work", {"name": "Inna scena"})
    with pytest.raises(SceneConflict):
        store.delete("work", first.revision + 1)
    store.delete("work", first.revision)
    with pytest.raises(SceneNotFound):
        store.delete("work", first.revision)
    with pytest.raises(SceneNotFound):
        store.update("work", first.revision, {"name": "Stara wersja"})

    recreated = store.create("work", {"name": "Nowa scena"})
    assert recreated.revision > first.revision
    assert [scene.id for scene in store.list()] == ["evening", "work"]
    with pytest.raises(SceneConflict):
        store.update("work", first.revision, {"name": "Stara wersja"})
    updated = store.update("work", recreated.revision, {"name": "Praca"})
    assert updated.revision == recreated.revision + 1
    assert store.get("work") == updated


def test_concurrent_initialization_and_editor_updates(tmp_path):
    path = tmp_path / "home.sqlite3"
    barrier = Barrier(2)

    def import_scenes(name):
        barrier.wait(timeout=5)
        SceneStore(path).initialize({"work": {"name": name}})

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(import_scenes, ["Jeden", "Dwa"]))

    record = SceneStore(path).get("work")
    assert record.revision == 1
    assert record.definition["name"] in {"Jeden", "Dwa"}

    def edit_scene(name):
        barrier.wait(timeout=5)
        try:
            return SceneStore(path).update(record.id, record.revision, {"name": name})
        except SceneConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(edit_scene, ["Pierwsza edycja", "Druga edycja"]))
    edits = [item for item in results if item is not None]
    assert len(edits) == 1
    assert SceneStore(path).get("work") == edits[0]
