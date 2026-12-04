"use client";
import ActionTray from "@/components/table/ActionTray";
import { betPresets, type ActionName, type GameView } from "@/lib/game";

interface Props {
  game: GameView;
  pending: boolean;
  onAction: (action: ActionName, to?: number) => void;
}

/** Your move against the computer. Rendered with a new `key` for every decision. */
export default function ActionBar({ game, pending, onAction }: Props) {
  return (
    <ActionTray
      legal={game.legal!}
      presets={betPresets(game)}
      pending={pending}
      status={pending ? "The computer is thinking" : "Your turn"}
      onAction={onAction}
    />
  );
}
