"use client";

import { useEffect, useRef, useState } from "react";

import moonSurface from "./moon-surface.json";

type MoonDiscProps = {
  illumination: number;
  sunAltitude: number;
  sunAzimuth: number;
  moonAltitude: number;
  moonAzimuth: number;
};

const diameter = 224;
const radius = diameter / 2;
const radians = Math.PI / 180;

function sunDirection({ illumination, sunAltitude, sunAzimuth, moonAltitude, moonAzimuth }: MoonDiscProps) {
  const sunHeight = sunAltitude * radians;
  const moonHeight = moonAltitude * radians;
  const azimuthDifference = (sunAzimuth - moonAzimuth) * radians;

  // Project the Sun onto the Moon's sky plane, with the local zenith at the top.
  const right = Math.cos(sunHeight) * Math.sin(azimuthDifference);
  const up = Math.sin(sunHeight) * Math.cos(moonHeight)
    - Math.cos(sunHeight) * Math.sin(moonHeight) * Math.cos(azimuthDifference);
  const positionAngle = Math.atan2(up, right);
  const towardObserver = Math.max(-1, Math.min(1, illumination / 50 - 1));
  const acrossDisc = Math.sqrt(1 - towardObserver ** 2);

  return [acrossDisc * Math.cos(positionAngle), acrossDisc * Math.sin(positionAngle), towardObserver];
}

export function MoonDisc({ illumination, sunAltitude, sunAzimuth, moonAltitude, moonAzimuth }: MoonDiscProps) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [surface, setSurface] = useState<ImageData>();

  useEffect(() => {
    const texture = document.createElement("img");
    texture.onload = () => {
      const buffer = document.createElement("canvas");
      buffer.width = buffer.height = diameter;
      const context = buffer.getContext("2d");
      if (context) {
        context.drawImage(texture, 0, 0, diameter, diameter);
        setSurface(context.getImageData(0, 0, diameter, diameter));
      }
    };
    texture.src = moonSurface.image;
    return () => { texture.onload = null; };
  }, []);

  useEffect(() => {
    if (!surface) return;
    const context = canvas.current?.getContext("2d");
    if (!context) return;

    const [lightX, lightY, lightZ] = sunDirection({ illumination, sunAltitude, sunAzimuth, moonAltitude, moonAzimuth });
    const output = context.createImageData(diameter, diameter);
    for (let row = 0; row < diameter; row += 1) {
      const y = 1 - (row + 0.5) / radius;
      for (let column = 0; column < diameter; column += 1) {
        const x = (column + 0.5) / radius - 1;
        const depth = 1 - x * x - y * y;
        if (depth <= 0) continue;

        const facing = Math.sqrt(depth);
        const sunlight = Math.max(0, x * lightX + y * lightY + facing * lightZ);
        // Lunar regolith scatters light strongly back toward its source. A little
        // ambient light keeps the unlit part of the disc visible in the panel.
        const reflected = 0.7 * sunlight / (sunlight + facing) + 0.3 * sunlight;
        const brightness = 0.16 + 1.14 * Math.sqrt(reflected);
        const i = (row * diameter + column) * 4;
        output.data[i] = surface.data[i] * brightness;
        output.data[i + 1] = surface.data[i + 1] * brightness;
        output.data[i + 2] = surface.data[i + 2] * brightness;
        output.data[i + 3] = 255;
      }
    }
    context.putImageData(output, 0, 0);
  }, [illumination, moonAltitude, moonAzimuth, sunAltitude, sunAzimuth, surface]);

  return <canvas ref={canvas} aria-hidden width={diameter} height={diameter}
    className="size-24 shrink-0 sm:size-28" />;
}
