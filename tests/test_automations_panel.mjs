import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";

import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createElement } from "react";

const { default: SmartHomePage } = createRequire(import.meta.url)(
  "../../../web-next/optional-modules/venom-module-smart-life/page.tsx",
);

test("configures and supervises a disabled purifier rule without enabling unverified Auto restore", async (t) => {
  t.after(cleanup);
  const api = "/api/v1/smart-home";
  const device = {
    id: "fan.kitchen", name: "Oczyszczacz – kuchnia",
    capabilities: ["purifier.rpm"], boost_guaranteed: false, boost_supervised: true,
  };
  let saved;
  let windowEnds = null;
  let simulated;
  t.mock.method(globalThis, "fetch", async (path, request) => {
    const method = request?.method ?? "GET";
    if (path === "/api/loona/v1/reservation") return new Response(null, { status: 404 });
    if (path === api + "/devices") return Response.json([]);
    if (path === api + "/activity/capabilities" || path === api + "/weather/capabilities"
      || path === api + "/smart-tv/capabilities") {
      return Response.json({ enabled: false });
    }
    if (path === api + "/automations/capabilities") return Response.json({ devices: [device], scenes: [] });
    if (path === api + "/automations" && method === "GET") return Response.json(saved ? [saved] : []);
    if (path === api + "/automations" && method === "POST") {
      saved = JSON.parse(request.body);
      return Response.json(saved, { status: 201 });
    }
    if (path === api + "/automations/" + saved?.id && method === "PUT") {
      const updated = JSON.parse(request.body);
      assert.equal(updated.revision, saved.revision);
      saved = { ...updated, revision: updated.revision + 1 };
      windowEnds = null;
      return Response.json(saved);
    }
    if (path === api + "/automations/" + saved?.id + "/supervise") {
      if (method === "POST") windowEnds = new Date(Date.now() + 300_000).toISOString();
      if (method === "DELETE") {
        windowEnds = null;
        return new Response(null, { status: 204 });
      }
      return Response.json({ expires_at: windowEnds });
    }
    if (path === api + "/automations/" + saved?.id + "/runs") return Response.json([]);
    if (path === api + "/automations/" + saved?.id + "/simulate" && method === "POST") {
      simulated = JSON.parse(request.body);
      return Response.json({ decision: { triggered: true, reason: "rpm_fell" } });
    }
    throw new Error("Unexpected request " + method + " " + path);
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Automatyzacje" }));
  const card = within(await screen.findByRole("region", { name: device.name }));
  assert.ok(card.getByText("Brak skonfigurowanej reguły."));
  fireEvent.click(card.getByRole("button", { name: "Ustaw dodatkowe oczyszczanie" }));

  assert.equal(card.getByLabelText("Czas pracy (s)").value, "60");
  assert.equal(card.getByLabelText("Wysoki próg (obr./min)").value, "");
  assert.equal(card.getByLabelText("Niski próg (obr./min)").value, "");
  fireEvent.change(card.getByLabelText("Nazwa"), { target: { value: "Dodatkowa minuta w kuchni" } });
  fireEvent.change(screen.getByLabelText("Wysoki próg (obr./min)"), { target: { value: "1350" } });
  fireEvent.change(screen.getByLabelText("Niski próg (obr./min)"), { target: { value: "820" } });
  fireEvent.click(screen.getByRole("button", { name: "Zapisz" }));
  await screen.findByRole("heading", { name: "Dodatkowa minuta w kuchni" });

  assert.equal(saved.enabled, false);
  assert.deepEqual(saved.trigger, {
    type: "rpm_fall", device_id: device.id, high: 1350, low: 820, stable_seconds: 5, max_age_seconds: 20,
  });
  assert.deepEqual(saved.action, { type: "purifier_boost", device_id: device.id, level: 14, duration_seconds: 60 });
  const toggle = card.getByRole("switch", { name: "Automatyzacja · Dodatkowa minuta w kuchni" });
  assert.equal(toggle.disabled, true);
  assert.equal(toggle.getAttribute("aria-checked"), "false");
  assert.ok(card.getByText("≥ 1350 → ≤ 820 obr./min · 5 s"));
  assert.ok(card.getByText("60 s"));

  fireEvent.click(card.getByRole("button", { name: "Test nadzorowany (5 min)" }));
  fireEvent.click(await card.findByRole("button", { name: "Zakończ test" }));
  await card.findByRole("button", { name: "Test nadzorowany (5 min)" });
  assert.equal(windowEnds, null);

  fireEvent.click(card.getByRole("button", { name: "Test nadzorowany (5 min)" }));
  await card.findByText("Próba nadzorowana");
  fireEvent.click(card.getByRole("button", { name: "Edytuj" }));
  fireEvent.change(card.getByLabelText("Czas pracy (s)"), { target: { value: "75" } });
  fireEvent.change(card.getByLabelText("Niski próg (obr./min)"), { target: { value: "800" } });
  fireEvent.click(card.getByRole("button", { name: "Zapisz" }));
  await card.findByText("75 s");
  assert.ok(card.getByText("≥ 1350 → ≤ 800 obr./min · 5 s"));
  assert.equal(saved.enabled, false);
  assert.equal(saved.action.duration_seconds, 75);
  assert.equal(saved.trigger.low, 800);
  assert.equal(windowEnds, null);
  assert.ok(card.getByRole("button", { name: "Test nadzorowany (5 min)" }));

  fireEvent.click(screen.getByRole("button", { name: "Sprawdź wykonania i symuluj" }));
  await screen.findByText("Brak wykonań.");
  const observations = [{ device_id: device.id, capability: "purifier.rpm", value: 820,
    observed_at: "2026-12-14T20:00:00+01:00", power: true, mode: "auto" }];
  fireEvent.change(screen.getByRole("textbox", { name: /Zapisane odczyty/ }),
    { target: { value: JSON.stringify(observations) } });
  fireEvent.click(screen.getByRole("button", { name: "Symuluj" }));
  await screen.findByText(/Warunek spełniony.*Potwierdzono spadek obrotów/);
  assert.deepEqual(simulated, { observations });
});


test("toggles a supported purifier rule using its saved revision", async (t) => {
  t.after(cleanup);
  const api = "/api/v1/smart-home";
  const device = {
    id: "fan.kitchen", name: "Oczyszczacz – kuchnia",
    capabilities: ["purifier.mode", "purifier.rpm"], boost_guaranteed: false, boost_venom_timer: true,
  };
  let saved = {
    id: "kitchen_boost", name: "Dodatkowe oczyszczanie", enabled: false, revision: 3,
    trigger: { type: "rpm_fall", device_id: device.id, high: 1000, low: 500, stable_seconds: 5, max_age_seconds: 20 },
    action: { type: "purifier_boost", device_id: device.id, level: 14, duration_seconds: 60 },
  };
  const writes = [];
  t.mock.method(globalThis, "fetch", async (path, request) => {
    const method = request?.method ?? "GET";
    if (path === "/api/loona/v1/reservation") return new Response(null, { status: 404 });
    if (path === api + "/devices") return Response.json([]);
    if (path === api + "/activity/capabilities" || path === api + "/weather/capabilities"
      || path === api + "/smart-tv/capabilities") {
      return Response.json({ enabled: false });
    }
    if (path === api + "/automations/capabilities") return Response.json({ devices: [device], scenes: [] });
    if (path === api + "/automations" && method === "GET") return Response.json([saved]);
    if (path === api + "/automations/kitchen_boost" && method === "PUT") {
      const update = JSON.parse(request.body);
      writes.push({ enabled: update.enabled, revision: update.revision });
      saved = { ...update, revision: update.revision + 1 };
      return Response.json(saved);
    }
    throw new Error("Unexpected request " + method + " " + path);
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Automatyzacje" }));
  const card = within(await screen.findByRole("region", { name: device.name }));
  assert.ok(card.getByText(/Start tylko wtedy, gdy oczyszczacz jest włączony, pracuje w trybie Auto/));
  assert.ok(card.getByText(/Venom przywraca tryb Auto/));
  const toggle = card.getByRole("switch", { name: "Automatyzacja · Dodatkowe oczyszczanie" });
  assert.equal(toggle.disabled, false);
  assert.equal(toggle.getAttribute("aria-checked"), "false");

  fireEvent.click(toggle);
  await card.findByText("Włączona", { exact: true });
  assert.equal(toggle.getAttribute("aria-checked"), "true");
  fireEvent.click(toggle);
  await card.findByText("Wyłączona", { exact: true });
  assert.equal(toggle.getAttribute("aria-checked"), "false");
  assert.deepEqual(writes, [{ enabled: true, revision: 3 }, { enabled: false, revision: 4 }]);
});


test("shows the saved Auto deadline, counts down locally and waits for Venom confirmation", async (t) => {
  const sources = [];
  class MockEventSource extends EventTarget {
    constructor(url) {
      super();
      this.url = url;
      sources.push(this);
    }

    close() {
      this.closed = true;
    }
  }

  const original = Object.getOwnPropertyDescriptor(globalThis, "EventSource");
  Object.defineProperty(globalThis, "EventSource", { configurable: true, value: MockEventSource });
  t.after(() => {
    cleanup();
    if (original) Object.defineProperty(globalThis, "EventSource", original);
    else delete globalThis.EventSource;
  });

  const api = "/api/v1/smart-home";
  const device = {
    id: "fan.kitchen", name: "Oczyszczacz – kuchnia",
    capabilities: ["purifier.mode", "purifier.rpm"], boost_venom_timer: true,
  };
  const rule = {
    id: "kitchen_boost", name: "Dodatkowe oczyszczanie", enabled: true, revision: 1,
    trigger: { type: "rpm_fall", device_id: device.id, high: 1000, low: 500, stable_seconds: 5, max_age_seconds: 20 },
    action: { type: "purifier_boost", device_id: device.id, level: 14, duration_seconds: 60 },
  };
  const requests = [];
  t.mock.method(globalThis, "fetch", async (path) => {
    if (path === "/api/loona/v1/reservation") return new Response(null, { status: 404 });
    if (path === api + "/devices") return Response.json([]);
    if (path === api + "/activity/capabilities" || path === api + "/weather/capabilities"
      || path === api + "/smart-tv/capabilities") {
      return Response.json({ enabled: false });
    }
    requests.push(path);
    if (path === api + "/automations/capabilities") return Response.json({ devices: [device], scenes: [] });
    if (path === api + "/automations") return Response.json([rule]);
    throw new Error("Unexpected request " + path);
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Automatyzacje" }));
  const card = within(await screen.findByRole("region", { name: device.name }));
  const stream = await waitFor(() => {
    const source = sources.find(item => item.url === api + "/automations/events" && !item.closed);
    assert.equal(typeof source?.onmessage, "function");
    return source;
  });

  // Advance the countdown at exact boundaries, independent of CI scheduling.
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: Date.now() });
  const serverTime = Date.now() + 3_600_000;
  const deadline = new Date(serverTime + 1_500).toISOString();
  const publish = runs => act(() => stream.onmessage({
    data: JSON.stringify({ server_time: new Date(serverTime).toISOString(), runs }),
  }));
  publish([]);
  assert.ok(card.getByText("Czeka na warunek"));

  const boosting = { rule_id: rule.id, status: "boosting", deadline, restored: null, confirmation_delayed: false };
  publish([boosting]);
  const timer = card.getByRole("timer", { name: "Powrót do Auto za" });
  assert.equal(card.getByText("Zapisany termin powrotu do Auto").nextElementSibling
    .querySelector("time").dateTime, deadline);
  assert.equal(timer.textContent, "2 s");
  act(() => t.mock.timers.tick(499));
  assert.equal(timer.textContent, "2 s");
  act(() => t.mock.timers.tick(1));
  assert.equal(timer.textContent, "1 s");
  act(() => t.mock.timers.tick(999));
  assert.equal(timer.textContent, "1 s");
  act(() => t.mock.timers.tick(1));
  assert.equal(timer.textContent, "0 s");
  t.mock.timers.reset();
  assert.ok(card.getByText("Oczekuje na potwierdzenie powrotu do Auto"));
  assert.equal(card.queryByText("Powrót do Auto potwierdzony"), null);

  publish([{ ...boosting, status: "restoring", confirmation_delayed: true }]);
  assert.ok(card.getByText("Venom ponawia przywracanie trybu Auto"));
  assert.equal(card.queryByRole("timer"), null);

  act(() => stream.onerror());
  assert.ok(card.getByText("Brak bieżących danych z Venoma"));
  publish([{ ...boosting, status: "succeeded", restored: true }]);
  assert.ok(card.getByText("Powrót do Auto potwierdzony"));
  assert.equal(card.queryByText("Zapisany termin powrotu do Auto"), null);
  assert.deepEqual(requests.sort(), [api + "/automations", api + "/automations/capabilities"]);

  fireEvent.click(screen.getAllByRole("button", { name: "Odśwież", exact: true }).at(-1));
  assert.equal(stream.closed, true);
  const reopened = sources.find(item => item.url === stream.url && item !== stream);
  assert.ok(reopened);
  await waitFor(() => assert.equal(requests.length, 4));

  await act(async () => fireEvent.click(screen.getByRole("tab", { name: "Urządzenia" })));
  assert.equal(reopened.closed, true);
});
