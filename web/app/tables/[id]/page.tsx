"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect } from "react";
import PlayerGate from "@/components/tables/PlayerGate";
import TableRoom from "@/components/tables/TableRoom";
import { ApiError, friendlyError } from "@/lib/api";
import { savePlayer } from "@/lib/player";
import { showTelegramBack } from "@/lib/telegram";
import { tablesApi, type Player, type TableActionName, type TableView } from "@/lib/tables";

type Move =
  | { kind: "act"; action: TableActionName; to?: number }
  | { kind: "deal" }
  | { kind: "rebuy" }
  | { kind: "back" }
  | { kind: "kick"; seat: number }
  | { kind: "close" };

const tableKey = (id: string) => ["table", id] as const;

function TableScreen({ player, id }: { player: Player; id: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();

  const table = useQuery({
    queryKey: tableKey(id),
    queryFn: () => tablesApi.get(player, id),
    // Everyone's view is refreshed every two seconds, but not while the tab is hidden.
    refetchInterval: 2000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  });

  useEffect(() => showTelegramBack(() => router.push("/tables")), [router]);

  const move = useMutation({
    mutationFn: ({ move, view }: { move: Move; view: TableView }) => {
      switch (move.kind) {
        case "deal":
          return tablesApi.deal(player, id, view.hand?.number ?? 0);
        case "rebuy":
          return tablesApi.rebuy(player, id);
        case "back":
          return tablesApi.back(player, id);
        case "kick":
          return tablesApi.kick(player, id, move.seat);
        case "close":
          return tablesApi.close(player, id);
        case "act":
          return tablesApi.act(player, id, {
            // The server rejects these if the table has moved on, so a double tap or a second
            // tab cannot act twice.
            hand_number: view.hand!.number,
            sequence: view.hand!.sequence,
            action: move.action,
            to: move.to ?? null,
          });
      }
    },
    // An older refresh must not overwrite the result of this move.
    onMutate: () => queryClient.cancelQueries({ queryKey: tableKey(id) }),
    onSuccess: (next) => queryClient.setQueryData(tableKey(id), next),
    // The move may or may not have reached the server, so ask it what happened.
    onError: () => queryClient.invalidateQueries({ queryKey: tableKey(id) }),
  });

  const leave = useMutation({
    mutationFn: () => tablesApi.leave(player, id),
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: tableKey(id) });
      void queryClient.invalidateQueries({ queryKey: ["tables"] });
      router.push("/tables");
    },
  });

  const status = table.error instanceof ApiError ? table.error.status : null;
  const signedOut = status === 401;
  useEffect(() => {
    if (signedOut) savePlayer(null);
  }, [signedOut]);

  const moveError =
    move.error instanceof ApiError && move.error.status === 409
      ? "The table had already moved on, so that was not applied. It is up to date now."
      : move.error
        ? friendlyError(move.error)
        : leave.error
          ? friendlyError(leave.error)
          : null;

  if (table.data && status !== 404) {
    return (
      <TableRoom
        view={table.data}
        pending={move.isPending || leave.isPending}
        error={moveError}
        onAction={(action, to) => move.mutate({ move: { kind: "act", action, to }, view: table.data })}
        onDeal={() => move.mutate({ move: { kind: "deal" }, view: table.data })}
        onRebuy={() => move.mutate({ move: { kind: "rebuy" }, view: table.data })}
        onLeave={() => (table.data.you === null ? router.push("/tables") : leave.mutate())}
        onBack={() => move.mutate({ move: { kind: "back" }, view: table.data })}
        onKick={(seat) => move.mutate({ move: { kind: "kick", seat }, view: table.data })}
        onClose={() => move.mutate({ move: { kind: "close" }, view: table.data })}
      />
    );
  }
  if (table.error && !signedOut) {
    return (
      <div>
        <p className="error" role="alert">
          {status === 404
            ? "You are not seated at this table. The host may have removed you, or it no longer exists."
            : friendlyError(table.error)}
        </p>
        <div className="row mt-4">
          {status !== 404 && <button type="button" className="btn" onClick={() => void table.refetch()}>Try again</button>}
          <Link href="/tables" className="btn-secondary" style={{ textDecoration: "none" }}>Back to your tables</Link>
        </div>
      </div>
    );
  }
  return (
    <p className="muted" role="status">
      <span className="spinner" aria-hidden="true" />
      Opening the table. If the server was asleep, this can take up to a minute.
    </p>
  );
}

export default function TablePage() {
  const { id } = useParams<{ id: string }>();
  return (
    <PlayerGate>
      {(player) => <TableScreen key={`${player.id}-${id}`} player={player} id={id} />}
    </PlayerGate>
  );
}
