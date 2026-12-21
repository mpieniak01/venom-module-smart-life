import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";

import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createElement } from "react";

const load = createRequire(import.meta.url);
const { CameraDetails } = load("../../../web-next/optional-modules/venom-module-smart-life/camera-details.tsx");
const { UsbCamera } = load("../../../web-next/optional-modules/venom-module-smart-life/usb-camera.tsx");

function fakeVision(t) {
  t.after(() => {
    cleanup();
    Reflect.deleteProperty(document, "visibilityState");
  });
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  let frame = 0;
  t.mock.method(window.HTMLCanvasElement.prototype, "toDataURL", () => "data:image/jpeg;base64," + (++frame));
  const vision = { id: 8, label: "person", state: "settling", packets: [], turns: [], manual: [] };
  t.mock.method(globalThis, "fetch", async (path, req) => {
    const payload = JSON.parse(req.body);
    if (path === "/api/vision/v1/live") {
      vision.packets.push(payload);
      return Response.json({
        ...payload, profile: "hog", origin: "upload", width: 640, height: 360,
        objects: [{
          label: vision.label, score: 0.9, motion: "moving", center_offset: [0.6, 0],
          track_id: vision.id, bbox: [400, 40, 550, 170], distance_m: null,
        }],
      });
    }
    if (path.endsWith("/camera-analysis/follow")) {
      vision.turns.push(payload);
      return Response.json({ token: "test-token", direction: payload.token ? "right" : null,
        state: vision.state, steps: vision.turns.length - 1, limit: 20 });
    }
    assert.ok(path.endsWith("/camera-analysis/move"));
    vision.manual.push(payload);
    return Response.json({ accepted: true });
  });
  return vision;
}

async function preview(t) {
  const vision = fakeVision(t);
  render(createElement(CameraDetails, {
    entityId: "switch.test", language: "pl", canLive: true, cameraOn: true,
    inline: true, expanded: false, setExpanded: () => assert.fail("Vision must not expand the tile"),
  }));
  const image = document.querySelector("img");
  Object.defineProperties(image, {
    naturalWidth: { value: 960 }, naturalHeight: { value: 540 },
  });
  const button = await screen.findByRole("button", { name: "Venom Vision" });
  assert.equal(vision.packets.length, 0);
  assert.equal(document.querySelectorAll("img").length, 1);
  fireEvent.click(button);
  const target = await screen.findByRole("combobox", { name: "Obracaj kamerę za obiektem" });
  assert.equal(vision.packets[0].source_id, "xiaomi");
  assert.deepEqual(vision.turns, []);
  fireEvent.change(target, { target: { value: "8" } });
  await waitFor(() => assert.ok(vision.turns.some(p => p.token)));
  assert.equal(vision.turns[0].track_id, 8);
  assert.equal(vision.turns[1].token, "test-token");
  return vision;
}

test("Vision follows only the selected Xiaomi target and yields to manual arrows", async t => {
  const vision = await preview(t);
  fireEvent.click(screen.getByRole("button", { name: "W lewo" }));
  await waitFor(() => assert.deepEqual(vision.manual, [{ direction: "left" }]));
  assert.deepEqual(vision.turns.at(-1), { stop: "test-token" });
  assert.equal(screen.queryByText(/STOP · śledzenie/), null);
});

test("Vision stops following when another track replaces the selected one", async t => {
  const vision = await preview(t);
  vision.id = 9;
  await screen.findByText(/Brak aktualnej pozycji/);
  assert.deepEqual(vision.turns.at(-1), { stop: "test-token" });
  assert.equal(vision.turns.some(msg => msg.track_id === 9), false);
});

test("closing the Xiaomi tile revokes the active target", async t => {
  const vision = await preview(t);
  cleanup();
  assert.deepEqual(vision.turns.at(-1), { stop: "test-token" });
});

test("USB Vision samples the existing video and cannot request PTZ", async t => {
  const vision = fakeVision(t);
  let opens = 0;
  const track = { readyState: "live", addEventListener() {}, stop() {} };
  const old = Object.getOwnPropertyDescriptor(navigator, "mediaDevices");
  t.after(() => {
    if (old) Object.defineProperty(navigator, "mediaDevices", old);
    else Reflect.deleteProperty(navigator, "mediaDevices");
  });
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: {
    async getUserMedia() {
      opens++;
      return { getVideoTracks: () => [track], getTracks: () => [track] };
    },
  } });
  render(createElement(UsbCamera, { deviceId: "fake", name: "USB", language: "pl" }));
  const video = document.querySelector("video");
  Object.defineProperties(video, {
    videoWidth: { value: 640 }, videoHeight: { value: 480 },
    readyState: { value: 4 }, paused: { value: false }, play: { value: async () => {} },
  });
  await act(async () => fireEvent.click(screen.getByRole("switch")));
  fireEvent.click(await screen.findByRole("button", { name: "Venom Vision" }));
  await waitFor(() => assert.equal(vision.packets[0]?.source_id, "usb"));
  assert.equal(opens, 1);
  assert.equal(screen.queryByRole("combobox"), null);
  assert.deepEqual(vision.turns, []);
});

test("hiding the Pilot page stops PTZ without rearming on resume", async t => {
  const vision = await preview(t);
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
  fireEvent(document, new window.Event("visibilitychange"));
  assert.deepEqual(vision.turns.at(-1), { stop: "test-token" });
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  fireEvent(document, new window.Event("visibilitychange"));
  Object.defineProperties(document.querySelector("img"), {
    naturalWidth: { value: 960 }, naturalHeight: { value: 540 },
  });
  const button = await screen.findByRole("button", { name: "Venom Vision" });
  assert.equal(button.getAttribute("aria-pressed"), "false");
  fireEvent.click(button);
  await screen.findByRole("combobox", { name: "Obracaj kamerę za obiektem" });
  assert.deepEqual(vision.turns.at(-1), { stop: "test-token" });
});

test("continuous PTZ reports corrections and rejects a different label on the same ID", async t => {
  const vision = await preview(t);
  assert.equal(vision.turns[1].label, "person");
  assert.equal(vision.turns[1].score, 0.9);
  await screen.findByText(/Stabilizacja obrazu · Kroki/);
  vision.state = "centered";
  await screen.findByText(/Obiekt w centrum/);
  vision.label = "cabinet";
  await screen.findByText(/Brak aktualnej pozycji/);
  assert.deepEqual(vision.turns.at(-1), { stop: "test-token" });
  assert.equal(vision.turns.some(p => p.label === "cabinet"), false);
});

test("reaching the correction budget never silently starts a second session", async t => {
  const vision = await preview(t);
  vision.state = "limit";
  await screen.findByText(/Limit kroków/);
  assert.deepEqual(vision.turns.at(-1), { stop: "test-token" });
  assert.equal(screen.queryByText(/STOP · śledzenie/), null);
  assert.equal(vision.turns.filter(p => p.track_id && !p.token).length, 1);
});
