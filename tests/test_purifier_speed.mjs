import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createElement } from "react";

const require = createRequire(import.meta.url);
const { PurifierDetails } = require("../../../web-next/optional-modules/venom-module-smart-life/device-details.tsx");
const { detailsCopy } = require("../../../web-next/optional-modules/venom-module-smart-life/devices.ts");

test("shows and writes the reported fan level only in Manual", async (t) => {
  t.after(cleanup);
  const commands = [];
  const props = {
    name: "Oczyszczacz", disabled: false, reachable: true, showSpeed: true, copy: detailsCopy.pl,
    submit: async command => { commands.push(command); },
  };
  const purifier = {
    mode: "Auto", options: ["Auto", "Manual"], measurements: {},
    speed: { level: 5, min: 0, max: 14, rpm: 948 },
  };
  const panel = render(createElement(PurifierDetails, { ...props, purifier }));
  assert.equal(screen.queryByRole("slider"), null);

  purifier.mode = "Manual";
  panel.rerender(createElement(PurifierDetails, { ...props, purifier }));
  const slider = screen.getByRole("slider", { name: "Oczyszczacz · Poziom nawiewu" });
  assert.equal(slider.value, "5");
  assert.equal(slider.max, "14");
  assert.ok(screen.getByText("948 obr./min"));

  function pointerEvent(type) {
    const event = new MouseEvent(type, { bubbles: true, button: 0 });
    Object.defineProperties(event, {
      pointerId: { value: 1 },
      pointerType: { value: "mouse" },
      isPrimary: { value: true },
    });
    fireEvent(slider, event);
  }
  pointerEvent("pointerdown");
  fireEvent.change(slider, { target: { value: "7" } });
  fireEvent.change(slider, { target: { value: "8" } });
  assert.equal(commands.length, 0);
  await act(async () => pointerEvent("pointerup"));
  assert.deepEqual(commands, [{ endpoint: "purifier-level", data: { level: 8 } }]);

  purifier.speed = { ...purifier.speed, level: 3, rpm: 880 };
  panel.rerender(createElement(PurifierDetails, { ...props, purifier }));
  assert.equal(slider.value, "3");
  assert.ok(screen.getByText("880 obr./min"));

  purifier.mode = "Auto";
  panel.rerender(createElement(PurifierDetails, { ...props, purifier }));
  assert.equal(screen.queryByRole("slider"), null);
});
