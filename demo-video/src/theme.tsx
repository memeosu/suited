import React from "react";
import { Easing, interpolate, useCurrentFrame } from "remotion";
import { loadFont as loadInter } from "@remotion/google-fonts/Inter";
import { loadFont as loadMono } from "@remotion/google-fonts/JetBrainsMono";

// Night Session, the app's look: a near-black room, surfaces a step lighter
// by level, white for the main thing, one violet for what is live.
export const C = {
  bg: "oklch(0.145 0.004 286)",
  surface: "oklch(0.215 0.004 286)",
  surface2: "oklch(0.275 0.005 286)",
  text: "oklch(0.97 0.002 286)",
  text2: "oklch(0.76 0.006 286)",
  text3: "oklch(0.62 0.008 286)",
  hairline: "oklch(0.6 0.01 286 / 0.28)",
  tint: "oklch(0.78 0.12 295)",
  tintSoft: "oklch(0.78 0.12 295 / 0.16)",
};

export const sans = loadInter("normal", {
  weights: ["300", "400", "600", "700"],
  subsets: ["latin"],
}).fontFamily;
export const mono = loadMono("normal", {
  weights: ["400", "500"],
  subsets: ["latin"],
}).fontFamily;

// The house curve for anything arriving: quick off the mark, a long soft settle
export const EASE = Easing.bezier(0.16, 1, 0.3, 1);
export const clamp = {
  extrapolateLeft: "clamp",
  extrapolateRight: "clamp",
} as const;

/**
 * Words that rise into place one after another from a slight blur, the way
 * Apple's keynote titles arrive. `at` is the first word's frame; `out` fades
 * the whole line up and away from that frame.
 */
export const Words: React.FC<{
  text: string;
  at?: number;
  stagger?: number;
  out?: number;
  style?: React.CSSProperties;
  accent?: string[];
}> = ({ text, at = 0, stagger = 3, out, style, accent = [] }) => {
  const frame = useCurrentFrame();
  const words = text.split(" ");
  const leave =
    out === undefined
      ? 0
      : interpolate(frame, [out, out + 12], [0, 1], { ...clamp, easing: Easing.bezier(0.7, 0, 0.84, 0) });
  return (
    <div
      style={{
        ...style,
        opacity: 1 - leave,
        translate: `0px ${-leave * 24}px`,
        filter: `blur(${leave * 8}px)`,
      }}
    >
      {words.map((w, i) => {
        const p = interpolate(frame, [at + i * stagger, at + i * stagger + 22], [0, 1], { ...clamp, easing: EASE });
        return (
          <span
            key={i}
            style={{
              display: "inline-block",
              whiteSpace: "pre",
              opacity: p,
              translate: `0px ${(1 - p) * 0.45}em`,
              filter: `blur(${(1 - p) * 10}px)`,
              color: accent.includes(w) ? C.tint : undefined,
            }}
          >
            {w}
            {i < words.length - 1 ? " " : ""}
          </span>
        );
      })}
    </div>
  );
};

/** A keyword in a quiet pill, set in mono so it reads as technical. */
export const Chip: React.FC<{ label: string; at: number; out?: number; live?: boolean }> = ({ label, at, out, live }) => {
  const frame = useCurrentFrame();
  const p = interpolate(frame, [at, at + 20], [0, 1], { ...clamp, easing: EASE });
  const leave = out === undefined ? 0 : interpolate(frame, [out, out + 10], [0, 1], clamp);
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 12,
        height: 60,
        padding: "0 26px",
        borderRadius: 30,
        background: live ? C.tintSoft : C.surface,
        boxShadow: `inset 0 0 0 1px ${live ? "oklch(0.78 0.12 295 / 0.35)" : C.hairline}`,
        color: live ? C.tint : C.text2,
        fontFamily: mono,
        fontSize: 28,
        fontWeight: 500,
        letterSpacing: "-0.01em",
        whiteSpace: "nowrap",
        opacity: p * (1 - leave),
        scale: `${0.92 + p * 0.08}`,
        translate: `0px ${(1 - p) * 14 - leave * 10}px`,
        filter: `blur(${(1 - p) * 6 + leave * 6}px)`,
      }}
    >
      <span
        style={{
          width: 8,
          height: 8,
          borderRadius: 4,
          background: live ? C.tint : C.text3,
        }}
      />
      {label}
    </span>
  );
};

/** The app's own mark: two cards, the front one with a spade cut out. */
export const BrandMark: React.FC<{ size: number }> = ({ size }) => (
  <svg width={size} height={size} viewBox="0 0 22 22">
    <rect x="2.5" y="4" width="11" height="15" rx="2.6" transform="rotate(-10 8 11.5)" fill={C.text} opacity="0.35" />
    <rect x="8" y="3" width="11" height="15" rx="2.6" transform="rotate(8 13.5 10.5)" fill={C.text} />
    <path
      d="M13.9 7.6c-.9 1.4-2.6 2.2-2.6 3.6 0 .8.6 1.4 1.4 1.4.4 0 .8-.2 1-.5l-.4 1.6h1.6l-.4-1.6c.2.3.6.5 1 .5.8 0 1.4-.6 1.4-1.4 0-1.4-1.7-2.2-2.6-3.6Z"
      fill={C.bg}
      transform="rotate(8 13.5 10.5)"
    />
  </svg>
);

/** A soft violet light low behind the scene, slowly drifting. */
export const Glow: React.FC<{ x?: string; y?: string; strength?: number }> = ({ x = "50%", y = "70%", strength = 0.22 }) => {
  const frame = useCurrentFrame();
  const drift = Math.sin(frame / 60) * 3;
  return (
    <div
      style={{
        position: "absolute",
        inset: 0,
        background: `radial-gradient(60% 55% at calc(${x} + ${drift}%) ${y}, oklch(0.5 0.13 295 / ${strength}), transparent 70%)`,
      }}
    />
  );
};

/**
 * The scene's words leave before the cut: up, blurred and faded over its last
 * frames, so two scenes' type never sits on top of each other in a crossfade.
 */
export const Exit: React.FC<{ children: React.ReactNode; end: number; frames?: number }> = ({ children, end, frames = 16 }) => {
  const frame = useCurrentFrame();
  const durationInFrames = end;
  const p = interpolate(frame, [durationInFrames - frames - 15, durationInFrames - 15], [0, 1], {
    ...clamp,
    easing: Easing.bezier(0.7, 0, 0.84, 0),
  });
  return (
    <div style={{ position: "absolute", inset: 0, opacity: 1 - p, translate: `0px ${-p * 30}px`, filter: `blur(${p * 10}px)` }}>
      {children}
    </div>
  );
};
