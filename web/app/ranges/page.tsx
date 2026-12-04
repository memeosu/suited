"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { API_URL, api, friendlyError } from "@/lib/api";
import { HAND_CLASSES, RANGE_PRESETS, comboCount, describeHand, labelsToRangeText } from "@/lib/hands";
import RangeGrid, { GridKey } from "@/components/RangeGrid";
import SubNav, { CHART_TABS } from "@/components/SubNav";

export default function RangesPage() {
  const [text, setText] = useState("TT+, AKs");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [stats, setStats] = useState<{ combos: number; percent: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const seq = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const parse = useCallback((t: string) => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(async () => {
      if (!API_URL) return;
      const id = ++seq.current;
      if (!t.trim()) {
        setSelected(new Set());
        setStats({ combos: 0, percent: 0 });
        setError(null);
        return;
      }
      try {
        const r = await api.parseRange(t);
        if (id !== seq.current) return;
        setSelected(new Set(r.classes));
        setStats({ combos: r.combos, percent: r.percent });
        setError(null);
      } catch (e) {
        if (id !== seq.current) return;
        setError(friendlyError(e));
      }
    }, 250);
  }, []);

  useEffect(() => {
    parse("TT+, AKs");
    return () => { if (timer.current) clearTimeout(timer.current); };
  }, [parse]);

  const onToggle = (labels: string[], add: boolean) => {
    const next = new Set(selected);
    for (const l of labels) {
      if (add) next.add(l);
      else next.delete(l);
    }
    const t = labelsToRangeText(next);
    setSelected(next);
    setText(t);
    parse(t);
  };

  const setAll = (t: string) => { setText(t); parse(t); };

  return (
    <>
      <SubNav label="Chart type" tabs={CHART_TABS} current="/ranges" />
      <header className="page-head">
        <h1>Hand charts</h1>
        <p className="lead">
          There are 169 kinds of starting hand in poker. Select the ones you want on the chart: click, or drag across several. A group of hands is called a range.
        </p>
      </header>

      <p className="callout">
        <strong>How to read the chart.</strong> Squares on the diagonal are pairs. Squares above it are suited hands, where both cards share a suit. Squares below it are offsuit hands. Suited hands are slightly stronger because they can make flushes.
      </p>

      <div className="two-col">
        <section aria-label="Chart">
          <div className="readout" aria-live="polite">
            {hover ? (
              <>
                <b>{describeHand(hover)} <span className="mono muted">{hover}</span></b>
                <span>{comboCount(hover)} possible card combinations{selected.has(hover) ? ", selected" : ""}</span>
              </>
            ) : (
              <span>Point at a square to see what it means.</span>
            )}
          </div>
          <RangeGrid selected={selected} onToggle={onToggle} onHover={setHover} hovered={hover} />
          <GridKey />
        </section>

        <section aria-label="Your selection">
          <h2 style={{ marginBottom: "1rem" }}>Your selection</h2>
          {stats && (
            <div className="stats">
              <div className="stat"><b>{stats.percent.toFixed(1)}%</b><span>of all starting hands</span></div>
              <div className="stat"><b>{stats.combos}</b><span>of 1,326 card combos</span></div>
              <div className="stat"><b>{selected.size}</b><span>of 169 hand types</span></div>
            </div>
          )}
          <h3 style={{ marginBottom: "0.6rem" }}>Quick picks</h3>
          <div className="presets" style={{ marginTop: 0, marginBottom: "1.5rem" }}>
            {RANGE_PRESETS.map((r) => (
              <button key={r.id} type="button" className="chip" aria-pressed={text === r.text} title={r.hint} onClick={() => setAll(r.text)}>
                {r.label}
              </button>
            ))}
            <button type="button" className="chip" onClick={() => setAll("")}>Clear</button>
            <button type="button" className="chip" onClick={() => setAll(labelsToRangeText(HAND_CLASSES))}>Select all</button>
          </div>
          <label htmlFor="rt">Range as text</label>
          <textarea id="rt" rows={4} style={{ width: "100%", marginTop: "0.35rem" }} value={text} onChange={(e) => { setText(e.target.value); parse(e.target.value); }} className="mono" />
          <p className="caption" style={{ marginTop: "0.5rem" }}>
            Players write ranges like <code>TT+</code> (tens or better pairs), <code>AKs</code> (ace-king suited) and <code>A5s-A2s</code>. The Odds page understands the same text.
          </p>
          {error && <div className="error" role="alert">{error}</div>}
          {!API_URL && <p className="caption">Reading range text needs the server, which is not configured.</p>}
        </section>
      </div>
    </>
  );
}
