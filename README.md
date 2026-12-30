# Venom Smart Life

Requires a Venom host with module ABI 1.12.0 (introduced by the Vision integration). Update the host before upgrading this module.

[Wersja polska](README_PL.md) · [Setup](#setup) · [Detailed configuration in Polish](docs/PL/CONFIGURATION.md)

Open `/smart-life` in Venom to control devices, review activity, check outdoor conditions and find something to watch. Chat 2.0 also offers a compact remote at `/chat2/pilot`. Available tabs depend on the installation.

These screenshots show a local Venom instance on 16 December 2026. Activity charts use sample data. Select an image to enlarge it.

## Smart Home

[![Light controls and TV remote](docs/assets/home-en.jpeg)](docs/assets/home-en.jpeg)

| Tab | What you can do |
| --- | --- |
| **Devices** | Adjust lights, use the TV remote or open a device name for details. Camera controls and live video depend on the integration. |
| **Home history** | Select a device and compare the last 24 hours or 7 days. Gaps indicate missing readings. |
| **Scenes** | Apply a saved group of settings or run a Home Assistant scene. Try the [lighting examples](examples/daily-lighting.venom.example.json). |
| **Automations** | Check what triggered a scene and whether the device confirmed the change. New rules start disabled. Enabled rules can run with the panel closed. |

**Air purifier.** Turn it on and select **Manual**. On supported models the slider sets a level from 0 to 14. RPM shows the measured fan speed. Open history to see how PM2.5 changed.

**Vision and camera movement.** In the Xiaomi live preview in Smart Life or Pilot, select **Vision** to see objects detected in current frames. USB previews on a PC also support Vision. Enable the Vision module in Venom to use detection.

Smart Life shows the confirmed availability, enabled state and live image independently. Active Xiaomi previews are shared with Vision and can be opened in both panels. USB and Quest use the provider previews exposed by Vision when that module is available. To share a Quest image here, explicitly select operator sharing in the headset app. Private sharing codes remain in the authorized Vision view. Closing a panel disconnects its viewer without stopping a shared preview.

**Camera and sensor controls.** Use the camera cards in Smart Life to manage Xiaomi and USB capture, and the **Quest measurements** controls to pause or resume RGB, native depth and pose independently after the scanner operator grants access on the headset. The headset confirms changes through the shared Vision provider. Compatible Rider-Pi and Loona modules also expose camera controls: Rider uses the Pi pipeline, while Loona requires a stopped pilot reservation and confirmed privacy settings. Disabling Loona camera or microphone closes the media session. Enabling access does not automatically open its preview. Controls report unknown or unavailable state when confirmation is missing.

Only the Xiaomi preview supports automatic movement. Disable patrol and onboard human tracking, then select an object ID with a score of at least 60%. The camera keeps following that target while the preview is visible. Two successive positions outside the central area must agree on the correction direction. A weak score pauses movement. The panel shows the camera state and the number of steps used.

After each step the controller ignores position changes for 0.6 seconds as the camera settles. It sends at most one step every 1.2 seconds and up to 20 steps per selection. **STOP**, manual controls, loss of the target or video, and leaving the preview all cancel tracking. A step already sent may finish. If two similar objects overlap, Vision may lose their identity. Select a target again to resume.

**Vision rules.** After configuring a trusted Vision provider with the private server token and enabling `--automation`, select the source under state changes. Use `vision.person` and `vision.motion` for presence and movement, or `vision.objects` for a count. Only detections with scores of at least 0.6 count. Each signal needs two consecutive matching samples and expires after 2.5 seconds. Missing readings are unknown. Camera previews and file playback cannot trigger these rules.

With the Vision semantic model, a rule can also watch an individual category, such as a chair or a bottle. Select a yes/no value for presence or a whole number from 0 to 64 for the object count. The Xiaomi provider reads the existing preview with `python -m scripts.provider xiaomi --entity switch.cam --automation` from the Vision checkout. Replace the sample entity with the configured camera identifier. Keep the token in the trusted provider environment.

## User activity

[![Seven days of sample steps and distance](docs/assets/activity-en.jpeg)](docs/assets/activity-en.jpeg)

Choose a time range and source. Compare daily steps and distance, then scroll to sleep, heart rate, SpO₂, calories and completed workouts. Use the source filter to separate phone updates from Mi Fitness archives. Check the last measurement time before comparing today with a full day.

**Wi-Fi phone sync in the dev profile.** Once you [configure the reader and enable scheduling (Polish guide)](docs/PL/WINDOWS.md), Smart Life reads the phone when the API is ready and every 15 minutes thereafter. Closing the browser tab leaves sync running. Stopping the API pauses reads. Windows does not start WSL for this job. On restart, Venom imports available records and skips duplicates. Health Pilot provides 72 hours of history and screen events cover 26 hours. Longer breaks can leave gaps.

## Outdoor conditions

[![Weather and daylight in Warsaw Bemowo](docs/assets/weather-en.jpeg)](docs/assets/weather-en.jpeg)

The **Weather** tab on mobile shows Open-Meteo model data for Warsaw Bemowo. Check weather and air quality, then choose a metric and period in **History**. In **Sun and Moon**, change the date to find sunset, twilight and golden hour. Select **Now** to return to today.

## Smart TV

[![Background downloads and daily TMDB requests](docs/assets/smart-tv-en.jpeg)](docs/assets/smart-tv-en.jpeg)

1. Open `/smart-life?tab=smart-tv` and save your Polish streaming platforms in **Settings**. Optionally import an IMDb or [Filmweb2Letterboxd](https://github.com/JSerwatka/Filmweb2Letterboxd) CSV.
2. Browse **For you** and **New releases**. Save a title to **My list** or search **Catalog**. The first page shows up to 18 titles. The database counter includes titles outside current offers.
3. Mark a title as watched to exclude it from new suggestions. An optional 1–10 rating updates recommendations locally. Only performances you rate influence actor preferences. Edit or remove ratings in **History**.
4. **Watch on TV** can open the streaming app. Opening the title itself requires a compatible link and remote. On Titan OS you may need to search inside the app.

**Catalog** and **Settings** let you pause downloads after the current page and resume later, even after a restart. Compare new titles, requests and errors over 7 or 30 days. Cache hits do not count as requests.

## Setup

From the Venom root, install the module into the backend environment.

```bash
git clone https://github.com/mpieniak01/venom-module-smart-life.git modules/venom-module-smart-life
.venv/bin/python -m pip install -e ./modules/venom-module-smart-life
```


1. Append `manifest:/absolute/path/to/venom/modules/venom-module-smart-life/module.json` to `API_OPTIONAL_MODULES` using your actual path. Set `NEXT_PUBLIC_FEATURE_SMART_HOME=true` in the frontend profile.
2. Save the Home Assistant token in `~/.config/venom/smart-home.token` with permissions `600`. List devices in `~/.config/venom/smart-home.json`. See the [configuration examples](docs/PL/CONFIGURATION.md#włączenie-modułu).
3. For activity, set `VENOM_SMART_HOME_ACTIVITY_ENABLED=1` on the backend. For Smart TV, copy the [TMDB API Read Access Token](https://www.themoviedb.org/settings/api) to `TMDB_READ_TOKEN` in the local backend `.env.dev` without the Bearer prefix. Keep secrets out of public frontend variables.
4. Restart Venom and open `/smart-life`. If device states are missing, check Home Assistant connectivity and token permissions before retrying **Refresh**.

Availability data comes from [JustWatch via TMDB](https://developer.themoviedb.org/reference/movie-watch-providers).

This product uses the TMDB API but is not endorsed or certified by TMDB.
