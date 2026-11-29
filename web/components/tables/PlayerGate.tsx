"use client";
import { useMutation } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { friendlyError } from "@/lib/api";
import { savePlayer, usePlayer } from "@/lib/player";
import { telegramInitData, useInTelegram, useWaitingForTelegram } from "@/lib/telegram";
import { tablesApi, type Player } from "@/lib/tables";

const MAX_NAME = 24;

/** Shows the page once we know who you are: Telegram signs you in, otherwise you pick a name. */
export default function PlayerGate({ children }: { children: (player: Player) => ReactNode }) {
  const player = usePlayer();
  const inTelegram = useInTelegram();
  const waiting = useWaitingForTelegram();
  const [name, setName] = useState("");

  const telegram = useMutation({
    mutationFn: () => tablesApi.telegram(telegramInitData()),
    onSuccess: savePlayer,
  });
  const guest = useMutation({
    mutationFn: (n: string) => tablesApi.guest(n),
    onSuccess: savePlayer,
  });

  const signInWithTelegram = telegram.mutate;
  const attempted = telegram.isPending || telegram.isError || telegram.isSuccess;
  useEffect(() => {
    if (player === null && inTelegram && !attempted) signInWithTelegram();
  }, [player, inTelegram, attempted, signInWithTelegram]);

  if (player === undefined) return <p className="muted" role="status">Loading&hellip;</p>;
  if (player) return <>{children(player)}</>;

  if ((inTelegram && !telegram.isError) || waiting) {
    return (
      <p className="muted" role="status">
        <span className="spinner" aria-hidden="true" />
        Signing you in with Telegram&hellip;
      </p>
    );
  }

  const trimmed = name.trim();
  return (
    <section aria-labelledby="name-title" className="max-w-md">
      <h2 id="name-title">Pick a name</h2>
      <p className="muted mt-2">
        Your friends see this name at the table. No account or email is needed, and the chips are free play money.
      </p>
      {telegram.isError && (
        <p className="error" role="alert">Telegram sign-in did not work: {friendlyError(telegram.error)} You can still play with a name.</p>
      )}
      <form
        className="mt-4 flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (trimmed && !guest.isPending) guest.mutate(trimmed);
        }}
      >
        <label htmlFor="player-name">Your name</label>
        <input
          id="player-name"
          type="text"
          autoComplete="nickname"
          maxLength={MAX_NAME}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <div>
          <button type="submit" className="btn large" disabled={!trimmed || guest.isPending}>
            {guest.isPending && <span className="spinner" aria-hidden="true" />}
            Continue
          </button>
        </div>
        {guest.isPending && <p className="caption" role="status">If the server was asleep, this can take up to a minute.</p>}
        {guest.error && <p className="error" role="alert">{friendlyError(guest.error)}</p>}
      </form>
    </section>
  );
}
