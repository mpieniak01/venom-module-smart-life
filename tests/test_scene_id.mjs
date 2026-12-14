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
