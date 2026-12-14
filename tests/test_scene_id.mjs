import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createElement } from "react";

const require = createRequire(import.meta.url);
const { Scenes } = require("../../../web-next/optional-modules/venom-module-smart-life/scenes.tsx");
const { detailsCopy } = require("../../../web-next/optional-modules/venom-module-smart-life/devices.ts");

test("creates a scene for a Unicode name on HTTP without crypto.randomUUID", async (t) => {
  const descriptor = Object.getOwnPropertyDescriptor(crypto, "randomUUID");
  Object.defineProperty(crypto, "randomUUID", { value: undefined, configurable: true });
  t.after(() => {
    cleanup();
    if (descriptor) Object.defineProperty(crypto, "randomUUID", descriptor);
    else Reflect.deleteProperty(crypto, "randomUUID");
  });

  const base = "/api/v1/smart-home/scenes";
  let saved;
  t.mock.method(globalThis, "fetch", async (path, request) => {
    if (path === base + "/capabilities") {
      return Response.json([{ entity_id: "light.lamp", name: "Lampka", brightness: false, color_temperature: false }]);
    }
    assert.equal(path, base);
    if (request?.method !== "POST") return Response.json([]);
    saved = JSON.parse(request.body);
    return Response.json(saved, { status: 201 });
  });

  render(createElement(Scenes, { copy: detailsCopy.pl, offline: false, refresh: () => {} }));
  const add = screen.getByRole("button", { name: "Nowa scena" });
  await waitFor(() => assert.equal(add.disabled, false));
  fireEvent.click(add);
  fireEvent.change(screen.getByLabelText("Nazwa sceny"), { target: { value: "夜景" } });
  fireEvent.click(await screen.findByRole("checkbox", { name: "Lampka" }));
  fireEvent.click(screen.getByRole("button", { name: "Zapisz" }));
  await screen.findByText("Zapisano scenę.");

  assert.equal(saved.name, "夜景");
  assert.match(saved.id, /^scene_[0-9a-f]{32}$/);
});

test("generates distinct IDs when a scene name is reused", async (t) => {
  t.after(cleanup);
  const base = "/api/v1/smart-home/scenes";
  const ids = [];
  t.mock.method(globalThis, "fetch", async (path, request) => {
    if (path === base + "/capabilities") {
      return Response.json([{ entity_id: "light.lamp", name: "Lampka", brightness: false, color_temperature: false }]);
    }
    assert.equal(path, base);
    if (request?.method !== "POST") return Response.json([]);
    const payload = JSON.parse(request.body);
    ids.push(payload.id);
    return Response.json(payload, { status: 201 });
  });

  render(createElement(Scenes, { copy: detailsCopy.pl, offline: false, refresh: () => {} }));
  const name = "Długie Kino ".repeat(6).trim();
  for (let index = 0; index < 2; index++) {
    const add = screen.getByRole("button", { name: "Nowa scena" });
    await waitFor(() => assert.equal(add.disabled, false));
    fireEvent.click(add);
    fireEvent.change(screen.getByLabelText("Nazwa sceny"), { target: { value: name } });
    fireEvent.click(await screen.findByRole("checkbox", { name: "Lampka" }));
    fireEvent.click(screen.getByRole("button", { name: "Zapisz" }));
    await screen.findByText("Zapisano scenę.");
  }

  assert.equal(new Set(ids).size, 2);
  for (const id of ids) {
    assert.equal(id.length, 60);
    assert.match(id, /^dlugie_kino_[a-z0-9_]*_[0-9a-f]{32}$/);
  }
});

test("retries a failed library read on reconnect and still loads while Home Assistant is offline", async (t) => {
  t.after(cleanup);
  let nextStatus = 503;
  let loads = 0;
  t.mock.method(globalThis, "fetch", async (path) => {
    assert.equal(path, "/api/v1/smart-home/scenes");
    loads++;
    if (nextStatus !== 200) return new Response(null, { status: nextStatus });
    return Response.json([{ id: "kino", name: "Kino", available: true, lights: [] }]);
  });
  const scenePanel = offline => createElement(Scenes, { copy: detailsCopy.pl, offline, refresh: () => {} });
  const view = render(scenePanel(true));
  await screen.findByText(detailsCopy.pl.scenes.loadError);
  assert.equal(loads, 1);

  nextStatus = 200;
  view.rerender(scenePanel(false));
  await screen.findByRole("button", { name: "Uruchom scenę · Kino" });
  assert.equal(loads, 2);
  view.unmount();

  render(scenePanel(true));
  await screen.findByRole("button", { name: "Uruchom scenę · Kino" });
  assert.equal(loads, 3);
});
