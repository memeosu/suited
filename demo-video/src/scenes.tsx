import React from "react";
import { AbsoluteFill, interpolate, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { Video } from "@remotion/media";
import { BrandMark, C, Chip, clamp, EASE, Exit, Glow, mono, sans, Words } from "./theme";

const Eyebrow: React.FC<{ text: string; at: number; out?: number }> = ({ text, at, out }) => {
  const frame = useCurrentFrame();
  const p = interpolate(frame, [at, at + 18], [0, 1], { ...clamp, easing: EASE });
  const leave = out === undefined ? 0 : interpolate(frame, [out, out + 10], [0, 1], clamp);
  return (
    <div
      style={{
        fontFamily: mono,
        fontSize: 26,
        fontWeight: 500,
        letterSpacing: "0.22em",
        color: C.tint,
        opacity: p * (1 - leave),
        translate: `${(1 - p) * -16}px 0px`,
      }}
    >
      {text}
    </div>
  );
};

// ---- 1. Opening title -------------------------------------------------------

export const Intro: React.FC = () => {
  const frame = useCurrentFrame();
  const mark = interpolate(frame, [0, 24], [0, 1], { ...clamp, easing: EASE });
  return (
    <AbsoluteFill style={{ background: C.bg, fontFamily: sans, color: C.text, alignItems: "center", justifyContent: "center" }}>
      <Glow y="80%" strength={0.18} />
      <Exit end={105}>
      <AbsoluteFill style={{ alignItems: "center", justifyContent: "center" }}>
      <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 28 }}>
        <div style={{ opacity: mark, scale: `${0.8 + mark * 0.2}`, rotate: `${(1 - mark) * -8}deg` }}>
          <BrandMark size={120} />
        </div>
        <Words
          text="Poker Odds Lab"
          at={8}
          stagger={4}
          style={{ fontSize: 150, fontWeight: 700, letterSpacing: "-0.045em", lineHeight: 1 }}
        />
        <Words
          text="Play. Ask. Study."
          at={30}
          stagger={8}
          accent={["Ask."]}
          style={{ fontSize: 56, fontWeight: 400, letterSpacing: "-0.02em", color: C.text2 }}
        />
      </div>
      </AbsoluteFill>
      </Exit>
    </AbsoluteFill>
  );
};

// ---- 2. The product, with its features named beside it ----------------------

// Frames where each beat starts in the recorded loop (30 fps): the fold at
// 1.5s, the coach sheet at 3s, the answer streaming at 6.5s, the engine's
// number at 8.2s, the next deal at 11.3s.
const PLAY = 0;
const ASK = 92;
const STUDY = 248;

export const Product: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  // This scene's own length (useVideoConfig gives the whole film's)
  const durationInFrames = 420;
  const enter = interpolate(frame, [0, 30], [0, 1], { ...clamp, easing: EASE });
  return (
    <AbsoluteFill style={{ background: C.bg, fontFamily: sans, color: C.text }}>
      <Glow x="68%" y="60%" strength={0.16} />

      {/* The recorded demo, framed like a window on the right; a slow push in */}
      <div
        style={{
          position: "absolute",
          left: 640,
          top: 146,
          width: 1190,
          height: 785,
          borderRadius: 28,
          overflow: "hidden",
          boxShadow: `0 0 0 1px ${C.hairline}, 0 40px 120px oklch(0 0 0 / 0.6)`,
          opacity: enter,
          translate: `${(1 - enter) * 60}px 0px`,
          scale: `${interpolate(frame, [0, durationInFrames], [0.985, 1.025])}`,
        }}
      >
        <Video src={staticFile("demo.mp4")} muted style={{ width: "100%", height: "100%", objectFit: "cover" }} />
      </div>

      {/* The left column: one feature at a time, in step with the demo */}
      <Exit end={420}>
      <div style={{ position: "absolute", left: 110, top: 300, width: 480 }}>
        <div style={{ position: "absolute", inset: 0 }}>
          <Eyebrow text="01  PLAY" at={PLAY + 10} out={ASK - 12} />
          <Words
            text="Hold'em with friends."
            at={PLAY + 14}
            out={ASK - 12}
            style={{ marginTop: 22, fontSize: 76, fontWeight: 700, letterSpacing: "-0.035em", lineHeight: 1.02 }}
          />
          <div style={{ display: "flex", flexWrap: "wrap", gap: 14, marginTop: 40 }}>
            <Chip label="2–4 players" at={PLAY + 34} out={ASK - 14} />
            <Chip label="side pots" at={PLAY + 40} out={ASK - 14} />
            <Chip label="turn timer" at={PLAY + 46} out={ASK - 14} live />
          </div>
        </div>

        <div style={{ position: "absolute", inset: 0 }}>
          <Eyebrow text="02  ASK" at={ASK} out={STUDY - 12} />
          <Words
            text="A coach that shows its work."
            at={ASK + 4}
            out={STUDY - 12}
            accent={["coach"]}
            style={{ marginTop: 22, fontSize: 76, fontWeight: 700, letterSpacing: "-0.035em", lineHeight: 1.02 }}
          />
          <div style={{ display: "flex", flexWrap: "wrap", gap: 14, marginTop: 40 }}>
            <Chip label="RAG" at={ASK + 30} out={STUDY - 14} live />
            <Chip label="BM25 + vectors" at={ASK + 36} out={STUDY - 14} />
            <Chip label="cited sources" at={ASK + 42} out={STUDY - 14} />
            <Chip label="engine as tools" at={ASK + 48} out={STUDY - 14} />
          </div>
        </div>

        <div style={{ position: "absolute", inset: 0 }}>
          <Eyebrow text="03  STUDY" at={STUDY} />
          <Words
            text="Every number from the engine."
            at={STUDY + 4}
            style={{ marginTop: 22, fontSize: 76, fontWeight: 700, letterSpacing: "-0.035em", lineHeight: 1.02 }}
          />
          <div style={{ display: "flex", flexWrap: "wrap", gap: 14, marginTop: 40 }}>
            <Chip label="exact equity" at={STUDY + 30} live />
            <Chip label="Monte Carlo" at={STUDY + 36} />
            <Chip label="13×13 ranges" at={STUDY + 42} />
          </div>
        </div>
      </div>

      </Exit>

      {/* A thin progress line along the foot, the three chapters marked */}
      <div style={{ position: "absolute", left: 110, right: 100, bottom: 70, height: 2, background: C.hairline, opacity: enter }}>
        <div
          style={{
            height: "100%",
            width: `${interpolate(frame, [0, durationInFrames], [0, 100], clamp)}%`,
            background: C.tint,
          }}
        />
      </div>
      <div style={{ position: "absolute", right: 100, bottom: 92, fontFamily: mono, fontSize: 22, color: C.text3, opacity: enter }}>
        {`00:${String(Math.floor(frame / fps)).padStart(2, "0")}`}
      </div>
    </AbsoluteFill>
  );
};

// ---- 3. Under the hood -------------------------------------------------------

const Stat: React.FC<{ at: number; value: (p: number) => string; label: string; live?: boolean }> = ({ at, value, label, live }) => {
  const frame = useCurrentFrame();
  const p = interpolate(frame, [at, at + 24], [0, 1], { ...clamp, easing: EASE });
  const count = interpolate(frame, [at, at + 40], [0, 1], { ...clamp, easing: EASE });
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 18,
        paddingTop: 28,
        borderTop: `1px solid ${live ? C.tint : C.hairline}`,
        opacity: p,
        translate: `0px ${(1 - p) * 30}px`,
        filter: `blur(${(1 - p) * 8}px)`,
      }}
    >
      <div style={{ fontSize: 104, fontWeight: 300, letterSpacing: "-0.045em", lineHeight: 1, fontVariantNumeric: "tabular-nums" }}>
        {value(count)}
      </div>
      <div style={{ fontSize: 30, color: C.text2, letterSpacing: "-0.01em", lineHeight: 1.3 }}>{label}</div>
    </div>
  );
};

export const Engine: React.FC = () => {
  return (
    <AbsoluteFill style={{ background: C.bg, fontFamily: sans, color: C.text }}>
      <Glow x="20%" y="0%" strength={0.14} />
      <Exit end={210}>
      <div style={{ position: "absolute", left: 110, right: 110, top: 150 }}>
        <Eyebrow text="UNDER THE HOOD" at={4} />
        <Words
          text="An engine built in-house."
          at={8}
          accent={["in-house."]}
          style={{ marginTop: 22, fontSize: 96, fontWeight: 700, letterSpacing: "-0.04em", lineHeight: 1 }}
        />

        <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 56, marginTop: 110 }}>
          <Stat at={34} value={(p) => `${(9.7 * p).toFixed(1)}M`} label="hands evaluated per second" live />
          <Stat at={42} value={(p) => `${(133.8 * p).toFixed(1)}M`} label="7-card hands verified, all of them" />
          <Stat at={50} value={(p) => `${Math.max(1, Math.round(20 * p))} ms`} label="to solve a push/fold Nash chart" />
          <Stat at={58} value={(p) => `${Math.round(2280 * p).toLocaleString("en-US")}`} label="coach answers, zero hidden cards leaked" />
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: 14, marginTop: 96 }}>
          <Chip label="CFR+" at={84} live />
          <Chip label="MCCFR" at={88} />
          <Chip label="NumPy" at={92} />
          <Chip label="FastAPI" at={96} />
          <Chip label="pgvector" at={100} />
          <Chip label="Next.js" at={104} />
          <Chip label="TypeScript" at={108} />
        </div>
      </div>
      </Exit>
    </AbsoluteFill>
  );
};

// ---- 4. Closing card -------------------------------------------------------

export const Outro: React.FC = () => {
  const frame = useCurrentFrame();
  const mark = interpolate(frame, [0, 24], [0, 1], { ...clamp, easing: EASE });
  const url = interpolate(frame, [34, 56], [0, 1], { ...clamp, easing: EASE });
  return (
    <AbsoluteFill style={{ background: C.bg, fontFamily: sans, color: C.text, alignItems: "center", justifyContent: "center" }}>
      <Glow y="85%" strength={0.2} />
      <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 30 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 32 }}>
          <div style={{ opacity: mark, scale: `${0.8 + mark * 0.2}` }}>
            <BrandMark size={110} />
          </div>
          <Words text="Poker Odds Lab" at={6} stagger={4} style={{ fontSize: 120, fontWeight: 700, letterSpacing: "-0.045em", lineHeight: 1 }} />
        </div>
        <div
          style={{
            height: 64,
            display: "flex",
            alignItems: "center",
            padding: "0 32px",
            borderRadius: 32,
            background: C.text,
            color: C.bg,
            fontSize: 30,
            fontWeight: 600,
            letterSpacing: "-0.01em",
            opacity: url,
            translate: `0px ${(1 - url) * 20}px`,
          }}
        >
          poker-equity-engine.vercel.app
        </div>
        <Words
          text="Play money only. Built to study."
          at={50}
          stagger={3}
          style={{ fontSize: 30, color: C.text3, letterSpacing: "-0.01em" }}
        />
      </div>
    </AbsoluteFill>
  );
};
