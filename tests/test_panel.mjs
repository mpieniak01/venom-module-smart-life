import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";

import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import Chart from "chart.js/auto";
import { createElement } from "react";

const { default: SmartHomePage } = createRequire(import.meta.url)(
  "../../../web-next/optional-modules/venom-module-smart-life/page.tsx",
);

const { activityDayAxis, activityPeriodTotalMetrics, dailySleepBars, formatValue, selectActivityPeriodSeries, summarizeActivity, summarizeHeartRate } = createRequire(import.meta.url)(
  "../../../web-next/optional-modules/venom-module-smart-life/activity-data.ts",
);

test("uses a full 24-hour window and fixed local six-hour marks across midnight", () => {
  const end = Date.parse("2026-12-22T07:43:00Z");
  const layout = activityDayAxis(end, "Europe/Warsaw");
  assert.equal(layout.end - layout.start, 24 * 3_600_000);
  assert.deepEqual(layout.ticks.map(at => new Date(at).toISOString()), [
    "2026-12-21T11:00:00.000Z", "2026-12-21T17:00:00.000Z",
    "2026-12-21T23:00:00.000Z", "2026-12-22T05:00:00.000Z",
  ]);
  const summer = activityDayAxis(Date.parse("2026-07-22T07:43:00Z"), "Europe/Warsaw");
  assert.equal(new Date(summer.ticks[0]).toISOString(), "2026-07-21T10:00:00.000Z");
});

test("summarizes archive days without counting gaps or averaging months equally", () => {
  const timezone = "Europe/Warsaw";
  const points = [
    { day: "2026-10-01", value: 60, coverage_days: 3 },
    { day: "2026-11-01", value: null, coverage_days: 0 },
    { day: "2026-12-01", value: 80, coverage_days: 1 },
  ];
  assert.deepEqual(summarizeActivity({ source: "archive", metric: "heart_rate", points }, "all", timezone),
    { sum: 260, average: 65, days: 4 });
  assert.deepEqual(summarizeActivity({ source: "archive", metric: "steps", points }, "all", timezone),
    { sum: 140, average: 35, days: 4 });
  const recent = [
    { day: null, value: 60, at: "2026-12-03T22:30:00Z" },
    { day: null, value: 80, at: "2026-12-03T23:10:00Z" },
    { day: null, value: 100, at: "2026-12-04T00:00:00Z" },
  ];
  assert.deepEqual(summarizeActivity({ source: "archive", metric: "heart_rate", points: recent }, "24h", timezone),
    { sum: 150, average: 75, days: 2 });
});

test("summarizes live 7, 30 and 90 day ranges and keeps the 24h reading", () => {
  const timezone = "Europe/Warsaw";
  const points = [
    { day: "2026-12-01", value: 10, coverage_days: 1 },
    { day: "2026-12-02", value: null, coverage_days: 0 },
    { day: "2026-12-03", value: 30, coverage_days: 1, partial: true },
  ];
  for (const period of ["7d", "30d", "90d"]) {
    assert.deepEqual(summarizeActivity({ source: "health_connect", metric: "steps", points }, period, timezone),
      { sum: 40, average: 20, days: 2 });
    assert.deepEqual(summarizeActivity({ source: "health_connect", metric: "heart_rate", points }, period, timezone),
      { sum: 40, average: 20, days: 2 });
  }
  assert.equal(summarizeActivity({ source: "health_connect", metric: "heart_rate", points }, "24h", timezone), null);
});

test("shows oxygen saturation as an average without a period total", () => {
  const points = [
    { day: "2026-12-01", value: 98, coverage_days: 1 },
    { day: "2026-12-02", value: 96, coverage_days: 1 },
  ];
  assert.deepEqual(summarizeActivity({ source: "archive", metric: "spo2", points }, "7d", "Europe/Warsaw"),
    { sum: 194, average: 97, days: 2 });
  assert.equal(activityPeriodTotalMetrics.has("spo2"), false);
  assert.equal(activityPeriodTotalMetrics.has("sleep"), true);
});

test("summarizes combined periods with one value per archive or live day", () => {
  const point = (day, value) => ({ day, value, coverage_days: 1 });
  const archive = { source: "archive", metric: "steps", points: [point("2026-12-03", 1500), point("2026-12-04", 15)] };
  const live = { source: "health_connect", metric: "steps", points: [point("2026-12-04", 942)] };
  const merged = selectActivityPeriodSeries([archive, live], "7d");
  assert.equal(merged.combined, true);
  assert.deepEqual(summarizeActivity(merged.series, "7d", "Europe/Warsaw"), { sum: 2442, average: 1221, days: 2 });
  assert.equal(selectActivityPeriodSeries([archive, live], "24h"), null);
});

test("combines disjoint daily reports before summarizing movement history", () => {
  const archive = {
    source: "archive", metric: "steps",
    points: [{ day: "2026-12-01", value: 8836, coverage_days: 2 }],
  };
  const live = {
    source: "health_connect", metric: "steps",
    points: [{ day: "2026-12-01", value: 1000, coverage_days: 1 }],
  };
  const selected = selectActivityPeriodSeries([archive, live], "all", true);
  assert.equal(selected.combined, true);
  assert.equal(selected.combinedLiveOnly, false);
  assert.deepEqual(summarizeActivity(selected.series, "all", "Europe/Warsaw"),
    { sum: 9836, average: 9836 / 3, days: 3 });
  const liveOnly = selectActivityPeriodSeries([{ ...archive, source: "mi_fitness" }, live], "all", true);
  assert.equal(liveOnly.combined, true);
  assert.equal(liveOnly.combinedLiveOnly, true);
});

test("heart rate averages sensor readings and avoids counting the same timestamp or day twice", () => {
  const reading = (at, value, day = null, coverage_days = 0) => ({ at, value, day, coverage_days });
  const series = (source, points) => ({ source, metric: "heart_rate", points });
  const live = series("health_connect", [
    reading("2026-12-03T08:00:00Z", 60), reading("2026-12-03T08:02:00Z", 90),
  ]);
  const archive = series("archive", [
    reading("2026-12-03T08:00:00+00:00", 60), reading("2026-12-03T08:01:00Z", 75),
  ]);
  assert.deepEqual(summarizeHeartRate([archive, live], "24h"), { average: 75, coverage: 3 });
  const dailyLive = series("health_connect", [reading("2026-12-03", 90, "2026-12-03", 1)]);
  const dailyArchive = series("archive", [
    reading("2026-12-02", 60, "2026-12-02", 1), reading("2026-12-03", 70, "2026-12-03", 1),
  ]);
  assert.deepEqual(summarizeHeartRate([dailyArchive, dailyLive], "7d"), { average: 75, coverage: 2 });
  const monthlyArchive = { ...dailyArchive, daily_values: { "2026-12-01": 60, "2026-12-02": 60, "2026-12-03": 70 } };
  const monthlyLive = { ...dailyLive, daily_values: { "2026-12-03": 90, "2026-12-04": 110 } };
  assert.deepEqual(summarizeHeartRate([monthlyArchive, monthlyLive], "all"), { average: 80, coverage: 4 });
  assert.deepEqual(summarizeHeartRate([monthlyArchive], "all"), { average: 190 / 3, coverage: 3 });
  assert.equal(summarizeHeartRate([{ ...monthlyLive, daily_values: {} }], "all"), null);
  const resting = { ...live, metric: "resting_heart_rate" };
  assert.equal(summarizeHeartRate([resting], "24h"), null);
});

test("keeps full metres in period summaries and kilometres in short readings", () => {
  assert.equal(formatValue(1500.4, "m", "en", true), "1,500 m");
  assert.equal(formatValue(1500, "m", "en"), "1.5 km");
});

function mockWithoutWeather(t, handler) {
  t.mock.method(globalThis, "fetch", (path, ...args) => path === "/api/loona/v1/reservation" || path === "/api/vision/v1/usb-rgb-ir/devices" || path === "/api/vision/v1/quest/status" || path === "/api/loona/v1/camera/control" || path === "/api/v1/rider/camera/power?refresh=true"
    ? Promise.resolve(new Response(null, { status: 404 }))
    : path.endsWith("/weather/capabilities") || path.endsWith("/smart-tv/capabilities")
    ? Promise.resolve(Response.json({ enabled: false }))
    : handler(path, ...args));
}

function mockFetch(t, handler) {
  mockWithoutWeather(t, (...args) => args[0].endsWith("/activity/capabilities")
    ? Promise.resolve(Response.json({ enabled: false }))
    : handler(...args));
}

test("uses tappable cards only in the mobile Pilot and restores desktop controls on resize", async (t) => {
  const mediaDescriptor = Object.getOwnPropertyDescriptor(window, "matchMedia");
  t.after(() => {
    cleanup();
    if (mediaDescriptor) Object.defineProperty(window, "matchMedia", mediaDescriptor);
    else Reflect.deleteProperty(window, "matchMedia");
  });

  const viewport = new window.EventTarget();
  viewport.matches = true;
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    value: query => {
      assert.equal(query, "(max-width: 800px)");
      return viewport;
    },
  });

  let lamp = {
    entity_id: "light.test", name: "Lampka", power_control: true, state: "off",
    light: { brightness: null, brightness_pct: null, member_brightness: {}, brightness_supported: true,
      rgb_supported: false, rgb: null, kelvin: null, min_kelvin: null, max_kelvin: null },
  };
  const writes = [];
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) return Response.json([lamp]);
    if (path.endsWith("/details")) return Response.json({
      state: lamp.state, readings: [], last_changed: "2026-12-03T08:30:00Z",
    });
    assert.ok(path.endsWith("/light.test/power"));
    const command = JSON.parse(request.body);
    writes.push(command);
    lamp = { ...lamp, state: command.state };
    return Response.json({ confirmed: true, device: lamp });
  });

  const powerLabel = { name: "Lampka · Zasilanie" };
  render(createElement("div", { "data-module-presentation": "embedded" }, createElement(SmartHomePage)));
  const card = await screen.findByRole("button", powerLabel);
  assert.equal(screen.queryByRole("switch", powerLabel), null);
  assert.equal(card.getAttribute("aria-pressed"), "false");
  fireEvent.click(within(card).getByText("Lampka"));
  await waitFor(() => assert.equal(card.getAttribute("aria-pressed"), "true"));
  assert.equal(card.hasAttribute("data-active"), true);

  const options = screen.getByRole("button", { name: "Lampka · Sterowanie" });
  const panel = document.getElementById(options.getAttribute("aria-controls"));
  assert.equal(panel.hidden, true);
  fireEvent.click(options);
  assert.equal(panel.hidden, false);

  act(() => {
    viewport.matches = false;
    viewport.dispatchEvent(new Event("change"));
  });
  assert.equal(screen.queryByRole("button", powerLabel), null);
  assert.equal(screen.getByRole("switch", powerLabel).getAttribute("aria-checked"), "true");
  assert.ok(screen.getByRole("button", { name: "Lampka", exact: true }));
  assert.equal(panel.hidden, false);

  act(() => {
    viewport.matches = true;
    viewport.dispatchEvent(new Event("change"));
  });
  assert.ok(screen.getByRole("button", powerLabel));
  fireEvent.click(screen.getByRole("button", { name: "Lampka · Szczegóły urządzenia" }));
  const dialog = await screen.findByRole("dialog", { name: "Lampka" });
  await within(dialog).findByText("Ostatnia zmiana stanu");
  act(() => {
    viewport.matches = false;
    viewport.dispatchEvent(new Event("change"));
  });
  await within(await screen.findByRole("dialog", { name: "Lampka" })).findByText("Ostatnia zmiana stanu");
  assert.deepEqual(writes, [{ state: "on" }]);

  cleanup();
  render(createElement(SmartHomePage));
  assert.ok(await screen.findByRole("switch", powerLabel));
});

test("shows Home Assistant availability and refreshes controls after recovery", async (t) => {
  const descriptor = Object.getOwnPropertyDescriptor(document, "visibilityState");
  t.after(() => {
    cleanup();
    if (descriptor) Object.defineProperty(document, "visibilityState", descriptor);
    else Reflect.deleteProperty(document, "visibilityState");
  });

  let connected = true;
  let state = "on";
  mockFetch(t, async () => connected
    ? Response.json([{ entity_id: "light.lampka", name: "Lampka", power_control: true, state }])
    : Response.json({ detail: "home_assistant_unreachable" }, { status: 502 })
  );

  render(createElement(SmartHomePage));
  const online = await screen.findByText("Home Assistant · online");
  assert.equal(online.closest("[data-smart-home-status]").parentElement,
    screen.getByRole("tablist", { name: "Smart Home" }).parentElement);
  assert.equal(screen.getByRole("switch", { name: "Lampka · Zasilanie" }).disabled, false);

  connected = false;
  fireEvent.click(screen.getByRole("button", { name: "Odśwież" }));
  await screen.findByText(/Home Assistant nie odpowiada.*Docker Desktop.*home-assistant/);
  const offlinePower = screen.getByRole("switch", { name: "Lampka · Zasilanie" });
  assert.equal(offlinePower.disabled, true);
  assert.equal(offlinePower.style.opacity, "");
  assert.equal(screen.queryByText("Włączone"), null);

  connected = true;
  state = "off";
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  fireEvent(document, new Event("visibilitychange"));
  await screen.findByText("Home Assistant · online");
  await waitFor(() => assert.equal(screen.getByRole("switch", { name: "Lampka · Zasilanie" }).disabled, false));
});

test("refreshes the selected history and ignores a late response from another device", async (t) => {
  t.after(cleanup);
  const devices = [
    { entity_id: "light.lampka", name: "Lampka", state: "on", power_control: true },
    { entity_id: "light.zyrandol", name: "Żyrandol", state: "off", power_control: true },
  ];
  const historyRequests = [];
  const entry = (state) => Response.json([{ kind: "state", points: [{ at: "2026-12-03T08:30:00Z", state }] }]);
  const oldResponse = Promise.withResolvers();
  mockFetch(t, async (path, options) => {
    const url = new URL(path, "http://localhost");
    if (url.pathname.endsWith("/devices")) return Response.json(devices);
    historyRequests.push({ device: url.searchParams.get("device_id"), signal: options.signal });
    if (historyRequests.length === 1) return oldResponse.promise;
    return entry(historyRequests.length === 2 ? "Wynik Żyrandola" : "Odświeżony wynik");
  });

  render(createElement("div", { "data-module-presentation": "embedded" }, createElement(SmartHomePage)));
  await screen.findByText("Home Assistant · online");
  fireEvent.keyDown(screen.getByRole("tab", { name: "Urządzenia" }), { key: "ArrowRight" });
  await waitFor(() => assert.equal(historyRequests.length, 1));
  fireEvent.change(screen.getByRole("combobox", { name: "Urządzenie" }), { target: { value: "light.zyrandol" } });
  await screen.findByText("Wynik Żyrandola");
  assert.equal(historyRequests[0].signal.aborted, true);
  await act(async () => oldResponse.resolve(entry("Spóźniona odpowiedź Lampki")));
  assert.equal(screen.queryByText("Spóźniona odpowiedź Lampki"), null);
  assert.ok(screen.getByText("Wynik Żyrandola"));

  const refresh = screen.getByRole("button", { name: "Odśwież" });
  assert.equal(refresh.closest("header").dataset.activeTab, "history");
  fireEvent.click(refresh);
  await screen.findByText("Odświeżony wynik");
  assert.deepEqual(historyRequests.map(({ device }) => device), ["light.lampka", "light.zyrandol", "light.zyrandol"]);
});


test("shows chart cards for recorded PM2.5 and light activity", async (t) => {
  t.after(cleanup);
  const point = state => ({ at: "2026-12-03T08:30:00Z", state });
  const lamp = { entity_id: "light.lampka", name: "Lampka", state: "on", power_control: true };
  const purifier = { entity_id: "fan.kuchnia", name: "Oczyszczacz", state: "on" };
  const otherLight = { ...lamp, entity_id: "light.other", name: "Drugie światło" };
  mockFetch(t, async (path) => {
    const url = new URL(path, "http://localhost");
    if (url.pathname.endsWith("/devices")) return Response.json([purifier, lamp, otherLight]);
    const entity = url.searchParams.get("device_id");
    if (entity === purifier.entity_id) {
      return Response.json([{ kind: "pm25", points: [point("unknown"), point("42")] }]);
    }
    const state = entity === lamp.entity_id ? "on" : "unavailable";
    return Response.json([{ kind: "state", points: [point(state)] }]);
  });

  render(createElement(SmartHomePage));
  await screen.findByText("Home Assistant · online");
  fireEvent.click(screen.getByRole("tab", { name: "Historia domu" }));
  const air = await screen.findByRole("region", { name: "Trend PM2.5" });
  assert.ok(within(air).getByRole("img", { name: "Trend PM2.5" }));
  assert.ok(within(air).getByText("42 µg/m³"));

  const device = screen.getByRole("combobox", { name: "Urządzenie" });
  fireEvent.change(device, { target: { value: lamp.entity_id } });
  const activity = await screen.findByRole("region", { name: "Aktywność światła" });
  assert.ok(within(activity).getByRole("img", { name: "Aktywność światła" }));
  assert.ok(within(activity).getByText("Włączone"));

  fireEvent.change(device, { target: { value: otherLight.entity_id } });
  await screen.findByText("Niedostępne");
  assert.equal(screen.queryByRole("region", { name: "Aktywność światła" }), null);
});


test("shows verified brightness and submits the latest slider value automatically", async (t) => {
  t.after(cleanup);
  const lamp = {
    entity_id: "light.lampka", name: "Lampka", state: "on", power_control: true,
    light: { brightness: 254, brightness_pct: 99, member_brightness: {}, brightness_supported: true,
      rgb_supported: false, rgb: null, kelvin: null, min_kelvin: null, max_kelvin: null },
  };
  const group = {
    entity_id: "light.group", name: "Światła", state: "on", power_control: true,
    light: { ...lamp.light, brightness: 255, brightness_pct: 100, member_brightness: { "light.lampka": 254 } },
  };
  const commands = [];
  mockFetch(t, async (path, options) => {
    if (path.endsWith("/devices")) return Response.json([lamp, group]);
    const request = JSON.parse(options.body);
    commands.push(request);
    return Response.json({ confirmed: true, device: { ...lamp, light: { ...lamp.light, brightness: request.value } } });
  });
  render(createElement(SmartHomePage));
  const slider = await screen.findByRole("slider", { name: "Lampka · Jasność" });
  const groupSlider = screen.getByRole("slider", { name: "Światła · Jasność" });
  assert.equal(slider.getAttribute("aria-valuetext"), "99%");
  assert.equal(groupSlider.getAttribute("aria-valuetext"), "99%");
  assert.equal(slider.max, "255");

  fireEvent.change(slider, { target: { value: "185" } });
  fireEvent.change(slider, { target: { value: "128" } });
  assert.equal(slider.getAttribute("aria-valuetext"), "50%");
  await waitFor(() => assert.deepEqual(commands, [{ kind: "brightness_raw", value: 128 }]));
  await waitFor(() => assert.equal(groupSlider.getAttribute("aria-valuetext"), "50%"));
});


test("keeps slider input live while a command is pending and sends the latest selection next", async (t) => {
  t.after(cleanup);
  const lamp = {
    entity_id: "light.test", name: "Lampa", state: "on", power_control: true,
    light: { brightness: 255, member_brightness: {}, brightness_supported: true,
      rgb_supported: false, rgb: null, kelvin: null, min_kelvin: null, max_kelvin: null },
  };
  const sent = [];
  const delayed = Promise.withResolvers();
  const response = value => Response.json({ confirmed: true, device: { ...lamp, light: { ...lamp.light, brightness: value } } });
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) return Response.json([lamp]);
    const { value } = JSON.parse(request.body);
    sent.push(value);
    return sent.length === 1 ? delayed.promise : response(value);
  });

  render(createElement(SmartHomePage));
  const slider = await screen.findByRole("slider", { name: "Lampa · Jasność" });
  fireEvent.change(slider, { target: { value: "210" } });
  await waitFor(() => assert.deepEqual(sent, [210]));
  assert.equal(slider.matches(":disabled"), false);
  const power = screen.getByRole("switch", { name: "Lampa · Zasilanie" });
  assert.equal(power.getAttribute("aria-checked"), "true");
  assert.equal(power.disabled, true);
  assert.equal(power.style.opacity, "1");
  fireEvent.change(slider, { target: { value: "180" } });
  fireEvent.change(slider, { target: { value: "120" } });
  assert.equal(slider.value, "120");
  assert.deepEqual(sent, [210]);
  await act(async () => delayed.resolve(response(210)));
  assert.equal(slider.value, "120");
  await waitFor(() => assert.deepEqual(sent, [210, 120]));
  assert.equal(slider.value, "120");
});


test("opens one device's controls and adjusts relative to a horizontal drag from either side", async (t) => {
  t.after(cleanup);
  const lamp = {
    entity_id: "light.test", name: "Lampa", state: "on", power_control: true,
    light: { brightness: 255, member_brightness: {}, brightness_supported: true,
      rgb_supported: false, rgb: null, kelvin: null, min_kelvin: null, max_kelvin: null },
  };
  const sent = [];
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) {
      return Response.json([lamp, { ...lamp, entity_id: "light.other", name: "Druga" }]);
    }
    const { value } = JSON.parse(request.body);
    sent.push(value);
    return Response.json({ confirmed: true, device: { ...lamp, light: { ...lamp.light, brightness: value } } });
  });

  render(createElement(SmartHomePage));
  const controls = await screen.findByRole("button", { name: "Lampa · Sterowanie" });
  const panel = document.getElementById(controls.getAttribute("aria-controls"));
  assert.equal(controls.getAttribute("aria-expanded"), "false");
  assert.ok(panel.classList.contains("hidden"));
  assert.ok(panel.classList.contains("lg:block"));
  fireEvent.click(controls);
  assert.equal(controls.getAttribute("aria-expanded"), "true");
  assert.equal(panel.classList.contains("hidden"), false);
  fireEvent.click(screen.getByRole("button", { name: "Druga · Sterowanie" }));
  assert.equal(controls.getAttribute("aria-expanded"), "false");
  fireEvent.click(controls);

  const slider = within(panel).getByRole("slider", { name: "Lampa · Jasność" });
  t.mock.method(slider, "getBoundingClientRect", () => ({ width: 220 }));
  function touch(type, x, y) {
    const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y });
    Object.defineProperties(event, {
      pointerId: { value: 1 }, pointerType: { value: "touch" }, isPrimary: { value: true },
    });
    fireEvent(slider, event);
    return event;
  }

  assert.equal(touch("pointerdown", 50, 20).defaultPrevented, true);
  touch("pointerup", 50, 20);
  touch("pointerdown", 50, 20);
  touch("pointermove", 53, 38);
  touch("pointermove", 125, 68);
  touch("pointercancel", 125, 68);
  assert.equal(slider.value, "255");
  assert.deepEqual(sent, []);

  // At maximum brightness the thumb is on the right, but the drag starts on the left.
  touch("pointerdown", 92, 20);
  touch("pointermove", 32, 22);
  touch("pointerup", 32, 22);
  assert.equal(slider.value, "179");
  await waitFor(() => assert.deepEqual(sent, [179]));

  touch("pointerdown", 24, 20);
  touch("pointermove", 52, 22);
  touch("pointerup", 52, 22);
  assert.equal(slider.value, "215");
  await waitFor(() => assert.deepEqual(sent, [179, 215]));
});


test("puts the outlet switch and available vacuum actions next to device names", async (t) => {
  t.after(cleanup);
  let plug = { entity_id: "switch.outlet", name: "Gniazdko", power_control: true, state: "off" };
  let vacuum = { entity_id: "vacuum.test", name: "H40", power_control: false, state: "docked", vacuum_actions: ["start"] };
  const commands = [];
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) return Response.json([plug, vacuum]);
    commands.push([path.split("/").at(-1), JSON.parse(request.body)]);
    const device = path.endsWith("/power") ? (plug = { ...plug, state: "on" }) :
      (vacuum = { ...vacuum, state: "cleaning", vacuum_actions: ["pause", "stop", "return_to_base"] });
    return Response.json({ confirmed: true, device });
  });

  render(createElement(SmartHomePage));
  const toggle = await screen.findByRole("switch", { name: "Gniazdko · Zasilanie" });
  assert.equal(toggle.closest("header"), screen.getByRole("heading", { name: "Gniazdko" }).closest("header"));
  assert.equal(toggle.getAttribute("aria-checked"), "false");
  fireEvent.click(toggle);
  await waitFor(() => assert.equal(toggle.getAttribute("aria-checked"), "true"));
  assert.equal(screen.queryByText("Włączone"), null);
  const disclosure = screen.getByRole("button", { name: "H40 · Sterowanie" });
  const panel = document.getElementById(disclosure.getAttribute("aria-controls"));
  assert.equal(disclosure.getAttribute("aria-expanded"), "false");
  assert.ok(panel.classList.contains("hidden"));
  assert.equal(screen.getByText("W bazie").parentElement, panel);
  fireEvent.click(disclosure);
  assert.equal(disclosure.getAttribute("aria-expanded"), "true");
  assert.equal(panel.classList.contains("hidden"), false);

  const start = screen.getByRole("button", { name: "H40 · Rozpocznij sprzątanie" });
  assert.equal(start.closest("header"), screen.getByRole("heading", { name: "H40" }).closest("header"));
  fireEvent.click(start);
  await screen.findByRole("button", { name: "H40 · Wróć do bazy" });
  assert.deepEqual(commands, [["power", { state: "on" }], ["vacuum", { action: "start" }]]);
});


test("opens live device details from the name and carries the device to history", async (t) => {
  t.after(cleanup);
  const paths = [];
  mockFetch(t, async path => {
    paths.push(path);
    if (path.endsWith("/devices")) return Response.json([
      { entity_id: "light.test", name: "Lampa", state: "on", power_control: true },
      { entity_id: "vacuum.test", name: "H40", state: "docked", power_control: false, vacuum_actions: ["start"] },
    ]);
    if (path.endsWith("/details")) return Response.json({
      state: "docked", last_changed: "2026-12-03T08:30:00Z", last_updated: null,
      color_mode: null, effect: null,
      vacuum_map: { active: "Plan A", rooms: ["A", "B"], backups: 1, map_reference: true, route_reference: false },
      readings: [{ entity_id: "sensor.battery", name: "Akumulator", state: "100", unit: "%" }],
    });
    return Response.json([]);
  });

  render(createElement(SmartHomePage));
  const name = await screen.findByRole("button", { name: "H40", exact: true });
  assert.equal(paths.some(path => path.endsWith("/details")), false);
  fireEvent.click(name);
  const dialog = await screen.findByRole("dialog", { name: "H40" });
  await within(dialog).findByText("100 %");
  assert.ok(within(dialog).getByText("Akumulator"));
  assert.ok(within(dialog).getByText("Plan A"));
  assert.ok(within(dialog).getByText("2 · A, B"));
  assert.match(within(dialog).getByText("Odnośnik do trasy").parentElement.textContent, /Brak danych/);
  assert.ok(within(dialog).getByText("Ostatnia zmiana stanu"));
  assert.ok(paths.some(path => path.endsWith("/vacuum.test/details")));

  fireEvent.click(within(dialog).getByRole("button", { name: "Historia" }));
  await waitFor(() => assert.equal(screen.queryByRole("dialog"), null));
  await waitFor(() => assert.equal(screen.getByRole("combobox", { name: "Urządzenie" }).value, "vacuum.test"));
  assert.ok(paths.some(path => path.includes("device_id=vacuum.test")));
});


test("refreshes silently and ignores stale device reads after a command", async (t) => {
  const visibility = Object.getOwnPropertyDescriptor(document, "visibilityState");
  t.after(() => {
    cleanup();
    if (visibility) Object.defineProperty(document, "visibilityState", visibility);
    else Reflect.deleteProperty(document, "visibilityState");
  });
  const device = { entity_id: "switch.outlet", name: "Gniazdko", power_control: true, state: "on" };
  const oldRead = Promise.withResolvers();
  let staleSignal;
  let reads = 0;
  const writes = [];
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) {
      reads += 1;
      if (reads === 1) return Response.json([device]);
      staleSignal = request.signal;
      return oldRead.promise;
    }
    writes.push(JSON.parse(request.body));
    return Response.json({ confirmed: true, device: { ...device, state: "off" } });
  });

  render(createElement(SmartHomePage));
  const toggle = await screen.findByRole("switch", { name: "Gniazdko · Zasilanie" });
  const refresh = screen.getByRole("button", { name: "Odśwież" });
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  fireEvent(document, new Event("visibilitychange"));
  await waitFor(() => assert.equal(reads, 2));
  assert.equal(toggle.disabled, false);
  assert.equal(refresh.disabled, false);

  fireEvent.click(toggle);
  await waitFor(() => assert.equal(toggle.getAttribute("aria-checked"), "false"));
  assert.equal(staleSignal.aborted, true);
  assert.deepEqual(writes, [{ state: "off" }]);
  await act(async () => oldRead.resolve(Response.json([device])));
  assert.equal(toggle.getAttribute("aria-checked"), "false");
});


test("keeps direct scene activation separate from the effects disclosure", async (t) => {
  t.after(cleanup);
  const actions = [];
  let loads = 0;
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/scenes")) {
      loads += 1;
      return Response.json([
        {
          id: "evening", name: "Wieczór", available: true, description: "Światło do odpoczynku.",
          lights: [
            { entity_id: "light.lamp", name: "Lampka", state: "on", brightness_pct: 25, color_temp_kelvin: 2700 },
            { entity_id: "light.ceiling", name: "Żyrandol", state: "off", brightness_pct: null, color_temp_kelvin: null },
          ],
        },
        { id: "unavailable", name: "Dobranoc", available: false },
      ]);
    }
    actions.push([path, request.method]);
    return Response.json({ accepted: true });
  });
  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Sceny" }));
  const eveningAction = await screen.findByRole("button", { name: "Uruchom scenę · Wieczór" });
  const evening = eveningAction.closest("li");
  const disclosure = within(evening).getByRole("button", { name: "Wieczór · Szczegóły sceny" });
  assert.equal(disclosure.getAttribute("aria-expanded"), "false");
  assert.equal(eveningAction.disabled, false);

  fireEvent.click(disclosure);
  assert.equal(disclosure.getAttribute("aria-expanded"), "true");
  assert.deepEqual(actions, []);
  const effects = within(evening).getByRole("list", { name: "Ustawienia po uruchomieniu" });
  within(effects).getByText("Lampka");
  within(effects).getByText("Jasność 25%");
  within(effects).getByText("Temperatura barwowa 2700 K");
  within(effects).getByText("Wyłączy");
  within(evening).getByText("Światło do odpoczynku.");
  assert.equal(effects.contains(eveningAction), false);

  const unavailableAction = screen.getByRole("button", { name: "Uruchom scenę · Dobranoc" });
  const unavailable = unavailableAction.closest("li");
  fireEvent.click(within(unavailable).getByRole("button", { name: "Dobranoc · Szczegóły sceny" }));
  within(unavailable).getByText("Brak podglądu ustawień dla tej sceny.");
  assert.equal(unavailableAction.disabled, true);
  assert.equal(disclosure.getAttribute("aria-expanded"), "false");
  assert.deepEqual(actions, []);

  fireEvent.click(eveningAction);
  await waitFor(() => assert.equal(eveningAction.disabled, false));
  assert.equal(within(evening).queryByText("Home Assistant przyjął polecenie sceny."), null);
  assert.deepEqual(actions, [["/api/v1/smart-home/scenes/evening/activate", "POST"]]);
  assert.equal(disclosure.getAttribute("aria-expanded"), "false");

  fireEvent.click(disclosure);
  fireEvent.click(screen.getByRole("button", { name: "Odśwież sceny" }));
  await waitFor(() => assert.equal(loads, 2));
  assert.equal(disclosure.getAttribute("aria-expanded"), "true");
  assert.equal(actions.length, 1);
});


test("edits Venom scenes without rounding stored light settings", async (t) => {
  t.after(cleanup);
  const scenePath = "/api/v1/smart-home/scenes";
  const actions = [];
  let scenes = [];
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path === scenePath && !request?.method) return Response.json(scenes);
    if (path === scenePath + "/capabilities") {
      return Response.json([{ entity_id: "light.lamp", name: "Lampka", brightness: true, color_temperature: true }]);
    }
    const payload = request.body ? JSON.parse(request.body) : undefined;
    actions.push([path, request.method, payload]);
    if (request.method === "DELETE") {
      scenes = [];
      return new Response(null, { status: 204 });
    }
    const light = payload.lights["light.lamp"];
    scenes = [{ id: "wieczor", name: payload.name, editable: true, available: true, revision: request.method === "PUT" ? 2 : 1,
      lights: [{ entity_id: "light.lamp", name: "Lampka", ...light, brightness: 63, brightness_pct: 25 }] }];
    return Response.json(scenes[0]);
  });
  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Sceny" }));
  const create = await screen.findByRole("button", { name: "Nowa scena" });
  await waitFor(() => assert.equal(create.disabled, false));
  fireEvent.click(create);
  fireEvent.change(screen.getByLabelText("Nazwa sceny"), { target: { value: "Wieczór" } });
  fireEvent.click(await screen.findByRole("checkbox", { name: "Lampka" }));
  fireEvent.change(screen.getByRole("spinbutton", { name: "Jasność (%)" }), { target: { value: "25" } });
  fireEvent.click(screen.getByRole("button", { name: "Zapisz" }));
  await screen.findByText("Zapisano scenę.");
  const newId = actions[0][2].id;
  assert.match(newId, /^wieczor_[0-9a-f]{32}$/);
  assert.deepEqual(actions[0], [scenePath, "POST", { id: newId, name: "Wieczór", description: null,
    lights: { "light.lamp": { state: "on", brightness: 64 } } }]);

  fireEvent.click(await screen.findByRole("button", { name: "Wieczór · Szczegóły sceny" }));
  fireEvent.click(screen.getByRole("button", { name: "Edytuj scenę" }));
  fireEvent.change(screen.getByLabelText("Nazwa sceny"), { target: { value: "Wieczór w salonie" } });
  const save = screen.getByRole("button", { name: "Zapisz" });
  await waitFor(() => assert.equal(save.disabled, false));
  fireEvent.click(save);
  await screen.findByRole("button", { name: "Uruchom scenę · Wieczór w salonie" });
  assert.deepEqual(actions[1], [scenePath + "/wieczor", "PUT", { name: "Wieczór w salonie", description: null, revision: 1,
    lights: { "light.lamp": { state: "on", brightness: 63 } } }]);

  fireEvent.click(screen.getByRole("button", { name: "Edytuj scenę" }));
  fireEvent.click(screen.getByRole("button", { name: "Usuń scenę" }));
  screen.getByText("Czy usunąć tę scenę?");
  fireEvent.click(screen.getByRole("button", { name: "Usuń scenę" }));
  await screen.findByText("Usunięto scenę.");
  assert.deepEqual(actions[2], [scenePath + "/wieczor?revision=2", "DELETE", undefined]);
});


test("renders camera detections and does not print encoded event states as sensor values", async (t) => {
  t.after(cleanup);
  mockFetch(t, async path => path.endsWith("/devices") ? Response.json([
    { entity_id: "switch.camera", name: "Monitoring", state: "on", power_control: true, device_type: "camera" },
  ]) : Response.json([{ kind: "event", label: "Wykrycie ruchu", points: [
    { at: "2026-12-03T08:30:00Z", state: "detected" },
  ] }]));
  render(createElement(SmartHomePage));
  await screen.findByText("Home Assistant · online");
  fireEvent.click(screen.getByRole("tab", { name: "Historia domu" }));
  assert.ok(await screen.findByText("Wykrycie ruchu"));
  assert.ok(screen.getByText("Wykryto"));
  assert.equal(screen.queryByText("detected"), null);
});


test("TV keeps volume feedback local and leaves other devices available", async (t) => {
  t.after(cleanup);
  const television = { volume_step: true, muted: false, apps: ["Netflix", "YouTube"], music: true, remote: true };
  const tv = { entity_id: "media_player.philips", name: "Philips", state: "on", power_control: false, television };
  const commands = [];
  const firstVolume = Promise.withResolvers();
  mockFetch(t, async (path, options) => {
    if (path.endsWith("/devices")) return Response.json([tv, { entity_id: "switch.test", name: "Lampka", power_control: true, state: "off" }]);
    assert.match(path, /media_player\.philips\/television$/);
    const command = JSON.parse(options.body);
    commands.push(command);
    if (commands.length === 1) await firstVolume.promise;
    if (command.action === "mute") {
      return Response.json({ device: { ...tv, television: { ...television, muted: true } }, confirmed: true });
    }
    return Response.json({ device: tv, accepted: true, confirmed: false });
  });

  render(createElement(SmartHomePage));
  const volumeUp = await screen.findByRole("button", { name: "Głośniej" });
  const lamp = screen.getByRole("switch", { name: "Lampka · Zasilanie" });
  volumeUp.focus();
  fireEvent.click(volumeUp);
  assert.equal(volumeUp.getAttribute("aria-disabled"), "true");
  assert.equal(volumeUp.disabled, false);
  assert.equal(lamp.disabled, false);
  assert.equal(screen.getByRole("button", { name: "Odśwież" }).disabled, false);
  assert.equal(document.activeElement, volumeUp);
  fireEvent.click(volumeUp);
  assert.deepEqual(commands, [{ action: "volume_up" }]);
  firstVolume.resolve();
  await waitFor(() => assert.equal(volumeUp.getAttribute("aria-disabled"), "false"));
  assert.equal(document.querySelector("[data-smart-home-feedback]"), null);
  assert.equal(document.activeElement, volumeUp);
  const apps = screen.getByRole("group", { name: "Aplikacja TV" });
  const pad = screen.getByRole("group", { name: "Pilot TV" });
  const following = window.Node.DOCUMENT_POSITION_FOLLOWING;
  assert.ok(volumeUp.compareDocumentPosition(pad) & following);
  assert.ok(pad.compareDocumentPosition(apps) & following);
  assert.equal(within(apps).getAllByRole("button").length, 2);
  assert.ok(within(apps).getByRole("button", { name: "YouTube", exact: true }));
  assert.equal(screen.queryByRole("combobox", { name: "Aplikacja TV" }), null);
  const netflix = within(apps).getByRole("button", { name: "Netflix" });
  netflix.focus();
  fireEvent.click(netflix);
  await waitFor(() => assert.deepEqual(commands.at(-1), { action: "app", option: "Netflix" }));
  assert.equal(document.activeElement, netflix);
  await waitFor(() => assert.equal(screen.getByRole("button", { name: "Wycisz" }).getAttribute("aria-disabled"), "false"));
  fireEvent.click(screen.getByRole("button", { name: "Wycisz" }));
  await screen.findByRole("button", { name: "Wyłącz wyciszenie" });
  fireEvent.click(screen.getByRole("button", { name: "Włącz muzykę z YouTube" }));
  await waitFor(() => assert.deepEqual(commands, [
    { action: "volume_up" }, { action: "app", option: "Netflix" },
    { action: "mute", muted: true }, { action: "music" },
  ]));
});


test("shows TV power while playing and disables directions Home Assistant does not support", async (t) => {
  t.after(cleanup);
  const power = { state: "on", can_turn_on: false, can_turn_off: true };
  const tv = {
    entity_id: "media_player.philips", name: "Philips", state: "playing", power_control: true,
    television: { power, volume_step: true, muted: null, apps: [], music: false },
  };
  const sent = [];
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) return Response.json([tv]);
    sent.push([path, JSON.parse(request.body)]);
    return Response.json({
      device: { ...tv, state: "off", television: { ...tv.television, power: { ...power, state: "off" } } },
      confirmed: true,
    });
  });
  render(createElement(SmartHomePage));
  const toggle = await screen.findByRole("switch", { name: "Philips · Zasilanie" });
  assert.equal(toggle.getAttribute("aria-checked"), "true");
  assert.equal(toggle.disabled, false);
  fireEvent.click(toggle);
  await waitFor(() => assert.equal(toggle.getAttribute("aria-checked"), "false"));
  assert.equal(toggle.disabled, true);
  assert.deepEqual(sent, [["/api/v1/smart-home/devices/media_player.philips/power", { state: "off" }]]);
});


test("groups Ambilight in the TV card and sends its commands to the light", async (t) => {
  t.after(cleanup);
  const light = {
    entity_id: "light.ambilight", name: "Ambilight", state: "off", power_control: true,
  };
  const tv = {
    entity_id: "media_player.philips", name: "Philips", state: "on", power_control: false,
    television: { ambilight: light.entity_id, volume_step: true, muted: null, apps: [], music: false },
  };
  const sent = [];
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) return Response.json([tv, light]);
    sent.push([path, JSON.parse(request.body)]);
    return Response.json({ device: { ...light, state: "on" }, confirmed: true });
  });

  render(createElement(SmartHomePage));
  const tvCard = (await screen.findByRole("heading", { name: "Philips" })).closest("article");
  const power = within(tvCard).getByRole("switch", { name: "Ambilight · Zasilanie" });
  assert.equal(screen.getAllByRole("article").length, 1);
  assert.equal(power.getAttribute("aria-checked"), "false");
  fireEvent.click(power);
  await waitFor(() => assert.equal(power.getAttribute("aria-checked"), "true"));
  assert.deepEqual(sent, [["/api/v1/smart-home/devices/light.ambilight/power", { state: "on" }]]);
});


test("TV remote keeps direction keys ordered and handles Enter only within the pad", async (t) => {
  t.after(cleanup);
  const television = { volume_step: false, muted: null, apps: ["Netflix", "YouTube", "Prime Video"], music: false, remote: true };
  const tv = { entity_id: "media_player.philips", name: "Philips", state: "on", power_control: false, television };
  const requests = [];
  const first = Promise.withResolvers();
  mockFetch(t, async (path, options) => {
    if (path.endsWith("/devices")) return Response.json([tv]);
    requests.push(JSON.parse(options.body));
    if (requests.length === 1) await first.promise;
    return Response.json({ device: tv, accepted: true, confirmed: false });
  });

  render(createElement(SmartHomePage));
  const pad = await screen.findByRole("group", { name: "Pilot TV" });
  fireEvent.keyDown(screen.getByRole("combobox", { name: "Aplikacja TV" }), { key: "Enter" });
  assert.deepEqual(requests, []);
  fireEvent.click(within(pad).getByRole("button", { name: "W lewo" }));
  fireEvent.keyDown(pad, { key: "ArrowDown" });
  fireEvent.keyDown(within(pad).getByRole("button", { name: "W lewo" }), { key: "Enter" });
  assert.deepEqual(requests, [{ action: "remote", key: "left" }]);
  first.resolve();
  await waitFor(() => assert.deepEqual(requests, [
    { action: "remote", key: "left" },
    { action: "remote", key: "down" },
    { action: "remote", key: "ok" },
  ]));
  await waitFor(() => assert.equal(screen.getByRole("combobox", { name: "Aplikacja TV" }).disabled, false));
  fireEvent.click(screen.getByRole("button", { name: "Wstecz" }));
  await waitFor(() => assert.deepEqual(requests.at(-1), { action: "remote", key: "back" }));
});


test("a rejected app launch keeps the choice, focus and other TV controls available", async (t) => {
  t.after(cleanup);
  const television = { volume_step: true, muted: false, apps: ["Netflix", "Disney+", "YouTube"], music: true, remote: true };
  const tv = { entity_id: "media_player.philips", name: "Philips", state: "on", power_control: false, television };
  mockFetch(t, async (path) => path.endsWith("/devices")
    ? Response.json([tv])
    : Response.json({ detail: "television_app_launch_failed" }, { status: 502 }));

  render(createElement(SmartHomePage));
  const apps = await screen.findByRole("combobox", { name: "Aplikacja TV" });
  fireEvent.change(apps, { target: { value: "Disney+" } });
  const launch = screen.getByRole("button", { name: "Uruchom" });
  launch.focus();
  fireEvent.click(launch);
  await screen.findByText("Nie udało się uruchomić aplikacji. Możesz otworzyć ją pilotem.");
  assert.equal(apps.value, "Disney+");
  assert.equal(document.activeElement, launch);
  assert.equal(screen.getByRole("button", { name: "OK" }).disabled, false);
  assert.ok(screen.getByText("Home Assistant · online"));
});


test("one-off YouTube links use a separate action and leave the music shortcut intact", async (t) => {
  t.after(cleanup);
  const television = { volume_step: false, muted: null, apps: [], music: true, youtube_link: true };
  const tv = { entity_id: "media_player.philips", name: "Philips", state: "on", power_control: false, television };
  const commands = [];
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) return Response.json([tv]);
    commands.push(JSON.parse(request.body));
    return Response.json({ device: tv, accepted: true, confirmed: false });
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByText("Odtwórz link YouTube"));
  const linkField = screen.getByRole("textbox", { name: "Link do filmu lub transmisji" });
  const url = "https://youtu.be/qJi_J_xg-Ro";
  fireEvent.change(linkField, { target: { value: url } });
  fireEvent.click(screen.getByRole("button", { name: "Odtwórz", exact: true }));
  await waitFor(() => assert.equal(linkField.readOnly, false));
  assert.equal(screen.queryByText("Home Assistant przyjął link."), null);
  assert.equal(linkField.value, url);
  fireEvent.click(screen.getByRole("button", { name: "Włącz muzykę z YouTube" }));
  await waitFor(() => assert.deepEqual(commands, [
    { action: "youtube_link", url }, { action: "music" },
  ]));
});


test("a new TV app launch clears old feedback and locks the remote until the launch returns", async (t) => {
  t.after(cleanup);
  const television = { volume_step: false, muted: null, apps: ["Netflix", "YouTube"], music: false, remote: true };
  const tv = { entity_id: "media_player.philips", name: "Philips", state: "on", power_control: false, television };
  const appLaunch = Promise.withResolvers();
  const commands = [];
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) return Response.json([tv]);
    const command = JSON.parse(request.body);
    commands.push(command);
    if (command.action === "remote") return Response.json({ detail: "television_action_unsupported" }, { status: 422 });
    await appLaunch.promise;
    return Response.json({ device: tv, accepted: true, confirmed: false });
  });

  render(createElement(SmartHomePage));
  const ok = await screen.findByRole("button", { name: "OK" });
  fireEvent.click(ok);
  await screen.findByText("Nie udało się potwierdzić polecenia. Odśwież stan urządzenia.");
  fireEvent.click(screen.getByRole("button", { name: "Netflix" }));
  await screen.findByText("Uruchamiam aplikację…");
  assert.equal(ok.disabled, true);
  assert.equal(screen.queryByText("Nie udało się potwierdzić polecenia. Odśwież stan urządzenia."), null);
  fireEvent.click(ok);
  assert.deepEqual(commands, [{ action: "remote", key: "ok" }, { action: "app", option: "Netflix" }]);
  appLaunch.resolve();
  await waitFor(() => assert.equal(ok.disabled, false));
  assert.equal(screen.queryByText("Home Assistant przyjął polecenie."), null);
});

function activityResponse(period, value) {
  const at = "2026-12-03T08:30:00Z";
  const point = { at, day: "2026-12-03", value, count: 1, partial: true };
  return Response.json({
    period,
    timezone: "Europe/Warsaw",
    last_measurement_at: at,
    last_synced_at: at,
    sleep_sessions: [],
    workouts: [{ start: at, end: at, source: "health_connect", writer: "mi_fitness", label: "walking", minutes: 25, meters: 1400, kcal: 73 }],
    series: [
      { metric: "steps", source: "android", unit: "steps", points: [{ ...point, value: 123 }], latest: { ...point, value: 123 } },
      { metric: "steps", source: "mi_fitness", unit: "steps", points: [point], latest: point },
      { metric: "heart_rate", source: "health_connect", writer: "mi_fitness", unit: "bpm", points: [point], latest: point },
      { metric: "stress", source: "archive", unit: "score", points: [point], latest: point },
      { metric: "resting_heart_rate", source: "archive", unit: "bpm",
        points: [{ ...point, value: 58 }], latest: { ...point, value: 58 } },
      ...(period === "24h" ? [] : [
        { metric: "distance", source: "health_connect", unit: "m", points: [point], latest: point },
        { metric: "active_calories", source: "health_connect", unit: "kcal", points: [point], latest: point },
      ]),
    ],
  });
}

test("only requests personal activity after selecting the enabled tab and uses the selected period", async (t) => {
  t.after(cleanup);
  const requests = [];
  const first = Promise.withResolvers();
  mockWithoutWeather(t, async (path, options) => {
    const url = new URL(path, "http://localhost");
    if (url.pathname.endsWith("/devices")) {
      return Response.json({ detail: "home_assistant_unreachable" }, { status: 502 });
    }
    assert.equal(options.cache, "no-store");
    if (url.pathname.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    const period = url.searchParams.get("period");
    requests.push({ period, signal: options.signal });
    return requests.length === 1 ? first.promise : activityResponse(period, 271);
  });

  render(createElement(SmartHomePage));
  const activityTab = await screen.findByRole("tab", { name: "Aktywność użytkownika" });
  assert.equal(requests.length, 0);
  fireEvent.keyDown(screen.getByRole("tab", { name: "Smart Home" }), { key: "End" });
  assert.equal(document.activeElement?.id, activityTab.id);
  assert.equal(Boolean(screen.queryByRole("tablist", { name: "Smart Home" })), false);
  assert.equal(activityTab.getAttribute("aria-selected"), "true");
  await waitFor(() => assert.equal(requests.length, 1));
  assert.equal(requests[0].period, "7d");
  assert.ok(document.querySelector("#smart-life-panel-activity [data-smart-life-loading]"));
  assert.equal(screen.queryByRole("region", { name: "Kroki" }), null);

  fireEvent.change(await screen.findByRole("combobox", { name: "Zakres aktywności" }), { target: { value: "30d" } });
  const steps = within(await screen.findByRole("region", { name: "Kroki" }));
  assert.ok(await steps.findByText("271 / 271"));
  assert.ok(steps.getByRole("img", { name: "Kroki" }));
  assert.ok(steps.getByText("Próbka Androida"));
  assert.equal(steps.queryByText("123"), null);
  assert.ok(steps.getByText(/Niepełny okres/));
  fireEvent.click(steps.getByText("Pokaż dane"));
  await waitFor(() => assert.ok(steps.queryByRole("table")));
  assert.ok(steps.getByText("123"));
  assert.equal(Boolean(screen.queryByText(/Home Assistant nie odpowiada/)), false);
  assert.equal(requests[0].signal.aborted, true);
  await act(async () => first.resolve(activityResponse("7d", 999)));
  assert.equal(steps.queryByText("999 / 999"), null);

  fireEvent.click(screen.getByRole("button", { name: "Odśwież" }));
  await waitFor(() => assert.deepEqual(requests.map(request => request.period), ["7d", "30d", "30d"]));
  const distance = within(screen.getByRole("region", { name: "Dystans" }));
  assert.ok(await distance.findByText("Health Connect · Sumy dobowe"));
  assert.ok(screen.getByText(/Ostatnia synchronizacja z telefonu/));
  assert.ok(screen.getByRole("region", { name: "Kalorie aktywne" }));
  const workouts = within(screen.getByRole("region", { name: "Treningi" }));
  assert.ok(workouts.getByText("Spacer"));
  assert.ok(workouts.getByText("Mi Fitness · przez Health Connect"));
  const heart = within(screen.getByRole("region", { name: "Tętno" }));
  assert.ok(heart.getByText("Mi Fitness · przez Health Connect"));
  assert.ok(heart.getByText("271 bpm"));
  assert.ok(heart.getByText(/Średnia okresu · Dni z danymi 1/));
  assert.equal(heart.queryByText("271 bpm / 271 bpm"), null);
  assert.equal(screen.queryByRole("region", { name: "Tętno spoczynkowe" }), null);
  const diagnostics = screen.getByRole("region", { name: "Import i diagnostyka" });
  assert.ok(within(diagnostics).getByText("Skąd są dane?"));
  assert.equal(diagnostics.parentElement.lastElementChild, diagnostics);
  assert.ok(diagnostics.classList.contains("glass-panel"));
  assert.ok(workouts.getByText(/1,4 km · 73 kcal/));

  const stress = within(await screen.findByRole("region", { name: "Stres" }));
  assert.ok(stress.getByText("271"));
  assert.ok(stress.getByText(/Średnia okresu · Dni z danymi 1/));
  assert.equal(screen.queryByText("Dodatkowe pomiary"), null);
  fireEvent.change(await screen.findByRole("combobox", { name: "Zakres aktywności" }), { target: { value: "24h" } });
  await waitFor(() => assert.equal(requests.at(-1).period, "24h"));
  const hourly = within(await screen.findByRole("region", { name: "Kroki" }));
  assert.ok(await hourly.findByText("271"));
  assert.equal(hourly.queryByText("271 / 271"), null);
  assert.equal(Boolean(screen.queryByRole("region", { name: "Dystans" })), false);
});

test("uses the same 24-hour axis for sparse pulse readings and hourly activity totals", async t => {
  t.after(cleanup);
  const now = Date.now();
  mockWithoutWeather(t, async path => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    const period = new URL(path, "http://localhost").searchParams.get("period");
    const payload = await activityResponse(period, 72).json();
    if (period === "24h") {
      const reading = (hours, value) => ({ at: new Date(now - hours * 3_600_000).toISOString(),
        day: null, value, count: 1, partial: false });
      const steps = reading(16, 123);
      const pulse = reading(2, 72);
      payload.series = [
        { metric: "steps", source: "health_connect", unit: "steps", points: [steps], latest: steps },
        { metric: "heart_rate", source: "health_connect", unit: "bpm", points: [pulse], latest: pulse },
      ];
    }
    return Response.json(payload);
  });
  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Aktywność użytkownika" }));
  fireEvent.change(await screen.findByRole("combobox", { name: "Zakres aktywności" }), { target: { value: "24h" } });
  const canvas = async name => await screen.findByRole("img", { name });
  const stepsCanvas = await canvas("Kroki");
  const pulseCanvas = await canvas("Tętno");
  await waitFor(() => {
    const steps = Chart.getChart(stepsCanvas)?.scales.x;
    const pulse = Chart.getChart(pulseCanvas)?.scales.x;
    assert.ok(steps && pulse);
    assert.equal(steps.max - steps.min, 24 * 3_600_000);
    assert.equal(steps.min, pulse.min);
    assert.equal(steps.max, pulse.max);
    assert.deepEqual(steps.ticks.map(tick => tick.value), pulse.ticks.map(tick => tick.value));
    assert.deepEqual(steps.ticks.map(tick => tick.value), activityDayAxis(steps.max, "Europe/Warsaw").ticks);
    assert.ok(steps.ticks.every(tick => ["00:00", "06:00", "12:00", "18:00"].includes(tick.label[0])));
  });
});

test("shows today's Health Connect total above the hourly chart for both live filters", async (t) => {
  t.after(cleanup);
  mockWithoutWeather(t, async path => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    const period = new URL(path, "http://localhost").searchParams.get("period");
    const payload = await activityResponse(period, 547).json();
    if (period === "24h") {
      const [android, watch] = payload.series;
      android.synced = true;
      watch.synced = true;
      payload.today_totals = {
        steps: { value: 1295, unit: "steps", at: "2026-12-03T19:42:00Z" },
        distance: { value: 460, unit: "m", at: null },
      };
    }
    return Response.json(payload);
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Aktywność użytkownika" }));
  fireEvent.change(await screen.findByRole("combobox", { name: "Zakres aktywności" }), { target: { value: "24h" } });
  const steps = within(await screen.findByRole("region", { name: "Kroki" }));
  const total = new Intl.NumberFormat("pl").format(1295);
  assert.ok(await steps.findByText(total));
  assert.ok(steps.getByText(/^Dzisiaj · Health Connect/));
  assert.ok(steps.getByRole("img", { name: "Kroki" }));
  const distance = within(screen.getByRole("region", { name: "Dystans" }));
  assert.ok(distance.getByText("460 m"));

  const filter = screen.getByRole("combobox", { name: "Źródło aktywności" });
  fireEvent.change(filter, { target: { value: "live" } });
  assert.ok(steps.getByText(total));
  assert.ok(steps.getByText("Próbka Androida"));
  assert.ok(steps.getByText("Próbka Mi Fitness"));
  fireEvent.change(filter, { target: { value: "archive" } });
  assert.equal(steps.queryByText(total), null);
  assert.equal(steps.queryByText("Próbka Androida"), null);
});

test("prefers today's verified Mi Fitness report in the combined view", async (t) => {
  t.after(cleanup);
  mockWithoutWeather(t, async path => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    const period = new URL(path, "http://localhost").searchParams.get("period");
    const payload = await activityResponse(period, 547).json();
    if (period === "24h") {
      payload.today_totals = { steps: { value: 11975, unit: "steps", at: null } };
      payload.movement_today_totals = {
        steps: { value: 3748, unit: "steps", at: "2026-12-29T18:55:00Z", source: "archive" },
      };
    }
    return Response.json(payload);
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Aktywność użytkownika" }));
  fireEvent.change(await screen.findByRole("combobox", { name: "Zakres aktywności" }), { target: { value: "24h" } });
  const steps = within(await screen.findByRole("region", { name: "Kroki" }));
  assert.ok(await steps.findByText(new Intl.NumberFormat("pl").format(3748)));
  assert.ok(steps.getByText(/^Dzisiaj · raport Mi Fitness/));
  fireEvent.change(screen.getByRole("combobox", { name: "Źródło aktywności" }), { target: { value: "live" } });
  assert.ok(steps.getByText(/11\s975/));
});

test("refreshes visible activity when the browser returns to the panel", async (t) => {
  t.after(cleanup);
  const visibility = Object.getOwnPropertyDescriptor(document, "visibilityState");
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  t.after(() => {
    if (visibility) Object.defineProperty(document, "visibilityState", visibility);
    else Reflect.deleteProperty(document, "visibilityState");
  });
  let requests = 0;
  mockWithoutWeather(t, async (path, options) => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    requests += 1;
    if (requests > 1) assert.equal(options.headers["If-None-Match"], 'W/"first"');
    if (requests === 2) return new Response(null, { status: 304 });
    const response = activityResponse("7d", requests === 1 ? 301 : 302);
    response.headers.set("ETag", 'W/"first"');
    return response;
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Aktywność użytkownika" }));
  const steps = within(await screen.findByRole("region", { name: "Kroki" }));
  assert.ok(await steps.findByText("301 / 301"));
  fireEvent(document, new Event("visibilitychange"));
  await waitFor(() => assert.equal(requests, 2));
  assert.ok(steps.getByText("301 / 301"));
  fireEvent(document, new Event("visibilitychange"));
  assert.ok(await steps.findByText("302 / 302"));
});

test("applies the activity source to values, tables and workouts without another request", async (t) => {
  t.after(cleanup);
  let reads = 0;
  mockWithoutWeather(t, async path => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    reads += 1;
    const payload = await activityResponse("7d", 300).json();
    const [android, sample] = payload.series;
    sample.latest.at = "2026-12-03T09:30:00Z";
    for (const [source, value] of [["health_connect", 351], ["archive", 81]]) {
      payload.series.push({
        ...android, source, points: [{ ...android.points[0], value }],
        latest: { ...android.latest, value },
      });
    }
    const [walk] = payload.workouts;
    payload.workouts.push({ ...walk, source: "archive", title: "Spacer z archiwum" });
    payload.sleep_sessions = [["health_connect", 17], ["archive", 22]].map(([source, score]) => ({
      id: source + "-sleep", source, score, start: "2026-12-03T00:00:00Z", end: "2026-12-03T07:00:00Z", value: 420, stages: [],
    }));
    return Response.json(payload);
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Aktywność użytkownika" }));
  const steps = within(await screen.findByRole("region", { name: "Kroki" }));
  const filter = screen.getByRole("combobox", { name: "Źródło aktywności" });
  assert.equal(filter.value, "all");
  assert.ok(steps.getByText("351 / 351"));
  assert.ok(steps.getByText(/^Health Connect · Sumy dobowe · Suma okresu/));
  assert.ok(screen.getByText("Spacer z archiwum"));

  fireEvent.change(filter, { target: { value: "live" } });
  assert.ok(steps.getByText("351 / 351"));
  assert.equal(steps.queryByText("Próbka Androida"), null);
  fireEvent.click(steps.getByText("Pokaż dane"));
  const table = within(await steps.findByRole("table"));
  assert.ok(table.getByText("351"));
  assert.equal(table.queryByText("123"), null);
  const sleep = within(screen.getByRole("region", { name: "Sen" }));
  assert.ok(sleep.getByText(/^Health Connect ·/));
  assert.equal(sleep.queryByText(/^Archiwum Mi Fitness ·/), null);
  assert.equal(screen.queryByText("Spacer z archiwum"), null);

  fireEvent.change(filter, { target: { value: "archive" } });
  assert.ok(steps.getByRole("img", { name: "Kroki" }));
  assert.ok(await table.findByText("81"));
  assert.equal(table.queryByText("351"), null);
  assert.ok(sleep.getByText(/^Archiwum Mi Fitness ·/));
  assert.equal(sleep.queryByText(/^Health Connect ·/), null);
  assert.ok(screen.getByText("Spacer z archiwum"));
  assert.equal(reads, 1);
});

test("selects wake days and hides superseded sleep records", async (t) => {
  t.after(cleanup);
  mockWithoutWeather(t, async path => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    const data = await activityResponse("7d", 300).json();
    const session = { source: "health_connect", start: "2026-12-03T00:01:00Z", stages: [] };
    data.sleep_sessions = [
      { ...session, id: "shorter", counted: null, end: "2026-12-03T05:01:00Z", value: 300 },
      { ...session, id: "previous", start: "2026-12-02T00:01:00Z", end: "2026-12-02T05:01:00Z", value: 300 },
      { ...session, id: "longer", end: "2026-12-03T06:01:00Z", value: 360 },
    ];
    return Response.json(data);
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Aktywność użytkownika" }));
  const sleep = within(await screen.findByRole("region", { name: "Sen" }));
  const picker = await sleep.findByRole("combobox", { name: "Dzień snu" });
  assert.deepEqual(Array.from(picker.options, option => option.value), ["2026-12-03", "2026-12-02"]);
  assert.equal(picker.value, "2026-12-03");
  assert.ok(sleep.getByText("01:01 – 07:01"));

  fireEvent.change(picker, { target: { value: "2026-12-02" } });
  assert.equal(picker.value, "2026-12-02");
  assert.ok(sleep.getByText("01:01 – 06:01"));
});

test("keeps the chart on equal responses and transient errors and clears data after denied access", async (t) => {
  t.after(cleanup);
  let status = 200;
  let empty = false;
  let reads = 0;
  mockWithoutWeather(t, async path => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    reads += 1;
    if (status !== 200) return Response.json({}, { status });
    if (empty) return Response.json({
      period: "7d", timezone: "Europe/Warsaw", series: [], sleep_sessions: [], workouts: [],
    });
    return activityResponse("7d", 301);
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Aktywność użytkownika" }));
  const steps = within(await screen.findByRole("region", { name: "Kroki" }));
  assert.ok(steps.getByText("301 / 301"));
  assert.ok(screen.getByText("Ostatni pomiar w bazie"));
  assert.ok(screen.getByText("Ostatnia synchronizacja z telefonu"));
  assert.ok(screen.getByText("Ostatni odczyt panelu"));
  const canvas = steps.getByRole("img", { name: "Kroki" });
  await waitFor(() => assert.ok(Chart.getChart(canvas)));
  const chart = Chart.getChart(canvas);
  const refresh = screen.getByRole("button", { name: "Odśwież" });
  const readAt = () => screen.getByText("Ostatni odczyt panelu").parentElement.querySelector("time").dateTime;
  const firstRead = readAt();
  fireEvent.click(refresh);
  await waitFor(() => assert.notEqual(readAt(), firstRead));
  assert.equal(reads, 2);
  assert.equal(Chart.getChart(canvas), chart);

  const successfulRead = readAt();
  status = 503;
  fireEvent.click(refresh);
  await screen.findByText(/Wyświetlam dane z ostatniego udanego odczytu/);
  assert.equal(readAt(), successfulRead);
  assert.equal(Chart.getChart(canvas), chart);

  status = 403;
  fireEvent.click(screen.getByRole("button", { name: "Spróbuj ponownie" }));
  await screen.findByText(/nie ma dostępu do danych aktywności/);
  assert.equal(screen.queryByRole("region", { name: "Kroki" }), null);
  assert.equal(screen.queryByText("Ostatni odczyt panelu"), null);

  status = 200;
  empty = true;
  fireEvent.click(screen.getByRole("button", { name: "Spróbuj ponownie" }));
  await screen.findByText("Brak danych dla wybranego okresu i źródła.");
  assert.equal(screen.queryByRole("region", { name: "Kroki" }), null);
});

test("rechecks the activity capability after the first request fails", async (t) => {
  t.after(cleanup);
  let capabilityReads = 0;
  mockWithoutWeather(t, async path => {
    if (path.endsWith("/activity/capabilities")) {
      capabilityReads += 1;
      return capabilityReads === 1 ? Response.json({}, { status: 503 }) : Response.json({ enabled: true });
    }
    return Response.json([]);
  });

  render(createElement(SmartHomePage));
  await screen.findByText("Home Assistant · online");
  assert.equal(screen.queryByRole("tab", { name: "Aktywność użytkownika" }), null);
  fireEvent.click(screen.getByRole("button", { name: "Odśwież" }));
  assert.ok(await screen.findByRole("tab", { name: "Aktywność użytkownika" }));
  assert.equal(capabilityReads, 2);
});

test("pauses device reads and their stream while Activity is selected", async (t) => {
  t.after(cleanup);
  const visibility = Object.getOwnPropertyDescriptor(document, "visibilityState");
  const eventSource = Object.getOwnPropertyDescriptor(globalThis, "EventSource");
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  t.after(() => {
    if (visibility) Object.defineProperty(document, "visibilityState", visibility);
    else Reflect.deleteProperty(document, "visibilityState");
    if (eventSource) Object.defineProperty(globalThis, "EventSource", eventSource);
    else Reflect.deleteProperty(globalThis, "EventSource");
  });

  const streams = [];
  class DeviceStream {
    constructor(url) {
      assert.match(url, /\/events$/);
      this.listeners = new Map();
      this.closed = false;
      streams.push(this);
    }
    addEventListener(event, callback) {
      this.listeners.set(event, callback);
    }
    close() {
      this.closed = true;
    }
  }
  Object.defineProperty(globalThis, "EventSource", { configurable: true, value: DeviceStream });
  let deviceReads = 0;
  mockWithoutWeather(t, async path => {
    if (path.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    if (path.includes("/activity/series?")) return activityResponse("7d", 370);
    assert.ok(path.endsWith("/devices"));
    deviceReads += 1;
    return Response.json([]);
  });

  render(createElement(SmartHomePage));
  const activityTab = await screen.findByRole("tab", { name: "Aktywność użytkownika" });
  assert.equal(deviceReads, 1);
  assert.equal(streams.length, 1);
  fireEvent.click(activityTab);
  assert.equal(streams[0].closed, true);
  await act(async () => {
    streams[0].listeners.get("change")();
    fireEvent(document, new Event("visibilitychange"));
  });
  assert.equal(deviceReads, 1);
  assert.equal(streams.length, 1);

  fireEvent.click(screen.getByRole("tab", { name: "Smart Home" }));
  await waitFor(() => assert.equal(deviceReads, 2));
  assert.equal(streams.length, 2);
  assert.equal(streams[1].closed, false);
});

test("keeps activity hidden when the personal endpoint is disabled", async (t) => {
  t.after(cleanup);
  let checked = false;
  mockWithoutWeather(t, async path => {
    if (path.endsWith("/activity/capabilities")) {
      checked = true;
      return Response.json({ enabled: false });
    }
    if (path.endsWith("/automations/capabilities")) return Response.json({ devices: [], scenes: [] });
    assert.ok(path.endsWith("/devices") || path.endsWith("/automations"));
    return Response.json([]);
  });
  render(createElement(SmartHomePage));
  await screen.findByText("Home Assistant · online");
  assert.equal(checked, true);
  fireEvent.keyDown(screen.getByRole("tab", { name: "Urządzenia" }), { key: "End" });
  assert.equal(screen.queryByRole("tab", { name: "Aktywność użytkownika" }), null);
  assert.equal(document.activeElement.getAttribute("id"), "smart-home-tab-automations");
  await screen.findByText("Brak automatyzacji.");
});

function weatherFixture(day, period) {
  const temperature = {
    kind: "weather", source: "open_meteo", time: "2026-12-05T10:00:00Z",
    values: { temperature_2m: 4.5, precipitation: 0 },
    units: { temperature_2m: "°C", precipitation: "mm" },
  };
  const air = {
    kind: "air", source: "cams_europe", time: "2026-12-05T10:00:00Z",
    values: { pm2_5: 21, ozone: null },
    units: { pm2_5: "µg/m³", ozone: "µg/m³" },
  };
  const astronomy = {
    kind: "astronomy", source: "open_meteo", time: "2026-12-05",
    values: { sunrise: "2026-12-05T06:28:00Z", moon_phase: 0.5 },
    units: { sunrise: "iso8601", moon_phase: "fraction" },
  };
  const historic = {
    ...temperature, source: "open_meteo_ifs", time: day + "T10:00:00Z",
    values: { temperature_2m: -5 }, units: { temperature_2m: "°C" },
  };
  const daily = !day && period === "30d";
  return {
    location: { name: "Bemowo", latitude: 52.24, longitude: 20.91, timezone: "Europe/Warsaw" },
    updated_at: "2026-12-05T10:20:00Z", status: "ready", granularity: daily ? "day" : "hour",
    latest: [temperature, air, astronomy],
    samples: day ? [historic] : daily ? [{ ...temperature, time: "2026-12-05" }] :
      [temperature, air, astronomy],
  };
}

test("opens Weather as a third tab, keeps current data and switches the historical resolution", async (t) => {
  t.after(cleanup);
  const queries = [];
  let refreshes = 0;
  let homeReads = 0;
  t.mock.method(globalThis, "fetch", async (path, options) => {
    const url = new URL(path, "http://localhost");
    if (path === "/api/vision/v1/usb-rgb-ir/devices" || path === "/api/vision/v1/quest/status" || path === "/api/loona/v1/camera/control" || path === "/api/v1/rider/camera/power?refresh=true") return new Response(null, { status: 404 });
    if (path.endsWith("/devices")) {
      homeReads += 1;
      return Response.json({ detail: "home_assistant_unreachable" }, { status: 502 });
    }
    if (path.endsWith("/capabilities")) return Response.json({ enabled: !path.endsWith("/smart-tv/capabilities") });
    if (path.endsWith("/weather/refresh")) {
      assert.equal(options.method, "POST");
      refreshes += 1;
      return Response.json({ status: "ready" });
    }
    if (url.pathname.endsWith("/weather/astronomy")) return Response.json({}, { status: 503 });
    assert.ok(url.pathname.endsWith("/weather/series"));
    const day = url.searchParams.get("day");
    const period = url.searchParams.get("period");
    queries.push({ period, day });
    return Response.json(weatherFixture(day, period));
  });

  render(createElement(SmartHomePage));
  const weatherTab = await screen.findByRole("tab", { name: "Warunki zewnętrzne" });
  await screen.findByRole("tab", { name: "Aktywność użytkownika" });
  assert.equal(queries.length, 0);
  assert.equal(refreshes, 0);
  fireEvent.keyDown(screen.getByRole("tab", { name: "Smart Home" }), { key: "ArrowLeft" });
  assert.equal(document.activeElement, weatherTab);
  assert.equal(weatherTab.getAttribute("aria-selected"), "true");
  assert.ok(await screen.findByText("Bieżące warunki · Bemowo"));
  const meteo = within(await screen.findByRole("region", { name: "Pogoda" }));
  assert.ok(meteo.getByText("4,5 °C"));
  assert.ok(meteo.getByText("0 mm"));
  const air = within(screen.getByRole("region", { name: "Jakość powietrza" }));
  assert.ok(air.getByText("21 µg/m³"));
  assert.ok(air.getByText("Brak danych"));
  const astronomy = within(screen.getByRole("region", { name: "Słońce i Księżyc" }));
  assert.ok(astronomy.getByText("Pełnia"));
  assert.ok(astronomy.getByText("07:28"));

  const history = within(screen.getByRole("region", { name: "Historia" }));
  assert.ok(history.getByRole("img", { name: "Temperatura" }));
  const metric = history.getByRole("combobox", { name: "Parametr" });
  fireEvent.change(metric, { target: { value: "pm2_5" } });
  assert.ok(history.getByRole("img", { name: "PM2.5" }));
  fireEvent.change(history.getByRole("combobox", { name: "Okres" }), { target: { value: "30d" } });
  assert.ok(await history.findByText(/Podsumowanie dobowe/));
  fireEvent.input(history.getByLabelText("Wybrany dzień"), { target: { value: "2024-10-14" } });
  await waitFor(() => assert.deepEqual(queries.at(-1), { period: "30d", day: "2024-10-14" }));
  assert.ok(await history.findByText(/Dane godzinowe/));
  fireEvent.click(history.getByText("Tabela danych"));
  assert.ok(await history.findByText("-5 °C"));
  assert.ok(history.getByText("Open-Meteo · ECMWF IFS"));
  assert.ok(meteo.getByText("4,5 °C"));
  assert.equal(refreshes, 1);
  assert.equal(homeReads, 1);
});

test("keeps the saved weather on a transient error and clears it after denied access", async (t) => {
  t.after(cleanup);
  let status = 200;
  t.mock.method(globalThis, "fetch", async path => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities") || path.endsWith("/smart-tv/capabilities")) return Response.json({ enabled: false });
    if (path.endsWith("/weather/capabilities")) return Response.json({ enabled: true });
    if (path.endsWith("/weather/refresh")) return Response.json({ status: "ready" });
    if (path.includes("/weather/astronomy?")) return Response.json({}, { status: 503 });
    return status === 200 ? Response.json(weatherFixture(null, "7d")) : Response.json({}, { status });
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Warunki zewnętrzne" }));
  assert.ok(await screen.findByText("4,5 °C"));
  status = 503;
  const refresh = screen.getByRole("button", { name: "Odśwież" });
  fireEvent.click(refresh);
  assert.ok(await screen.findByText(/Pokazujemy ostatni zapis/));
  assert.ok(screen.getByText("4,5 °C"));

  status = 403;
  fireEvent.click(refresh);
  assert.ok(await screen.findByText(/wymaga dostępu operatora Smart Life/));
  assert.equal(screen.queryByText("4,5 °C"), null);
  assert.equal(screen.queryByRole("region", { name: "Historia" }), null);
});


function astronomyFixture(day, { start = Date.parse(day + "T00:00:00Z"), count = 2, phases = [] } = {}) {
  const end = start + 86_400_000;
  const pair = { rise: start + 6 * 3_600_000, set: start + 15 * 3_600_000 };
  const bands = [{ kind: "day", start, end }];
  return {
    day, start, end, timezone: "Europe/Warsaw", step_minutes: 5, daylight_minutes: 540,
    night_minutes: 900, bands: { twilight: bands, magic: bands },
    crossings: { horizon: pair, astronomical: pair, nautical: pair, civil: pair, blue: pair, golden: pair },
    positions: {
      sun: Array.from({ length: count }, () => [-25, 16, 0.99]),
      moon: Array.from({ length: count }, () => [-10, 123, 397000, 12, 26, 320]),
    },
    moon: pair, transit: { time: start + 43_200_000, altitude: 20 }, phases, seasons: [],
  };
}

test("browses the astronomical day locally and reloads only when the date changes", async (t) => {
  t.after(cleanup);
  const requested = [];
  t.mock.method(globalThis, "fetch", async path => {
    const url = new URL(path, "http://localhost");
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities") || path.endsWith("/smart-tv/capabilities")) return Response.json({ enabled: false });
    if (path.endsWith("/weather/capabilities")) return Response.json({ enabled: true });
    if (path.endsWith("/weather/refresh")) return Response.json({ status: "ready" });
    if (url.pathname.endsWith("/weather/series")) return Response.json(weatherFixture(null, "7d"));
    assert.ok(url.pathname.endsWith("/weather/astronomy"));
    const day = url.searchParams.get("day");
    requested.push(day);
    return Response.json(astronomyFixture(day));
  });
  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Warunki zewnętrzne" }));
  const slider = await screen.findByRole("slider", { name: "Godzina na osi doby" });
  const board = within(screen.getByRole("region", { name: "Słońce i Księżyc" }));
  fireEvent.change(slider, { target: { value: "0" } });
  const localClock = new Intl.DateTimeFormat("pl", { timeZone: "Europe/Warsaw", hour: "2-digit", minute: "2-digit" });
  assert.equal(slider.getAttribute("aria-valuetext"), localClock.format(Date.parse(requested[0] + "T00:00:00Z")));
  assert.ok(board.getByText("12%"));
  assert.ok(board.getByText("Oświetlenie wyliczane dla Bemowa"));
  assert.equal(board.getByRole("link", { name: "Mapa powierzchni z NASA" }).getAttribute("href"),
    "https://svs.gsfc.nasa.gov/4720/");
  fireEvent.click(board.getByRole("button", { name: "Słońce", exact: true }));
  assert.ok(board.getByText("Kulminacja"));
  assert.ok(board.getByText("Ujęcie archiwalne"));
  assert.equal(board.getByRole("link", { name: "NASA SDO · AIA 170 nm" }).getAttribute("href"),
    "https://svs.gsfc.nasa.gov/3986/");
  fireEvent.click(board.getByRole("button", { name: "Złota i niebieska godzina" }));
  assert.ok(board.getByText("Niebieska godzina"));
  assert.equal(requested.length, 1);
  fireEvent.input(board.getByLabelText("Data astronomiczna"), { target: { value: "2024-10-14" } });
  await waitFor(() => assert.equal(requested.at(-1), "2024-10-14"));
});

test("retries astronomy, follows Warsaw midnight and hides passed events", async (t) => {
  t.after(cleanup);
  let now = Date.parse("2026-12-06T22:58:00Z");
  t.mock.method(Date, "now", () => now);
  const requested = [];
  let failRefresh = false;
  t.mock.method(globalThis, "fetch", async path => {
    const url = new URL(path, "http://localhost");
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities") || path.endsWith("/smart-tv/capabilities")) return Response.json({ enabled: false });
    if (path.endsWith("/weather/capabilities")) return Response.json({ enabled: true });
    if (path.endsWith("/weather/refresh")) return Response.json({ status: "ready" });
    if (url.pathname.endsWith("/weather/series")) return Response.json(weatherFixture(null, "7d"));
    assert.ok(url.pathname.endsWith("/weather/astronomy"));
    const day = url.searchParams.get("day");
    requested.push(day);
    if (requested.length === 1 || failRefresh) return Response.json({}, { status: 503 });
    const start = Date.parse(day + "T00:00:00+01:00");
    return Response.json(astronomyFixture(day, {
      start, count: 288, phases: [{ code: 0, time: start + 420_000 }, { code: 1, time: start + 3_600_000 }],
    }));
  });

  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Warunki zewnętrzne" }));
  await screen.findByText("Szczegóły astronomiczne są chwilowo niedostępne.");
  const refresh = screen.getByRole("button", { name: "Odśwież" });
  fireEvent.click(refresh);
  const slider = await screen.findByRole("slider", { name: "Godzina na osi doby" });
  assert.deepEqual(requested, ["2026-12-06", "2026-12-06"]);
  assert.equal(slider.getAttribute("aria-valuetext"), "23:55");

  now = Date.parse("2026-12-06T23:07:00Z");
  fireEvent.click(screen.getByRole("button", { name: "Teraz" }));
  const next = await screen.findByRole("slider", { name: "Godzina na osi doby" });
  const board = within(screen.getByRole("region", { name: "Słońce i Księżyc" }));
  assert.equal(board.getByLabelText("Data astronomiczna").value, "2026-12-07");
  assert.equal(next.getAttribute("aria-valuetext"), "00:05");
  assert.ok(board.getByText("Nów", { exact: true }));

  fireEvent.change(next, { target: { value: "2" } });
  assert.equal(board.queryByText("Nów", { exact: true }), null);
  assert.ok(board.getByText("Pierwsza kwadra", { exact: true }));
  fireEvent.click(refresh);
  await waitFor(() => assert.deepEqual(requested, ["2026-12-06", "2026-12-06", "2026-12-07", "2026-12-07"]));
  assert.equal(next.getAttribute("aria-valuetext"), "00:10");
  failRefresh = true;
  fireEvent.click(refresh);
  await board.findByText(/Pokazujemy ostatni zapis/);
  assert.equal(next.getAttribute("aria-valuetext"), "00:10");

  failRefresh = false;
  now = Date.parse("2026-12-07T23:07:00Z");
  fireEvent(document, new Event("visibilitychange"));
  await waitFor(() => assert.equal(requested.at(-1), "2026-12-08"));
  const nextDaySlider = await screen.findByRole("slider", { name: "Godzina na osi doby" });
  assert.equal(nextDaySlider.getAttribute("aria-valuetext"), "00:05");
});


test("keeps the Monitoring tile compact and preserves mobile camera details", async (t) => {
  const descriptor = Object.getOwnPropertyDescriptor(window, "matchMedia");
  t.after(() => {
    cleanup();
    if (descriptor) Object.defineProperty(window, "matchMedia", descriptor);
    else Reflect.deleteProperty(window, "matchMedia");
  });
  const viewport = new window.EventTarget();
  viewport.matches = true;
  Object.defineProperty(window, "matchMedia", { configurable: true, value: () => viewport });
  mockFetch(t, async path => {
    if (path.endsWith("/devices")) return Response.json([
      { entity_id: "switch.camera", name: "Monitoring", state: "on", power_control: true,
        device_type: "camera", camera_live: true },
    ]);
    if (path.endsWith("/camera-analysis")) return Response.json({
      status: "ready", captured_at: "2026-12-06T20:00:00Z", model: "gemma4:e4b", readability: "readable",
    });
    if (path.endsWith("/details")) return Response.json({ state: "on", readings: [] });
    return Response.json([]);
  });
  render(createElement("div", { "data-module-presentation": "embedded" }, createElement(SmartHomePage)));

  const tile = within(await screen.findByRole("article", { name: "Monitoring" }));
  assert.equal(tile.getAllByRole("switch").length, 1);
  assert.equal(tile.getByRole("switch", { name: "Monitoring · Praca kamery" }).getAttribute("aria-checked"), "true");
  assert.ok(tile.getByRole("button", { name: "Zatrzymaj podgląd" }));
  assert.equal(tile.queryByRole("img"), null);
  fireEvent.click(tile.getByRole("button", { name: "Monitoring · Szczegóły urządzenia" }));
  const dialog = within(await screen.findByRole("dialog"));
  assert.equal(dialog.queryByRole("switch", { name: "Monitoring · Praca kamery" }), null);
  assert.ok(await dialog.findByRole("img", { name: "Podgląd na żywo" }));
});

test("shows live preview and arrows in the Monitoring tile and in enlarged details", async (t) => {
  t.after(cleanup);
  const camera = {
    entity_id: "switch.camera", name: "Monitoring", state: "on", power_control: true,
    device_type: "camera", camera_controls: true, camera_live: true,
  };
  const state = {
    camera_on: true, presets: [{ id: 1, name: "Biurko" }, { id: 2, name: "Drzwi" }],
    active_preset: 1, preset_available: true, patrol: false, patrol_mode: "Panoramic Cruise",
    patrol_modes: ["Panoramic Cruise", "Fixed Point Cruise"], human_tracking: false,
    recording_mode: "Motion Record", recording_modes: ["No Record", "Motion Record", "All Record"],
  };
  const commands = [];
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) return Response.json([camera]);
    if (path.endsWith("/details")) return Response.json({ state: "on", readings: [] });
    if (path.endsWith("/camera-analysis")) return Response.json({
      status: "ready", captured_at: "2026-12-06T20:00:00Z", model: "gemma4:e4b", readability: "readable",
    });
    if (path.endsWith("/camera-analysis/move")) {
      assert.equal(request.method, "POST");
      commands.push(JSON.parse(request.body));
      return Response.json({ accepted: true });
    }
    if (path.endsWith("/camera-control")) {
      if (request?.method !== "POST") return Response.json(state);
      const command = JSON.parse(request.body);
      commands.push(command);
      if (command.action === "preset") state.active_preset = command.position;
      if (command.action === "patrol") state.patrol = command.enabled;
      if (command.action === "patrol_mode") state.patrol_mode = command.mode;
      if (command.action === "human_tracking") state.human_tracking = command.enabled;
      if (command.action === "recording_mode") state.recording_mode = command.mode;
      return Response.json({ state, confirmed: true });
    }
    return Response.json([]);
  });
  render(createElement(SmartHomePage));
  const panel = await screen.findByRole("article", { name: "Monitoring" });
  const preview = within(panel);
  const power = preview.getByRole("switch", { name: "Monitoring · Praca kamery" });
  const liveImage = { name: "Podgląd na żywo" };
  const toggle = preview.getByRole("button", { name: "Zatrzymaj podgląd" });
  assert.equal(power.getAttribute("aria-checked"), "true");
  assert.equal(preview.queryByRole("img", liveImage), null);

  async function showFrame() {
    await waitFor(() => {
      const image = panel.querySelector('img[src$="/live"]');
      assert.ok(image);
      Object.defineProperties(image, {
        naturalWidth: { configurable: true, value: 960 },
        naturalHeight: { configurable: true, value: 540 },
      });
    });
    return preview.findByRole("img", liveImage);
  }

  await waitFor(() => assert.ok(panel.querySelector('img[src$="/live"]')));
  fireEvent.error(panel.querySelector('img[src$="/live"]'));
  assert.ok(preview.getByText(/Brak obrazu z kamery/));
  assert.equal(power.getAttribute("aria-checked"), "true");
  fireEvent.click(preview.getByRole("button", { name: "Sprawdź ponownie" }));
  assert.ok(preview.getByRole("button", { name: "Zatrzymaj podgląd" }));
  assert.equal(preview.queryByRole("img", liveImage), null);
  assert.match((await showFrame()).getAttribute("src"), /camera-analysis\/live$/);
  const pad = within(preview.getByRole("group", { name: "Obrót kamery" }));
  assert.equal(pad.getAllByRole("button").length, 4);
  const lens = within(preview.getByRole("group", { name: "Zoom cyfrowy" }));
  const minus = lens.getByRole("button", { name: "Pomniejsz" });
  const plus = lens.getByRole("button", { name: "Powiększ" });
  const slider = lens.getByRole("slider");
  assert.equal(minus.disabled, true);
  fireEvent.click(plus);
  assert.equal(slider.getAttribute("aria-valuetext"), "1,5×");
  assert.equal(preview.getByRole("img", liveImage).style.transform, "scale(1.5)");
  fireEvent.change(slider, { target: { value: "6" } });
  assert.equal(plus.disabled, true);
  fireEvent.click(minus);
  assert.equal(slider.value, "5.5");
  fireEvent.click(lens.getByRole("button", { name: "Resetuj zoom" }));
  assert.equal(slider.value, "1");
  assert.deepEqual(commands, []);
  for (const name of ["W lewo", "W górę", "W dół", "W prawo"]) {
    assert.ok(preview.getByRole("button", { name }));
  }
  fireEvent.click(preview.getByRole("button", { name: "W prawo" }));
  await waitFor(() => assert.deepEqual(commands.at(-1), { direction: "right" }));
  fireEvent.click(toggle);
  assert.equal(panel.querySelector('img[src$="/live"]'), null);

  fireEvent.click(toggle);
  await showFrame();
  fireEvent.click(preview.getByRole("button", { name: "Powiększ obraz" }));
  const dialog = await screen.findByRole("dialog");
  const controls = within(dialog);
  assert.equal(dialog.style.maxWidth, "58rem");
  assert.equal(panel.querySelector('img[src$="/live"]'), null);
  const presets = await controls.findByRole("combobox", { name: "Zapisana pozycja" });
  fireEvent.change(presets, { target: { value: "2" } });
  fireEvent.click(controls.getByRole("button", { name: "Ustaw" }));
  await waitFor(() => assert.equal(presets.disabled, false));
  assert.equal(controls.queryByText("Home Assistant przyjął polecenie."), null);
  fireEvent.change(controls.getByRole("combobox", { name: "Tryb patrolu" }), {
    target: { value: "Fixed Point Cruise" },
  });
  await waitFor(() => assert.equal(controls.getByRole("combobox", { name: "Tryb patrolu" }).value, "Fixed Point Cruise"));
  assert.equal(controls.queryByText("Home Assistant potwierdził ustawienie."), null);
  const patrol = controls.getByRole("switch", { name: "Patrol" });
  fireEvent.click(patrol);
  await waitFor(() => assert.equal(patrol.checked, true));
  const tracking = controls.getByRole("switch", { name: "Śledzenie człowieka" });
  fireEvent.click(tracking);
  await waitFor(() => assert.equal(tracking.checked, true));
  const recording = controls.getByRole("combobox", { name: "Nagrywanie w kamerze" });
  fireEvent.change(recording, { target: { value: "All Record" } });
  await waitFor(() => assert.equal(recording.value, "All Record"));
  assert.match(controls.getByRole("img", { name: "Podgląd na żywo" }).getAttribute("src"), /camera-analysis\/live$/);
  fireEvent.click(controls.getByRole("button", { name: "W lewo" }));
  await waitFor(() => assert.deepEqual(commands.at(-1), { direction: "left" }));
  fireEvent.click(controls.getByRole("button", { name: "Zatrzymaj podgląd" }));
  const zoom = await controls.findByRole("slider", { name: /Zoom cyfrowy/ });
  fireEvent.change(zoom, { target: { value: "3" } });
  assert.equal(controls.getByRole("img", { name: "Klatka przekazana do analizy" }).style.transform, "scale(3)");
  fireEvent.click(controls.getByRole("button", { name: "Resetuj zoom" }));
  assert.equal(controls.getByRole("img", { name: "Klatka przekazana do analizy" }).style.transform, "scale(1)");
  assert.deepEqual(commands, [
    { direction: "right" },
    { action: "preset", position: 2 },
    { action: "patrol_mode", mode: "Fixed Point Cruise" },
    { action: "patrol", enabled: true },
    { action: "human_tracking", enabled: true },
    { action: "recording_mode", mode: "All Record" },
    { direction: "left" },
  ]);
  fireEvent.click(controls.getByRole("button", { name: "Zamknij" }));
  await waitFor(() => assert.equal(screen.queryByRole("dialog"), null));
  assert.equal(panel.querySelector('img[src$="/live"]'), null);
  assert.ok(preview.getByRole("button", liveImage));
  fireEvent.click(screen.getByRole("button", { name: "Monitoring · Szczegóły urządzenia" }));
  const details = within(await screen.findByRole("dialog"));
  fireEvent.click(details.getByRole("button", liveImage));
  assert.ok(details.getByRole("img", liveImage));
  assert.ok(details.getByRole("button", { name: "W lewo" }));
  const imageButton = details.getByRole("button", { name: "Powiększ obraz" });
  fireEvent.click(imageButton);
  assert.equal(imageButton.getAttribute("aria-expanded"), "true");
  assert.equal(document.activeElement, imageButton);
});


for (const archive of [false, true]) {
test("opens the last available heart rate range without mixing old points into the current chart, archive=" + archive, async (t) => {
  t.after(cleanup);
  mockWithoutWeather(t, async path => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    const period = new URL(path, "http://localhost").searchParams.get("period");
    const payload = await activityResponse(period, 72).json();
    if (period !== "30d") {
      if (archive) payload.series = payload.series.map(item => item.metric === "heart_rate" ? { ...item, source: "archive" } : item);
      else payload.series = payload.series.filter(item => item.metric !== "heart_rate");
      payload.previous_heart_rate = { at: "2026-12-03T08:30:00Z", period: "30d" };
    }
    return Response.json(payload);
  });
  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Aktywność użytkownika" }));
  const button = await screen.findByRole("button", { name: "Zmień zakres na 30 dni" });
  assert.equal(Boolean(screen.queryByRole("img", { name: "Tętno" })), archive);
  assert.ok(screen.getByText(/^Ostatni pomiar tętna z Health Connect/));
  fireEvent.click(button);
  assert.ok(await screen.findByRole("img", { name: "Tętno" }));
  assert.equal(screen.getByRole("combobox", { name: "Zakres aktywności" }).value, "30d");
});

}

test("shows sender filtering and unknown fields for separate sync deliveries", async t => {
  t.after(cleanup);
  mockWithoutWeather(t, async path => {
    if (path.endsWith("/devices")) return Response.json([]);
    if (path.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    const period = new URL(path, "http://localhost").searchParams.get("period");
    const payload = await activityResponse(period, 72).json();
    const row = { received: 0, recognized: 0, saved: 0, deleted: 0, fields: [], origins: {} };
    payload.sync_reports = [
      { sequence: 10, at: "2026-12-03T09:00:00Z", rows: [
        { ...row, key: "heart_rate", metric: "heart_rate", raw: 20, filtered: 0 },
      ] },
      { sequence: 9, at: "2026-12-03T08:00:00Z", rows: [
        { ...row, key: "pulse_v2", metric: null, received: 2, fields: ["?beats"], origins: { android: 2 } },
      ] },
    ];
    return Response.json(payload);
  });
  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Aktywność użytkownika" }));
  fireEvent.click(await screen.findByText("Diagnostyka synchronizacji"));
  const table = within(screen.getByRole("table", { name: "Diagnostyka synchronizacji" }));
  assert.ok(table.getByText(/Odfiltrowano na telefonie · 20/));
  fireEvent.change(screen.getByRole("combobox", { name: "Paczka" }), { target: { value: "2026-12-03T08:00:00Z" } });
  assert.ok(table.getByText("pulse_v2"));
  assert.ok(table.getByText("?beats"));
  assert.ok(table.getByText("Android · 2"));
});

test("shows Wi-Fi heart-rate results, failure and stale reports separately", async (t) => {
  t.after(cleanup);
  mockWithoutWeather(t, async (path) => {
    const url = new URL(path, "http://localhost");
    if (url.pathname.endsWith("/devices")) return Response.json([]);
    if (url.pathname.endsWith("/activity/capabilities")) return Response.json({ enabled: true });
    const period = url.searchParams.get("period");
    const result = await activityResponse(period, 271).json();
    result.readers = { pilot: { at: new Date().toISOString(), samples: 150, added: 7 } };
    result.phone_sync = {
      transport: "wifi", state: period === "30d" ? "error" : period === "90d" ? "offline" : "ok",
      time: new Date(period === "24h" ? 0 : Date.now()).toISOString(), samples: 267, added: 0,
      metrics: { heart_rate: { samples: 267, added: 0, invalid: 0, conflicts: 0, reference: 143, overlap: 127, latest: null } },
    };
    return Response.json(result);
  });
  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("tab", { name: "Aktywność użytkownika" }));
  assert.ok(await screen.findByText("Pobrano 267 · Nowe 0"));
  assert.ok(screen.getByText("Mi Fitness · Wi-Fi"));
  fireEvent.click(screen.getByText("Źródła i synchronizacja"));
  assert.ok(screen.getByText("Venom Health Pilot"));
  assert.ok(screen.getByText("Nowe 7"));
  fireEvent.click(screen.getByText("Szczegóły importu"));
  assert.ok(screen.getByText("127/143"));
  for (const [value, label] of [["30d", "Błąd pobierania"], ["90d", "Telefon niedostępny"], ["24h", "Brak aktualnego raportu"]]) {
    fireEvent.change(await screen.findByRole("combobox", { name: "Zakres aktywności" }), { target: { value } });
    assert.ok(await screen.findByText(label));
  }
});

test("H40 downloads on demand and zooms and toggles the route locally", async t => {
  t.after(cleanup);
  const entity = "vacuum.xiaomi_de_123_ov51gl";
  let reads = 0;
  mockFetch(t, async path => {
    if (path.endsWith("/devices")) return Response.json([
      {entity_id:entity, name:"Robot H40", state:"docked", power_control:false},
    ]);
    if (path.endsWith("/details")) return Response.json({state:"docked", readings:[]});
    if (path.endsWith("/map")) {
      reads++;
      if (reads > 2) return new Response(null, {status:409});
      if (reads === 2) return Response.json({width:1,height:1,grid:"BA==", step:50, robot:null,dock:null,
        rooms:[{id:4,name:"Kitchen",center:[0,0]}],route:[]});
      return Response.json({width:2,height:2,grid:"BAQEBA==", step:50, robot:[0,0],dock:[1,1],
        rooms:[{id:4,name:"Kitchen",center:[0.5,0.25]}],route:[[[0,0],[1,1]]]});
    }
    return Response.json([]);
  });
  render(createElement(SmartHomePage));
  fireEvent.click(await screen.findByRole("button", {name:"Robot H40"}));
  const dialog = within(await screen.findByRole("dialog"));
  const load = await dialog.findByText("Pobierz mapę");
  assert.equal(reads,0);
  fireEvent.click(load);
  const svg = await dialog.findByRole("img", {name:"Mapa sprzątania"});
  assert.ok(svg.querySelector("polyline"));
  assert.equal(svg.querySelector("polyline").parentElement.parentElement.getAttribute("transform"),
    "matrix(-1 0 0 1 2 0)");
  assert.match(svg.querySelector("text").parentElement.getAttribute("transform"),
    /^translate\(1.5 0.25\)/);
  const initial = svg.getAttribute("viewBox");
  fireEvent.click(dialog.getByText("Trasa"));
  assert.equal(svg.querySelector("polyline"),null);
  fireEvent.click(dialog.getByText("Kitchen"));
  assert.notEqual(svg.getAttribute("viewBox"),initial);
  fireEvent.click(dialog.getByLabelText("Cały plan"));
  assert.equal(svg.getAttribute("viewBox"),initial);
  assert.equal(reads,1);
  fireEvent.click(dialog.getByText("Kitchen"));
  fireEvent.click(dialog.getByText("Odśwież mapę"));
  await waitFor(() => assert.equal(svg.isConnected, false));
  assert.equal(dialog.getByLabelText("Pomniejsz").disabled, true);
  assert.equal(dialog.getByText("Kitchen").closest("button").getAttribute("aria-pressed"), "false");
  fireEvent.click(dialog.getByText("Odśwież mapę"));
  await dialog.findByText(/Zaloguj ponownie/);
  assert.equal(reads,3);
});

test("H40 home map opens directly from the card with a single read", async t => {
  t.after(cleanup);
  const entity = "vacuum.xiaomi_de_123_ov51gl";
  const calls = [];
  mockFetch(t, async path => {
    if (path.endsWith("/devices")) return Response.json([
      {entity_id:entity, name:"Robot H40", state:"docked", power_control:false},
      {entity_id:"vacuum.xiaomi_zz_123_ov51gl", name:"Other", state:"docked", power_control:false},
    ]);
    if (path.includes("/devices/")) calls.push(path);
    if (path.endsWith("/map")) return Response.json({width:2,height:2,grid:"BAQEBA==",step:50,
      robot:null,dock:null,rooms:[],route:[]});
    return Response.json([]);
  });
  render(createElement(SmartHomePage));
  const shortcut = await screen.findByRole("button", {name:"Mapa domu"});
  assert.deepEqual(calls, []);
  fireEvent.click(shortcut);
  const dialog = await screen.findByRole("dialog", {name:"Mapa domu"});
  await within(dialog).findByRole("img", {name:"Mapa sprzątania"});
  assert.equal(calls.length, 1);
  assert.ok(calls[0].endsWith("/devices/" + entity + "/map"));
});

test("sleep bars show the wake-day total and only distinct contributions on multi-session days", () => {
  const point = (day, value, sleep_minutes) => ({ day, at: day + "T00:00:00Z", value, sleep_minutes });
  const result = dailySleepBars([
    { source: "archive", points: [point("2026-12-20", 200)] },
    { source: "health_connect", points: [
      point("2026-12-19", 524, [524]), point("2026-12-20", 401, [25, 376]),
    ] },
  ]);
  assert.deepEqual(result.points.map(p => p.value), [524, 401]);
  assert.deepEqual(result.sessions, [[null, 376], [null, 25]]);
});

test("splits a completed sleep at a one-minute awakening without adding the partial record", () => {
  const day = "2026-12-20";
  const at = time => day + "T" + time + ":00Z";
  const start = at("01:12"), end = at("07:29");
  const series = [{ source: "health_connect", points: [{ day, at: start, value: 376, sleep_minutes: [376] }] }];
  const complete = { start, end, counted: { end, minutes: 376 }, stages: [
    { start, end: at("03:00"), stage: "deep" },
    { start: at("03:00"), end: at("04:32"), stage: "light" },
    { start: at("04:32"), end: at("04:33"), stage: "awake" },
    { start: at("04:33"), end, stage: "rem" },
  ] };
  const partial = { start, end: at("04:32"), counted: null };
  const bars = dailySleepBars(series, [partial, complete], "Europe/Warsaw");
  assert.deepEqual(bars.sessions, [[200], [176]]);
  assert.equal(bars.points[0].value, 376);
  assert.deepEqual(dailySleepBars(series, [{ ...complete, stages: [] }]).sessions, []);
});

test("TV power reconciles delayed standby and disables the pad when unreachable", async t => {
  t.after(cleanup);
  let state = "on";
  const tv = () => ({
    entity_id: "media_player.tv", name: "Philips", state, power_control: true,
    television: {
      power: { state: state === "unavailable" ? null : state, can_turn_on: true, can_turn_off: true },
      remote: true, apps: [], music: false, muted: null, volume_step: false,
    },
  });
  mockFetch(t, async path => path.endsWith("/devices")
    ? Response.json([tv()]) : Response.json({ device: tv(), confirmed: false }));
  render(createElement(SmartHomePage));
  const toggle = await screen.findByRole("switch", { name: "Philips · Zasilanie" });
  fireEvent.click(toggle);
  const pending = await screen.findByText("Oczekiwanie na potwierdzenie zmiany stanu.");
  assert.equal(toggle.disabled, true);
  state = "off";
  fireEvent.click(screen.getByRole("button", { name: "Odśwież" }));
  await waitFor(() => assert.equal(pending.isConnected, false));
  assert.equal(toggle.getAttribute("aria-checked"), "false");
  assert.equal(toggle.disabled, false);
  assert.equal(screen.getByRole("button", { name: "OK" }).disabled, true);
  state = "unavailable";
  fireEvent.click(screen.getByRole("button", { name: "Odśwież" }));
  await screen.findByText("Niedostępne");
  assert.equal(toggle.disabled, true);
});

test("confirming a second TV does not release the first TV power switch", async t => {
  t.after(cleanup);
  const tv = (name, state = "on") => ({
    entity_id: "media_player." + name, name, state, power_control: true,
    television: {
      power: { state, can_turn_on: true, can_turn_off: true },
      remote: true, apps: [], music: false, muted: null, volume_step: false,
    },
  });
  mockFetch(t, async path => {
    if (path.endsWith("/devices")) return Response.json([tv("A"), tv("B")]);
    if (path.endsWith("/media_player.B/power")) return Response.json({ device: tv("B", "off"), confirmed: true });
    return Response.json({ device: tv("A"), confirmed: false });
  });
  render(createElement(SmartHomePage));
  const first = await screen.findByRole("switch", { name: "A · Zasilanie" });
  const second = screen.getByRole("switch", { name: "B · Zasilanie" });
  fireEvent.click(first);
  await screen.findByText("Oczekiwanie na potwierdzenie zmiany stanu.");
  fireEvent.click(second);
  await waitFor(() => assert.equal(second.getAttribute("aria-checked"), "false"));
  assert.equal(first.disabled, true);
  assert.equal(second.disabled, false);
  assert.ok(screen.getByText("Oczekiwanie na potwierdzenie zmiany stanu."));
});


test("managed Xiaomi retains confirmed state after an unconfirmed or refused power command", async t => {
  const originalSocket = Object.getOwnPropertyDescriptor(globalThis, "WebSocket");
  Object.defineProperty(globalThis, "WebSocket", {
    configurable: true,
    value: class { close() {} },
  });
  t.after(() => {
    cleanup();
    if (originalSocket) Object.defineProperty(globalThis, "WebSocket", originalSocket);
    else Reflect.deleteProperty(globalThis, "WebSocket");
  });
  const camera = { entity_id: "switch.camera", name: "Monitoring", state: "on", power_control: true,
    device_type: "camera", camera_live: true };
  const status = { entity_id: camera.entity_id, available: true, enabled: true, streaming: true,
    active: true, managed: true, frame_age_seconds: 0.1 };
  let response = "unconfirmed";
  mockFetch(t, async (path, request) => {
    if (path.endsWith("/devices")) return Response.json([camera]);
    if (path.endsWith("/camera-previews")) return Response.json([status]);
    if (path.endsWith("/power")) {
      assert.deepEqual(JSON.parse(request.body), { state: "off" });
      if (response === "refused") return new Response(null, { status: 403 });
      if (response === "timeout") throw new Error("timeout");
      if (response === "confirmed") { status.enabled = false; status.streaming = false; }
      return Response.json({ device: { ...camera, state: "off" }, confirmed: response === "confirmed" });
    }
    return Response.json([]);
  });
  render(createElement(SmartHomePage));
  const tile = within(await screen.findByRole("article", { name: "Monitoring" }));
  const toggle = tile.getByRole("switch", { name: "Monitoring · Praca kamery" });
  await waitFor(() => assert.match(toggle.getAttribute("aria-checked"), /true/));
  await waitFor(() => assert.match(document.querySelector('article[aria-label="Monitoring"] img')?.src ?? "", /existing_only=true/));
  for (const outcome of ["unconfirmed", "refused", "timeout"]) {
    response = outcome;
    await act(async () => fireEvent.click(toggle));
    await screen.findByText(/Nie udało się potwierdzić polecenia/);
    assert.equal(toggle.getAttribute("aria-checked"), "true");
    assert.equal(toggle.disabled, false);
  }
  response = "confirmed";
  await act(async () => fireEvent.click(toggle));
  await waitFor(() => assert.equal(toggle.getAttribute("aria-checked"), "false"));
  assert.equal(document.querySelector('article[aria-label="Monitoring"] img'), null);
});


test("legacy camera drops preview and stale power on Home Assistant loss and provider authorization denial", async t => {
  t.after(cleanup);
  const camera = { entity_id: "switch.camera", name: "Monitoring", state: "on", power_control: true,
    device_type: "camera", camera_live: true };
  let online = true;
  let denied = false;
  mockFetch(t, async path => {
    if (path === "/api/v1/smart-home/devices") return online ? Response.json([camera])
      : Response.json({ detail: "home_assistant_unreachable" }, { status: 502 });
    if (path.endsWith("/camera-previews")) return new Response(null, { status: denied ? 403 : 404 });
    return Response.json([]);
  });
  render(createElement(SmartHomePage));
  const tile = within(await screen.findByRole("article", { name: "Monitoring" }));
  const toggle = tile.getByRole("switch", { name: "Monitoring · Praca kamery" });
  await waitFor(() => assert.equal(toggle.getAttribute("aria-checked"), "true"));
  online = false;
  await act(async () => fireEvent.click(within(document.querySelector("[data-smart-life-header]")).getByRole("button", { name: "Odśwież" })));
  await waitFor(() => assert.equal(toggle.getAttribute("aria-checked"), "false"));
  assert.equal(toggle.disabled, true);
  assert.equal(tile.queryByRole("img"), null);
  online = true;
  denied = true;
  await act(async () => fireEvent.click(within(document.querySelector("[data-smart-life-header]")).getByRole("button", { name: "Odśwież" })));
  await waitFor(() => assert.equal(toggle.disabled, true));
  assert.equal(toggle.getAttribute("aria-checked"), "false");
  assert.equal(tile.queryByRole("img"), null);
});
