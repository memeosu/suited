"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import NewGame from "@/components/play/NewGame";
import PokerTable from "@/components/play/PokerTable";
import SubNav, { PLAY_TABS } from "@/components/SubNav";
import { ApiError, friendlyError } from "@/lib/api";
import { gameApi, type ActionName, type GameView, type StyleName } from "@/lib/game";
import { saveSession, useSession } from "@/lib/session";

type Move =
  | { kind: "act"; action: ActionName; to?: number }
  | { kind: "deal" };

const gameKey = (id: string) => ["game", id] as const;

export default function PlayPage() {
  const session = useSession();
  const queryClient = useQueryClient();

  const game = useQuery({
    queryKey: gameKey(session?.id ?? ""),
    queryFn: () => gameApi.get(session!),
    enabled: !!session,
  });

  const create = useMutation({
    mutationFn: (style: StyleName) => gameApi.create(style),
    onSuccess: ({ token, game }) => {
      queryClient.setQueryData(gameKey(game.id), game);
      saveSession({ id: game.id, token });
    },
  });

  const move = useMutation({
    mutationFn: ({ move, view }: { move: Move; view: GameView }) =>
      move.kind === "deal"
        ? gameApi.nextHand(session!, view.hand_number)
        : gameApi.act(session!, {
            // The server rejects these if the game has moved on, so a double click or a
            // second tab cannot act twice.
            hand_number: view.hand_number,
            sequence: view.sequence,
            action: move.action,
            to: move.to ?? null,
          }),
    // An older refresh must not overwrite the result of this move.
    onMutate: ({ view }) => queryClient.cancelQueries({ queryKey: gameKey(view.id) }),
    onSuccess: (next) => queryClient.setQueryData(gameKey(next.id), next),
    // The move may or may not have reached the server, so ask it what happened.
    onError: (_error, { view }) => queryClient.invalidateQueries({ queryKey: gameKey(view.id) }),
  });

  const leave = () => {
    create.reset();
    move.reset();
    saveSession(null);
  };

  const missing = game.error instanceof ApiError && game.error.status === 404;
  const moveError =
    move.error instanceof ApiError && move.error.status === 409
      ? "The game had already moved on, so that action was not applied. The table is up to date now."
      : move.error
        ? friendlyError(move.error)
        : null;

  return (
    <>
      {session ? (
        // During a game the table needs the room, especially on a phone.
        <h1 className="sr-only">Play a hand</h1>
      ) : (
        <>
          <SubNav label="Who to play" tabs={PLAY_TABS} current="/play" />
          <header className="page-head">
            <h1>Play a hand</h1>
            <p className="lead">
              Texas Hold&rsquo;em against the computer. Play chips only: they cannot be bought, cashed out or
              swapped for anything.
            </p>
          </header>
        </>
      )}

      {session === undefined ? (
        <p className="muted" role="status">Loading&hellip;</p>
      ) : session === null ? (
        <NewGame
          pending={create.isPending}
          error={create.error ? friendlyError(create.error) : null}
          onStart={(style) => create.mutate(style)}
        />
      ) : game.data && !missing ? (
        <PokerTable
          game={game.data}
          pending={move.isPending}
          error={moveError}
          onAction={(action, to) => move.mutate({ move: { kind: "act", action, to }, view: game.data })}
          onDeal={() => move.mutate({ move: { kind: "deal" }, view: game.data })}
          onLeave={leave}
        />
      ) : game.error ? (
        <div>
          <p className="error" role="alert">
            {missing ? "This saved game is no longer on the server." : friendlyError(game.error)}
          </p>
          <div className="row mt-4">
            {!missing && (
              <button type="button" className="btn" onClick={() => void game.refetch()}>Try again</button>
            )}
            <button type="button" className="btn-secondary" onClick={leave}>Start a new game</button>
          </div>
        </div>
      ) : (
        <p className="muted" role="status">
          <span className="spinner" aria-hidden="true" />
          Opening your game. If the server was asleep, this can take up to a minute.
        </p>
      )}
    </>
  );
}
