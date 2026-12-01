import type { CSSProperties } from "react";
import { BatIcon } from "./icons";

/** Fixed per-ember values so renders are stable: left %, size px, duration s, delay s, drift px. */
const EMBERS: ReadonlyArray<readonly [number, number, number, number, number]> = [
  [6, 3, 14, 0, 20],
  [14, 2, 18, 4, -16],
  [23, 4, 16, 8, 24],
  [31, 2, 20, 2, -12],
  [42, 3, 15, 6, 18],
  [51, 2, 19, 10, -22],
  [60, 4, 17, 1, 14],
  [68, 2, 21, 7, -18],
  [77, 3, 16, 3, 22],
  [85, 2, 18, 9, -14],
  [92, 4, 15, 5, 16],
];

/** Purely decorative backdrop: moon glow, drifting fog, rising embers, one passing bat. Hidden from assistive tech. */
export function Atmosphere() {
  return (
    <div className="atmosphere" aria-hidden="true">
      <div className="atmosphere__moon" />
      <div className="atmosphere__fog atmosphere__fog--a" />
      <div className="atmosphere__fog atmosphere__fog--b" />
      {EMBERS.map(([left, size, dur, delay, drift]) => (
        <span
          key={left}
          className="ember"
          style={
            {
              left: `${left}%`,
              width: size,
              height: size,
              animationDuration: `${dur}s`,
              animationDelay: `${delay}s`,
              "--drift": `${drift}px`,
            } as CSSProperties
          }
        />
      ))}
      <BatIcon className="bat" />
    </div>
  );
}
