import {
  Cloud, CloudDrizzle, CloudFog, CloudLightning, CloudMoon, CloudRain, CloudSnow, CloudSun, Moon, Sun,
} from "lucide-react";

import { localWeatherDay, type WeatherSample, type WeatherValue } from "./weather-data";

const conditions = {
  clear: ["Bezchmurnie", "Clear", "Klar"],
  partly: ["Częściowe zachmurzenie", "Partly cloudy", "Teilweise bewölkt"],
  clouds: ["Pochmurno", "Overcast", "Bedeckt"],
  fog: ["Mgła", "Fog", "Nebel"],
  drizzle: ["Mżawka", "Drizzle", "Nieselregen"],
  rain: ["Deszcz", "Rain", "Regen"],
  ice: ["Marznący opad", "Freezing precipitation", "Gefrierender Niederschlag"],
  snow: ["Śnieg", "Snow", "Schnee"],
  storm: ["Burza", "Thunderstorm", "Gewitter"],
} as const;

export function weatherSymbol(code: WeatherValue, night: boolean, language: string) {
  const ordinary = { icon: Cloud, tone: "text-sky-300", label: "" };
  if (typeof code !== "number") return ordinary;
  const index = language === "pl" ? 0 : language === "de" ? 2 : 1;
  if (code === 0) return {
    icon: night ? Moon : Sun, tone: night ? "text-violet-300" : "text-amber-300",
    label: conditions.clear[index],
  };
  if (code === 1 || code === 2) return {
    icon: night ? CloudMoon : CloudSun, tone: night ? "text-violet-300" : "text-amber-300",
    label: conditions.partly[index],
  };
  if (code === 3) return { ...ordinary, label: conditions.clouds[index] };
  if (code === 45 || code === 48) return { ...ordinary, icon: CloudFog, label: conditions.fog[index] };
  if ([56, 57, 66, 67].includes(code)) {
    return { ...ordinary, icon: CloudDrizzle, label: conditions.ice[index] };
  }
  if ([51, 53, 55].includes(code)) {
    return { ...ordinary, icon: CloudDrizzle, label: conditions.drizzle[index] };
  }
  if ([61, 63, 65, 80, 81, 82].includes(code)) {
    return { ...ordinary, icon: CloudRain, label: conditions.rain[index] };
  }
  if ([71, 73, 75, 77, 85, 86].includes(code)) {
    return { ...ordinary, icon: CloudSnow, label: conditions.snow[index] };
  }
  return [95, 96, 99].includes(code)
    ? { icon: CloudLightning, tone: "text-violet-300", label: conditions.storm[index] }
    : ordinary;
}

export function weatherAtNight(time: string, astronomy: WeatherSample | undefined, timezone: string) {
  const at = Date.parse(time);
  if (!Number.isFinite(at) || !astronomy || localWeatherDay(at, timezone) !== astronomy.time) return false;
  const rise = Date.parse(String(astronomy.values.sunrise));
  const set = Date.parse(String(astronomy.values.sunset));
  return Number.isFinite(rise) && Number.isFinite(set) && (at < rise || at >= set);
}
