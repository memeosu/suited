"use client";
import { Suspense } from "react";
import Lobby from "@/components/tables/Lobby";
import PlayerGate from "@/components/tables/PlayerGate";

export default function TablesPage() {
  return (
    <>
      <header className="page-head">
        <h1>Play with friends</h1>
        <p className="lead">
          Make a private table, send the link, and play Texas Hold&rsquo;em with up to three friends. Play chips
          only: they cannot be bought, cashed out or swapped for anything.
        </p>
      </header>
      <PlayerGate>
        {(player) => (
          <Suspense fallback={<p className="muted" role="status">Loading&hellip;</p>}>
            <Lobby player={player} />
          </Suspense>
        )}
      </PlayerGate>
    </>
  );
}
