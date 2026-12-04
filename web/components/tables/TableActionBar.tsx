"use client";
import ActionTray from "@/components/table/ActionTray";
import { sizePresets } from "@/lib/game";
import type { TableActionName, TableHand } from "@/lib/tables";

interface Props {
  hand: TableHand;
  pending: boolean;
  secondsLeft: number | null;
  onAction: (action: TableActionName, to?: number) => void;
}

/** Your move at a private table. Rendered with a new `key` for every decision. */
export default function TableActionBar({ hand, pending, secondsLeft, onAction }: Props) {
  const legal = hand.legal!;
  const canSize = legal.min_to !== null && legal.max_to !== null;
  const presets = canSize
    ? sizePresets({
        committed: hand.players.map((p) => p?.committed ?? 0),
        pot: hand.pot,
        legal: { call_amount: legal.call_amount, min_to: legal.min_to ?? 0, max_to: legal.max_to ?? 0 },
      })
    : [];
  return (
    <ActionTray
      legal={legal}
      presets={presets}
      pending={pending}
      status="Your turn"
      secondsLeft={secondsLeft}
      allInHint
      onAction={onAction}
    />
  );
}
