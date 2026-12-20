import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";

import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createElement } from "react";

const require = createRequire(import.meta.url);
const { SmartTV } = require("../../../web-next/optional-modules/venom-module-smart-life/smart-tv/index.tsx");
const { default: SmartHomePage } = require("../../../web-next/optional-modules/venom-module-smart-life/page.tsx");

function library() {
  const title = {
    id: "tv-42", title: "Devs", year: 2020, genres: ["Sci-fi"], rating: null, watched: false,
    watchlist: false, available: true, offers: [{ provider_id: 8, kind: "flatrate" }],
  };
  return {
    providers: [{ id: 8, name: "Platform A" }], subscriptions: [8], configured: true,
    recommendations: [title], history: [], watchlist: [], catalog: [title], new: [],
    stale: false, updating: false, scene_available: true,
  };
}

function mount(t, data, onRequest) {
  t.after(cleanup);
  t.mock.method(globalThis, "fetch", async (path, { method, body }) => {
    if (path.endsWith("/state?compact=true")) return Response.json(data);
    if (path.endsWith("/downloads") && method === "GET") {
      return Response.json(data.stats ?? { status: "waiting", paused: false });
    }
    return Response.json(onRequest(method, path.split("/smart-tv/")[1], JSON.parse(body ?? "{}")) ?? {});
  });
  render(createElement(SmartTV, { language: "pl", deviceId: "media_player.tv" }));
}

test("Smart TV loads its library only on opening the area and does not require Home Assistant", async t => {
  t.after(cleanup);
  let reads = 0;
  t.mock.method(globalThis, "fetch", async path => {
    if (path.endsWith("/capabilities")) return Response.json({ enabled: path.endsWith("/smart-tv/capabilities") });
    if (path.endsWith("/smart-tv/state?compact=true")) {
      reads += 1;
      return Response.json(library());
    }
    return Response.json({}, { status: 502 });
  });
  render(createElement(SmartHomePage));
  const tab = await screen.findByRole("tab", { name: "Smart TV" });
  assert.equal(reads, 0);
  fireEvent.click(tab);
  assert.ok(await screen.findByText("Devs"));
  assert.equal(reads, 1);
  assert.ok(screen.getByText("Brak połączenia z telewizorem").disabled);
});

test("one tap saves, changes and clears an optional rating independently from watched", async t => {
  const data = library();
  const title = data.catalog[0];
  data.history.push(title);
  title.watched = true;
  const changes = [];
  mount(t, data, (method, path, body) => {
    changes.push([method, path, body]);
    Object.assign(title, body);
  });
  fireEvent.click(await screen.findByText("Historia"));
  for (const rating of [8, 6]) {
    fireEvent.click(screen.getByRole("button", { name: String(rating) }));
    assert.ok(await screen.findByText(rating + "/10"));
  }
  fireEvent.click(screen.getByText("Usuń ocenę"));
  await waitFor(() => assert.ok(!screen.queryByText("Usuń ocenę")));
  assert.deepEqual(changes, [8, 6, null].map(rating => ["PATCH", "titles/tv-42", { rating }]));
  assert.equal(title.watched, true);
});

test("saving a dynamic platform selection syncs the catalog and opens recommendations", async t => {
  const data = library();
  data.subscriptions = [];
  const calls = [];
  mount(t, data, (method, path, body) => {
    calls.push([method, path, body]);
    if (path === "subscriptions") data.subscriptions = body.ids;
  });
  fireEvent.click(await screen.findByLabelText("Platform A"));
  fireEvent.click(screen.getByText("Zapisz platformy"));
  await screen.findByText("Devs");
  assert.deepEqual(calls, [["PUT", "subscriptions", { ids: [8] }], ["POST", "sync", {}]]);
});

test("launch requests the selected active platform with no scene by default and does not imply watched", async t => {
  const data = library();
  const calls = [];
  mount(t, data, (method, path, body) => {
    calls.push([method, path, body]);
    return { level: "app" };
  });
  fireEvent.click(await screen.findByText("Oglądaj na TV"));
  assert.ok(await screen.findByText(/Wysłano polecenie otwarcia aplikacji/));
  assert.deepEqual(calls, [["POST", "play", {
    id: "tv-42", device_id: "media_player.tv", provider_id: 8, scene: false,
  }]]);
});

test("confirmation required to delete the profile", async t => {
  const calls = [];
  t.mock.method(window, "confirm", () => false);
  mount(t, library(), (...args) => { calls.push(args); });
  fireEvent.click(await screen.findByText("Ustawienia"));
  await screen.findByText("Wstrzymaj pobieranie");
  fireEvent.click(screen.getByText("Usuń profil"));
  assert.deepEqual(calls, []);
});

test("catalog keeps title searches and contextual recommendations separate", async t => {
  const data = library();
  const calls = [];
  mount(t, data, (method, path, body) => {
    calls.push([method, path, body]);
    return [{ ...data.catalog[0], title: path === "search" ? "Arrival" : "Contact" }];
  });
  fireEvent.click(await screen.findByText("Katalog"));
  const input = screen.getByRole("searchbox");
  fireEvent.change(input, { target: { value: "Arrival" } });
  fireEvent.click(screen.getByText("Szukaj tytułu"));
  await screen.findByText("Arrival");
  fireEvent.change(input, { target: { value: "Kosmos" } });
  fireEvent.click(screen.getByText("Poleć podobne"));
  await screen.findByText("Contact");
  assert.deepEqual(calls, [["POST", "search", { q: "Arrival" }], ["POST", "recommendations", { context: "Kosmos" }]]);
});

test("import submits a CSV with its media type and displays unmatched titles", async t => {
  const data = library();
  const calls = [];
  mount(t, data, (method, path, body) => {
    calls.push([method, path, body]);
    data.import_result = { matched: 1, total: 2, unmatched: ["Mystery"], failed: false };
    return { updating: true };
  });
  fireEvent.click(await screen.findByText("Ustawienia"));
  const content = "Title,Rating10\nDevs,8\nMystery,5";
  const file = new File([content], "history.csv", { type: "text/csv" });
  fireEvent.change(screen.getByLabelText("Import CSV z Filmwebu lub IMDb"), { target: { files: [file] } });
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "tv" } });
  fireEvent.click(screen.getByText("Importuj"));
  await screen.findByText("Dopasowano 1/2");
  assert.ok(screen.getByText("Mystery"));
  assert.deepEqual(calls, [["POST", "import", { content, kind: "tv", watchlist: false }]]);
});

test("missing token points to TMDB without requesting credentials in the client", async t => {
  const data = { ...library(), configured: false, subscriptions: [], providers: [] };
  mount(t, data, () => assert.fail("no external sync without a token"));
  const link = await screen.findByRole("link", { name: /API Read Access Token/ });
  assert.equal(link.href, "https://www.themoviedb.org/settings/api");
  assert.ok(screen.getByText(/\.env\.dev/));
});

test("separates scene failure from TV launch", async t => {
  const data = library();
  data.catalog[0].runtime = 45;
  mount(t, data, (_method, _path, body) => {
    assert.equal(body.scene, true);
    return { level: "app", scene_failed: true };
  });
  fireEvent.click(await screen.findByLabelText("Scena kinowa"));
  fireEvent.click(screen.getByText("Oglądaj na TV"));
  assert.ok(await screen.findByText(/Nie udało się potwierdzić sceny/));
  assert.ok(screen.getByText(/45 min/));
});

test("background controls show daily counts and retain the page", async t => {
  const data = library();
  data.stats = { status: "waiting", paused: false, pages: 17, added: 123, requests: 234 };
  const writes = [];
  mount(t, data, (method, path, body) => {
    writes.push([method, path, body]);
    Object.assign(data.stats, body, { status: body.paused ? "paused" : "waiting" });
    return data.stats;
  });
  fireEvent.click(await screen.findByText("Katalog"));
  fireEvent.click(await screen.findByText("Wstrzymaj pobieranie"));
  assert.ok(await screen.findByText("Wstrzymano"));
  assert.ok(screen.getByText("123"));
  assert.ok(screen.getByText("234"));
  fireEvent.click(await screen.findByText("Wznów pobieranie"));
  assert.ok(await screen.findByText("Wstrzymaj pobieranie"));
  assert.ok(screen.getByText("17"));
  assert.deepEqual(writes, [true,false].map(paused => ["PUT","downloads",{paused}]));
});


test("download charts slice daily counters, counting rate limits as a subset of errors", async t => {
  const data = library();
  data.stats = {
    status: "waiting", paused: false,
    history: Array.from({ length: 30 }, (_, i) => ({
      date: "2026-11-" + String(i + 1).padStart(2, "0"),
      requests: 10, added: 2, errors: i === 0 ? 5 : 2, limited: 1,
    })),
  };
  mount(t, data, () => {});
  fireEvent.click(await screen.findByText("Katalog"));
  const history = within(await screen.findByRole("region", { name: "Historia pobierania" }));
  assert.ok(history.getByRole("img", { name: "Zapytania TMDB · 70 · 2026-11-24 – 2026-11-30" }));
  assert.ok(history.getByText("Dodane tytuły · 14"));
  assert.ok(history.getByText("Błędy TMDB · 14"));
  assert.ok(history.getByText("w tym HTTP 429 · 7"));
  fireEvent.click(history.getByText("Dane dzienne"));
  const table = within(history.getByRole("table", { name: "Dane dzienne" }));
  assert.equal(table.getAllByRole("rowheader").length, 7);
  fireEvent.click(history.getByRole("button", { name: "30 dni" }));
  assert.ok(history.getByText("Błędy TMDB · 63"));
  assert.ok(history.getByText("w tym HTTP 429 · 30"));
  assert.equal(table.getAllByRole("rowheader").length, 30);
  assert.ok(table.getByRole("rowheader", { name: "2026-11-01" }));
});

test("catalog requests the next page only on demand", async t => {
  const data = library();
  data.cursor = 12;
  const calls = [];
  mount(t, data, (method, path) => {
    calls.push([method, path]);
    return { cursor: null, catalog: [{ ...data.catalog[0], id: "tv-9", title: "Next item" }] };
  });
  fireEvent.click(await screen.findByText("Katalog"));
  assert.deepEqual(calls, []);
  fireEvent.click(await screen.findByText("Pokaż więcej"));
  assert.ok(await screen.findByText("Next item"));
  assert.ok(screen.getByText("Devs"));
  assert.deepEqual(calls, [["GET", "catalog?before=12"]]);
  assert.equal(screen.queryByText("Pokaż więcej"), null);
});


function capturePoll(t, delay) {
  // React can render the library before its polling effect runs. Keep only
  // the active poll and advance it explicitly, even on a slow CI runner.
  const schedule = window.setTimeout.bind(window);
  const cancel = window.clearTimeout.bind(window);
  let nextId = -1;
  let active;
  t.mock.method(window, "setTimeout", (callback, ms, ...args) => {
    if (ms !== delay) return schedule(callback, ms, ...args);
    active = { id: nextId--, callback };
    return active.id;
  });
  t.mock.method(window, "clearTimeout", id => {
    if (id === active?.id) active = undefined;
    else cancel(id);
  });
  return async () => {
    await waitFor(() => assert.ok(active, `Expected an active Smart TV poll after ${delay} ms`));
    const { callback } = active;
    active = undefined;
    await act(async () => callback());
  };
}

test("the idle library polls for new crawler recommendations without starting a sync", async t => {
  const data = library();
  const calls = [];
  const poll = capturePoll(t, 15000);
  mount(t, data, (...args) => { calls.push(args); });
  await screen.findByText("Devs");
  data.recommendations = [{ ...data.catalog[0], id: "tv-9", title: "New recommendation" }];
  await poll();
  assert.ok(screen.getByText("New recommendation"));
  assert.deepEqual(calls, []);
});

test("polling and editing rebuild expanded pages from fresh cursors and drop expired offers", async t => {
  const data = library();
  data.updating = true;
  data.cursor = 30;
  data.catalog = Array.from({ length: 18 }, (_, i) =>
    ({ ...data.catalog[0], id: "tv-" + (100 + i), title: "Series " + i }));
  const poll = capturePoll(t, 2000);
  const pages = [];
  mount(t, data, (method, path) => {
    if (method === "PATCH") {
      data.cursor = 25;
      data.catalog[0].title = "Updated after edit";
      return {};
    }
    pages.push(path);
    return { cursor: null, catalog: [{ ...data.catalog[0], id: "tv-1", title: "Page " + data.cursor }] };
  });
  fireEvent.click(await screen.findByText("Katalog"));
  fireEvent.click(await screen.findByText("Pokaż więcej"));
  await screen.findByText("Page 30");
  data.updating = false;
  data.cursor = 28;
  data.catalog[0].title = "Updated after sync";
  await poll();
  assert.ok(!screen.queryByText("Page 30"));
  assert.ok(screen.getByText("Updated after sync"));
  fireEvent.click(within(screen.getByRole("article", { name: "Page 28" })).getByText("Dodaj do listy"));
  await screen.findByText("Updated after edit");
  assert.ok(!screen.queryByText("Page 28"));
  assert.ok(screen.getByText("Page 25"));
  assert.deepEqual(pages, [30, 28, 25].map(n => "catalog?before=" + n));
});

test("optional cast rating only submits the selected actor", async t => {
  const data = library();
  const title = data.catalog[0];
  Object.assign(title, { cast: ["A", "B"], rating: 7, roles: {}, characters: { B: "Postać" } });
  data.history.push(title);
  const changes = [];
  mount(t, data, (method, path, body) => {
    changes.push([method, path, body]);
    title.roles = body.rating ? { B: { rating: body.rating } } : {};
    return { roles: title.roles };
  });
  fireEvent.click(await screen.findByText("Historia"));
  fireEvent.click(await screen.findByText(/Oceń role/));
  fireEvent.change(screen.getByLabelText("Oceń role"), { target: { value: "B" } });
  assert.ok(screen.getByText("Postać"));
  fireEvent.click(within(screen.getByRole("group", { name: "B" })).getByText("9"));
  await waitFor(() => assert.ok(screen.getByText("B · 9/10")));
  assert.deepEqual(changes, [["PATCH", "titles/tv-42/role", { actor: "B", rating: 9 }]]);
  assert.equal(title.rating, 7);
});

test("cached titles are visible before the initial background sync completes", async t => {
  t.after(cleanup);
  const sync = Promise.withResolvers();
  let reads = 0;
  t.mock.method(globalThis, "fetch", async path => {
    if (path.endsWith("/sync")) return sync.promise;
    if (path.endsWith("/state?compact=true")) return Response.json({ ...library(), stale: ++reads === 1 });
    return Response.json({});
  });
  render(createElement(SmartTV, { language: "pl", deviceId: "" }));
  await screen.findByText("Devs");
  assert.equal(reads, 1);
  sync.resolve(Response.json({}));
  await waitFor(() => assert.equal(reads, 2));
});

test("a successful revision clears a library error and resumes polling", async t => {
  t.after(cleanup);
  const poll = capturePoll(t, 15000);
  let reads = 0;
  t.mock.method(globalThis, "fetch", async path => {
    if (!path.endsWith("/state?compact=true")) return Response.json({});
    reads++;
    if (reads === 2 || reads === 3) return Response.json({}, { status: 502 });
    return Response.json(library());
  });
  const view = revision => createElement(SmartTV, { language: "pl", deviceId: "", revision });
  const { rerender } = render(view(0));
  await screen.findByText("Devs");
  rerender(view(1));
  await screen.findByRole("alert");
  await act(async () => rerender(view(2)));
  assert.ok(screen.getByRole("alert"));
  assert.ok(screen.getByText("Devs"));
  rerender(view(3));
  await waitFor(() => assert.ok(!screen.queryByRole("alert")));
  await poll();
  assert.equal(reads, 5);
});
