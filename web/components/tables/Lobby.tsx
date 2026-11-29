"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ApiError, friendlyError } from "@/lib/api";
import { savePlayer } from "@/lib/player";
import { useTelegramStartParam } from "@/lib/telegram";
import { extractInviteCode, tablesApi, type Player } from "@/lib/tables";

const tablesKey = ["tables"] as const;

function joinErrorText(error: unknown): string {
  if (error instanceof ApiError && error.status === 403) return "The host removed you from this table, so you cannot rejoin it.";
  if (error instanceof ApiError && error.status === 409) {
    return /closed/.test(error.message) ? "The host closed this table." : "The table is full.";
  }
  return friendlyError(error);
}

function JoinPreview({ player, code, onDone }: { player: Player; code: string; onDone: () => void }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const preview = useQuery({
    queryKey: ["preview", code],
    queryFn: () => tablesApi.preview(player, code),
    retry: false,
  });
  const join = useMutation({
    mutationFn: () => tablesApi.join(player, code),
    onSuccess: (table) => {
      queryClient.setQueryData(["table", table.id], table);
      void queryClient.invalidateQueries({ queryKey: tablesKey });
      router.push(`/tables/${encodeURIComponent(table.id)}`);
    },
  });

  if (preview.isPending) {
    return <p className="muted" role="status"><span className="spinner" aria-hidden="true" />Looking for the table&hellip;</p>;
  }
  if (preview.error) {
    const missing = preview.error instanceof ApiError && preview.error.status === 404;
    return (
      <section className="surface" aria-label="Invite">
        <p className="error m-0" role="alert">
          {missing ? "No table has that invite code. Check the link or code and try again." : friendlyError(preview.error)}
        </p>
        <button type="button" className="link-btn mt-3" onClick={onDone}>Back</button>
      </section>
    );
  }
  const seated = preview.data.seats.filter((s): s is string => s !== null);
  const full = seated.length >= preview.data.seats.length;
  return (
    <section className="surface" aria-labelledby="invite-title">
      <h2 id="invite-title">You are invited to {preview.data.name}</h2>
      <p className="muted mt-2">
        {seated.length === 0 ? "Nobody is seated yet." : <>Seated now: {seated.join(", ")}.</>} {seated.length} of{" "}
        {preview.data.seats.length} seats taken. You start with free play chips.
      </p>
      <div className="row mt-3">
        <button type="button" className="btn large" disabled={join.isPending || full} onClick={() => join.mutate()}>
          {join.isPending && <span className="spinner" aria-hidden="true" />}
          Take a seat
        </button>
        <button type="button" className="btn-secondary" onClick={onDone}>Not now</button>
      </div>
      {full && <p className="caption mt-2">This table is full.</p>}
      {join.error && (
        <p className="error" role="alert">
          {joinErrorText(join.error)}
        </p>
      )}
    </section>
  );
}

export default function Lobby({ player }: { player: Player }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const params = useSearchParams();
  const startParam = useTelegramStartParam();
  const [typed, setTyped] = useState("");
  const [lookup, setLookup] = useState<string | null>(null);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [tableName, setTableName] = useState("");

  const mine = useQuery({ queryKey: tablesKey, queryFn: () => tablesApi.mine(player) });

  // A rejected token (for example after the server was reset) means we must sign in again.
  const signedOut = mine.error instanceof ApiError && mine.error.status === 401;
  useEffect(() => {
    if (signedOut) savePlayer(null);
  }, [signedOut]);

  const create = useMutation({
    mutationFn: () => tablesApi.create(player, tableName),
    onSuccess: (table) => {
      queryClient.setQueryData(["table", table.id], table);
      void queryClient.invalidateQueries({ queryKey: tablesKey });
      router.push(`/tables/${encodeURIComponent(table.id)}`);
    },
  });

  const invite = lookup ?? extractInviteCode(params.get("join") ?? "") ?? startParam;
  const alreadyIn = !!invite && !lookup && !!mine.data?.some((t) => t.code === invite);
  const showInvite = !!invite && invite !== dismissed && !alreadyIn && !mine.isPending;
  const typedCode = extractInviteCode(typed);

  return (
    <div className="flex flex-col gap-10">
      <p className="muted m-0">
        Playing as <b className="text-ink">{player.name}</b>.{" "}
        <button type="button" className="link-btn" onClick={() => savePlayer(null)}>Change name</button>
      </p>

      {showInvite && (
        <JoinPreview
          player={player}
          code={invite}
          onDone={() => {
            setLookup(null);
            setDismissed(invite);
          }}
        />
      )}

      <section aria-labelledby="create-title">
        <h2 id="create-title">Start a table</h2>
        <p className="muted mt-2">Up to four people. You get an invite link to send to friends.</p>
        <form
          className="mt-3 flex max-w-md flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (!create.isPending) create.mutate();
          }}
        >
          <label htmlFor="table-name">Table name (optional)</label>
          <input
            id="table-name"
            type="text"
            maxLength={40}
            placeholder="Friday night"
            value={tableName}
            onChange={(e) => setTableName(e.target.value)}
          />
          <div>
            <button type="submit" className="btn large" disabled={create.isPending}>
              {create.isPending && <span className="spinner" aria-hidden="true" />}
              Create table
            </button>
          </div>
        </form>
        {create.error && <p className="error" role="alert">{friendlyError(create.error)}</p>}
      </section>

      <section aria-labelledby="mine-title">
        <h2 id="mine-title">Your tables</h2>
        {mine.isPending ? (
          <p className="muted mt-2" role="status">Loading&hellip;</p>
        ) : mine.error && !signedOut ? (
          <p className="error" role="alert">{friendlyError(mine.error)}</p>
        ) : mine.data && mine.data.length > 0 ? (
          <ul className="mt-3 flex list-none flex-col gap-2 p-0">
            {mine.data.map((t) => (
              <li key={t.id}>
                <Link href={`/tables/${encodeURIComponent(t.id)}`} className="seat-box flex flex-wrap items-center justify-between gap-2 no-underline">
                  <b>{t.name}</b>
                  <span className="caption">{t.players} of 4 players &middot; code {t.code}</span>
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted mt-2">You are not seated at any table yet.</p>
        )}
      </section>

      <section aria-labelledby="join-title">
        <h2 id="join-title">Join with a code</h2>
        <form
          className="mt-3 flex max-w-md flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (typedCode) {
              setDismissed(null);
              setLookup(typedCode);
            }
          }}
        >
          <label htmlFor="join-code">Invite code or link</label>
          <input id="join-code" type="text" autoComplete="off" autoCapitalize="off" value={typed} onChange={(e) => setTyped(e.target.value)} />
          <div>
            <button type="submit" className="btn-secondary" disabled={!typedCode}>Find table</button>
          </div>
        </form>
      </section>
    </div>
  );
}
