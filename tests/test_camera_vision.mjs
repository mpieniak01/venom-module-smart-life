import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";

import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createElement } from "react";

const load = createRequire(import.meta.url);
const { CameraDetails, SmartHomeCameraTile } = load("../../../web-next/optional-modules/venom-module-smart-life/camera-details.tsx");
const { CameraInventory } = load("../../../web-next/optional-modules/venom-module-smart-life/camera-inventory.tsx");
const { QuestCamera, useQuestCamera } = load("../../../web-next/optional-modules/venom-module-smart-life/quest-camera.tsx");
const { UsbCamera, UsbCameras, usePcCameras } = load("../../../web-next/optional-modules/venom-module-smart-life/usb-camera.tsx");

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


test("managed USB uses a single provider preview and never opens its browser device", async t => {
  const oldMedia = Object.getOwnPropertyDescriptor(navigator, "mediaDevices");
  const oldSocket = Object.getOwnPropertyDescriptor(globalThis, "WebSocket");
  t.after(() => {
    cleanup();
    if (oldMedia) Object.defineProperty(navigator, "mediaDevices", oldMedia);
    else Reflect.deleteProperty(navigator, "mediaDevices");
    if (oldSocket) Object.defineProperty(globalThis, "WebSocket", oldSocket);
    else Reflect.deleteProperty(globalThis, "WebSocket");
  });
  let opens = 0;
  const sockets = [];
  const devices = [
    { kind: "videoinput", deviceId: "managed", label: "USB Camera (0c45:6375)" },
    { kind: "videoinput", deviceId: "other", label: "Browser-only webcam" },
  ];
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: {
    async enumerateDevices() { return devices; },
    async getUserMedia() { ++opens; throw new Error("must not acquire managed camera"); },
    addEventListener() {}, removeEventListener() {},
  } });
  Object.defineProperty(globalThis, "WebSocket", { configurable: true, value: class {
    constructor(url) { assert.match(url, /^ws:\/\/.*usb-rgb-ir\/ws$/); sockets.push(this); }
    close() { this.closed = true; }
  } });
  let current = { available: true, connected: true, enabled: true, streaming: true, frame_age_seconds: 0.1 };
  const commands = [];
  const reads = [];
  let failedRead = false;
  t.mock.method(globalThis, "fetch", async (path, req) => {
    if (path.endsWith("/preview")) {
      commands.push(JSON.parse(req.body));
      current = { ...current, enabled: false, streaming: false };
    } else {
      assert.match(path, /usb-rgb-ir\/devices(?:\?refresh=true)?$/);
      reads.push(path);
      if (failedRead) return new Response(null, { status: 503 });
    }
    return Response.json(current);
  });
  function Harness() {
    const pc = usePcCameras(true);
    return createElement("div", null, createElement(UsbCameras, { pc, language: "pl" }),
      createElement("button", { onClick: pc.detect }, "Detect"));
  }
  render(createElement(Harness));
  const managed = await screen.findByRole("article", { name: "USB RGB / IR" });
  const image = managed.querySelector("img");
  assert.match(image.src, /usb-rgb-ir\/preview\.mjpg$/);
  assert.ok(screen.getByRole("article", { name: "Browser-only webcam" }));
  assert.equal(screen.queryByRole("article", { name: "USB Camera (0c45:6375)" }), null);
  const socket = await waitFor(() => { assert.ok(sockets[0]?.onmessage); return sockets[0]; });
  await act(async () => socket.onmessage({ data: JSON.stringify({ ...current, frame_age_seconds: 0.2 }) }));
  assert.equal(managed.querySelector("img"), image);
  assert.equal(reads.length, 1);
  failedRead = true;
  act(() => socket.onerror());
  assert.ok(socket.closed);
  assert.equal(managed.querySelector("img"), null);
  assert.match(managed.textContent, /Stan nieaktualny/);
  assert.equal(managed.querySelector('[role="switch"]').getAttribute("aria-checked"), "true");
  await waitFor(() => {
    assert.ok(sockets[1]?.onmessage);
    assert.ok(reads.length >= 2);
  }, { timeout: 6500 });
  assert.equal(reads.some(path => path.includes("?refresh=true")), false);
  assert.equal(managed.querySelector("img"), null);
  failedRead = false;
  await act(async () => sockets[1].onmessage({ data: JSON.stringify(current) }));
  const recoveredImage = managed.querySelector("img");
  assert.match(recoveredImage.src, /usb-rgb-ir\/preview\.mjpg$/);
  fireEvent.error(recoveredImage);
  assert.equal(managed.querySelector("img"), null);
  await waitFor(() => assert.match(managed.querySelector("img")?.src ?? "", /usb-rgb-ir\/preview\.mjpg$/), { timeout: 4000 });
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Detect" })));
  assert.equal(opens, 0);
  await act(async () => fireEvent.click(managed.querySelector('[role="switch"]')));
  assert.deepEqual(commands, [{ enabled: false }]);
  assert.equal(managed.querySelector("img"), null);
  assert.equal(opens, 0);
});

test("managed Wi-Fi tile waits for shared frames and resumes when the provider recovers", async t => {
  t.after(cleanup);
  const source = { available: true, enabled: true, streaming: false, managed: true, active: true, frame_age_seconds: null };
  const props = { name: "C500", status: "Włączona", entityId: "switch.camera", language: "pl", available: true,
    detailsOpen: false, details: () => null, openExpanded: () => {} };
  const view = render(createElement(SmartHomeCameraTile, { ...props, source }));
  assert.equal(document.querySelector("img"), null);
  assert.ok(screen.getByRole("button", { name: "Zatrzymaj podgląd" }));
  view.rerender(createElement(SmartHomeCameraTile, { ...props, source: { ...source, streaming: true } }));
  const image = document.querySelector("img");
  assert.match(image.src, /camera-analysis\/live\?existing_only=true$/);
  view.rerender(createElement(SmartHomeCameraTile, { ...props, source: { ...source, streaming: true, frame_age_seconds: 0.1 } }));
  assert.equal(document.querySelector("img"), image);
  fireEvent.error(image);
  assert.equal(document.querySelector("img"), null);
  await waitFor(() => assert.match(document.querySelector("img")?.src ?? "", /live\?existing_only=true$/), { timeout: 4000 });
  fireEvent.error(document.querySelector("img"));
  view.rerender(createElement(SmartHomeCameraTile, { ...props, source }));
  view.rerender(createElement(SmartHomeCameraTile, { ...props, source: { ...source, streaming: true } }));
  assert.match(document.querySelector("img").src, /live\?existing_only=true$/);
});


test("Quest displays only shared provider frames and removes them on STOP, permission loss and old Vision", async t => {
  const oldSocket = Object.getOwnPropertyDescriptor(globalThis, "WebSocket");
  t.after(() => {
    cleanup();
    if (oldSocket) Object.defineProperty(globalThis, "WebSocket", oldSocket);
    else Reflect.deleteProperty(globalThis, "WebSocket");
  });
  const sockets = [];
  Object.defineProperty(globalThis, "WebSocket", { configurable: true, value: class {
    constructor(url) { assert.match(url, /quest\/ws$/); sockets.push(this); }
    close() { this.closed = true; }
  } });
  const live = { source_id: "quest", available: true, enabled: true, streaming: true,
    reason: "live", frame_age_seconds: 0.1, session_id: "operator-session" };
  let response = () => Response.json(live);
  t.mock.method(globalThis, "fetch", async path => {
    assert.equal(path, "/api/vision/v1/quest/status");
    return response();
  });
  function Harness() {
    const feed = useQuestCamera(true);
    return createElement("div", null, createElement(QuestCamera, { state: feed.state, language: "pl" }),
      createElement("button", { onClick: () => void feed.refresh() }, "Refresh"));
  }
  render(createElement(Harness));
  const card = await screen.findByRole("article", { name: "Quest 3" });
  assert.match(card.querySelector("img").src, /quest\/preview\.mjpg$/);
  assert.equal(card.querySelector('[role="switch"]'), null);
  let finishRead;
  response = () => new Promise(resolve => { finishRead = resolve; });
  fireEvent.click(screen.getByText("Refresh"));
  await waitFor(() => assert.ok(finishRead));
  const socket = await waitFor(() => { assert.ok(sockets[0]?.onmessage); return sockets[0]; });
  await act(async () => socket.onmessage({ data: JSON.stringify({ ...live, enabled: false, streaming: false, reason: "stopped" }) }));
  assert.equal(card.querySelector("img"), null);
  await act(async () => finishRead(Response.json(live)));
  assert.equal(card.querySelector("img"), null);
  await act(async () => socket.onmessage({ data: JSON.stringify({ ...live, session_id: "next" }) }));
  assert.match(card.querySelector("img").src, /quest\/preview\.mjpg$/);
  const staleMessage = socket.onmessage;
  response = () => new Response(null, { status: 403 });
  await act(async () => fireEvent.click(screen.getByText("Refresh")));
  assert.equal(screen.queryByRole("article", { name: "Quest 3" }), null);
  assert.equal(socket.closed, true);
  await act(async () => staleMessage({ data: JSON.stringify(live) }));
  assert.equal(screen.queryByRole("article", { name: "Quest 3" }), null);
  response = () => Response.json(live);
  await act(async () => fireEvent.click(screen.getByText("Refresh")));
  assert.match(screen.getByRole("article", { name: "Quest 3" }).querySelector("img").src, /quest\/preview\.mjpg$/);
  assert.equal(sockets.length, 2);
  await act(async () => staleMessage({ data: JSON.stringify({ ...live, enabled: false, streaming: false }) }));
  assert.ok(screen.getByRole("article", { name: "Quest 3" }).querySelector("img"));
  cleanup();
  response = () => new Response(null, { status: 404 });
  render(createElement(Harness));
  await act(async () => fireEvent.click(screen.getByText("Refresh")));
  assert.equal(screen.queryByRole("article", { name: "Quest 3" }), null);
  assert.equal(sockets.length, 2);
});

test("two Wi-Fi cameras and two viewers have independent power and image state", async t => {
  t.after(cleanup);
  const base = { available: true, enabled: true, streaming: true, managed: true, active: true, frame_age_seconds: 0.1 };
  function Harness({ first, second, showSecondViewer = true }) {
    const tile = (name, id, source, key) => createElement(SmartHomeCameraTile, { key, name, entityId: id,
      status: "Enabled", language: "en", available: true, source, detailsOpen: false, details: () => null, openExpanded: () => {} });
    return createElement("div", null, tile("First", "switch.a", first, "a"), tile("Second", "switch.b", second, "b"),
      showSecondViewer && tile("Second viewer", "switch.a", first, "viewer"));
  }
  const view = render(createElement(Harness, { first: base, second: base }));
  const first = screen.getByRole("article", { name: "First" }).querySelector("img");
  const second = screen.getByRole("article", { name: "Second" }).querySelector("img");
  assert.match(first.src, /switch.a\/camera-analysis\/live\?existing_only=true$/);
  assert.match(second.src, /switch.b\/camera-analysis\/live\?existing_only=true$/);
  assert.equal(screen.getByRole("article", { name: "Second viewer" }).querySelector("img").src, first.src);
  view.rerender(createElement(Harness, { first: base, second: base, showSecondViewer: false }));
  assert.equal(screen.getByRole("article", { name: "First" }).querySelector("img"), first);
  view.rerender(createElement(Harness, { first: { ...base, enabled: false, streaming: true }, second: base, showSecondViewer: false }));
  assert.equal(screen.getByRole("article", { name: "First" }).querySelector("img"), null);
  assert.equal(screen.getByRole("article", { name: "Second" }).querySelector("img"), second);
});


test("managed USB detection stays passive while explicit browser permission reveals a same-model camera when the provider is disconnected", async t => {
  const oldMedia = Object.getOwnPropertyDescriptor(navigator, "mediaDevices");
  t.after(() => {
    cleanup();
    if (oldMedia) Object.defineProperty(navigator, "mediaDevices", oldMedia);
    else Reflect.deleteProperty(navigator, "mediaDevices");
  });
  let opens = 0;
  let stops = 0;
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: {
    async enumerateDevices() {
      return opens ? [{ kind: "videoinput", deviceId: "local-other", label: "USB Camera (0c45:6375)" }]
        : [{ kind: "videoinput", deviceId: "", label: "" }];
    },
    async getUserMedia(constraints) {
      assert.deepEqual(constraints, { video: true, audio: false });
      opens++;
      return { getTracks: () => [{ stop() { stops++; } }] };
    },
    addEventListener() {}, removeEventListener() {},
  } });
  t.mock.method(globalThis, "fetch", async () => Response.json({ available: false, connected: false,
    enabled: false, streaming: false, frame_age_seconds: null }));
  function Harness() {
    const pc = usePcCameras(true);
    return createElement("div", null, createElement(UsbCameras, { pc, language: "pl" }),
      createElement("button", { onClick: pc.detect }, "Detect"));
  }
  render(createElement(Harness));
  assert.ok(await screen.findByRole("article", { name: "USB RGB / IR" }));
  const permission = await screen.findByRole("button", { name: "Zezwól na kamery przeglądarki" });
  await act(async () => fireEvent.click(screen.getByText("Detect")));
  assert.equal(opens, 0);
  await act(async () => fireEvent.click(permission));
  assert.ok(screen.getByRole("article", { name: "USB Camera (0c45:6375)" }));
  assert.equal(opens, 1);
  assert.equal(stops, 1);
});

test("camera inventory never substitutes stale power or exposes unmanaged preview after operator denial", async t => {
  t.after(cleanup);
  const device = { entity_id: "switch.monitoring", name: "Monitoring", device_type: "camera", camera_live: true, state: "on" };
  const props = { language: "pl", devices: [device], pc: { managed: {}, error: "unavailable", inventory: [] },
    states: { on: "Włączone", unknown: "Nieznany" }, offline: false, wifiDenied: false };
  const source = { entity_id: device.entity_id, available: null, enabled: null, streaming: false, managed: true };
  t.mock.method(globalThis, "fetch", async () => new Response(null, { status: 404 }));
  let view;
  await act(async () => { view = render(createElement(CameraInventory, { ...props, wifiStates: [source] })); });
  assert.ok(screen.getByText(/Home Assistant · Nieznany/));
  assert.equal(screen.queryByText(/Home Assistant · Włączone/), null);
  view.rerender(createElement(CameraInventory, { ...props, wifiDenied: true, wifiStates: [] }));
  assert.ok(screen.getByText(/Home Assistant · Stan niedostępny/));
  assert.equal(screen.queryByRole("button", { name: "Monitoring · Testuj obraz" }), null);
  view.rerender(createElement(CameraInventory, { ...props, offline: true, wifiStates: [] }));
  assert.ok(screen.getByText(/Home Assistant · Stan niedostępny/));
  assert.equal(screen.queryByRole("button", { name: "Monitoring · Testuj obraz" }), null);
});
