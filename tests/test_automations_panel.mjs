import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
    if (path === api + "/automations" && method === "GET") return Response.json([]);
    if (path === api + "/automations" && method === "POST") {
      saved = JSON.parse(request.body);
      return Response.json(saved, { status: 201 });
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
  const add = screen.getByRole("button", { name: "Nowa automatyzacja" });
  await waitFor(() => assert.equal(add.disabled, false));
  fireEvent.click(add);

  fireEvent.change(screen.getByLabelText("Nazwa"), { target: { value: "Dodatkowa minuta w kuchni" } });
  fireEvent.change(screen.getByLabelText("Urządzenie"), { target: { value: device.id } });
  fireEvent.change(screen.getByLabelText("Wysoki próg (obr./min)"), { target: { value: "1350" } });
  fireEvent.change(screen.getByLabelText("Niski próg (obr./min)"), { target: { value: "820" } });
  fireEvent.click(screen.getByRole("button", { name: "Zapisz" }));
  await screen.findByRole("heading", { name: "Dodatkowa minuta w kuchni" });

  assert.equal(saved.enabled, false);
  assert.deepEqual(saved.trigger, {
    type: "rpm_fall", device_id: device.id, high: 1350, low: 820, stable_seconds: 5, max_age_seconds: 20,
  });
  assert.deepEqual(saved.action, { type: "purifier_boost", device_id: device.id, level: 14, duration_seconds: 60 });
  assert.equal(screen.getByRole("button", { name: "Włącz", exact: true }).disabled, true);

  fireEvent.click(screen.getByRole("button", { name: "Test nadzorowany (5 min)" }));
  fireEvent.click(await screen.findByRole("button", { name: "Zakończ test" }));
  await screen.findByRole("button", { name: "Test nadzorowany (5 min)" });
  assert.equal(windowEnds, null);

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
