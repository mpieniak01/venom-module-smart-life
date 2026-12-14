import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";

import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
    if (path === api + "/activity/capabilities" || path === api + "/weather/capabilities") {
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
    capabilities: ["purifier.mode", "purifier.rpm"], boost_guaranteed: true,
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
    if (path === api + "/activity/capabilities" || path === api + "/weather/capabilities") {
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
