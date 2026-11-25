"use client";
import { useRef } from "react";
import { describeHand, gridLabel } from "@/lib/hands";

interface Props {
  /** Selected class labels (editable mode) */
  selected?: ReadonlySet<string>;
  onToggle?: (labels: string[], add: boolean) => void;
  /** Heatmap mode: label -> frequency 0..1 */
  freq?: Record<string, number>;
  /** Called with the hand under the pointer (or null when it leaves the grid). */
  onHover?: (label: string | null) => void;
  hovered?: string | null;
  /** Accessible name for the chart. */
  label?: string;
}

export default function RangeGrid({ selected, onToggle, freq, onHover, hovered, label = "Starting hand chart" }: Props) {
  const drag = useRef<{ add: boolean } | null>(null);
  const editable = !!onToggle && !!selected;

  const apply = (l: string) => {
    if (!drag.current || !onToggle) return;
    onToggle([l], drag.current.add);
  };

  const cells = [];
  for (let r = 0; r < 13; r++) {
    for (let c = 0; c < 13; c++) {
      const l = gridLabel(r, c);
      const f = freq?.[l];
      const isSel = selected?.has(l) ?? false;
      // Heat charts: brighter cream means "more often". The ramp tops out at 0.37 so the light
      // label keeps at least 4.5:1 contrast on every cell.
      const style = f !== undefined ? { background: `oklch(0.95 0.03 95 / ${(0.06 + 0.31 * f).toFixed(3)})` } : undefined;
      const kind = r === c ? " pair" : r < c ? " suit" : "";
      cells.push(
        <div
          key={l}
          className={`rcell${f === undefined ? kind : " heat"}${isSel ? " sel" : ""}${editable ? " clickable" : ""}${hovered === l ? " hovered" : ""}`}
          style={style}
          title={f !== undefined ? `${describeHand(l)}: ${(f * 100).toFixed(0)}%` : describeHand(l)}
          onPointerDown={editable ? (e) => {
            e.preventDefault();
            (e.target as Element).releasePointerCapture?.(e.pointerId);
            drag.current = { add: !isSel };
            apply(l);
          } : undefined}
          onPointerEnter={() => { if (editable) apply(l); onHover?.(l); }}
        >
          {l}
        </div>,
      );
    }
  }
  return (
    <div
      className="rgrid"
      role="group"
      aria-label={label}
      onPointerUp={() => { drag.current = null; }}
      onPointerLeave={() => { drag.current = null; onHover?.(null); }}
    >
      {cells}
    </div>
  );
}

/** Colour key shown under a chart. */
export function GridKey({ heat }: { heat?: string }) {
  return (
    <div className="keys">
      {heat ? (
        <span><i style={{ background: "oklch(0.95 0.03 95)" }} />{heat}. Brighter squares are chosen more often.</span>
      ) : (
        <>
          <span><i style={{ background: "oklch(0.34 0.03 70)" }} />Pairs</span>
          <span><i style={{ background: "oklch(0.31 0.035 235)" }} />Suited (same suit)</span>
          <span><i style={{ background: "var(--surface)" }} />Offsuit (different suits)</span>
          <span><i style={{ background: "var(--accent)" }} />Selected</span>
        </>
      )}
    </div>
  );
}
