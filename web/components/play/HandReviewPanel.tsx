"use client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { PlayingCard } from "@/components/Card";
import { friendlyError } from "@/lib/api";
import { describeDecision, gameApi, percent } from "@/lib/game";
import { useSession } from "@/lib/session";

/** Equity and call prices for a finished hand. Fetched only when asked for. */
export default function HandReviewPanel({ handNumber }: { handNumber: number }) {
  const session = useSession();
  const [open, setOpen] = useState(false);
  const review = useQuery({
    queryKey: ["review", session?.id, handNumber],
    queryFn: () => gameApi.review(session!, handNumber),
    enabled: open && !!session,
    // A finished hand never changes.
    staleTime: Infinity,
  });

  return (
    <div className="mt-5">
      <div className="flex justify-center">
        <button type="button" className="btn-secondary" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide review" : "Review this hand"}
        </button>
      </div>

      {open && (
        <section aria-labelledby="review-title" className="surface mt-4">
          <h2 id="review-title">Hand review</h2>
          {review.data ? (
            <>
              <p className="text-ink-2 mt-2 text-sm">
                Your equity is your average share of the pot if the rest were dealt many times against a
                hand you cannot see. The computer&rsquo;s real cards are not used, even if they were shown.
              </p>
              <div className="mt-4 flex items-center gap-1.5">
                <span className="mr-1.5 font-semibold">Your cards</span>
                {review.data.hole.map((c) => (
                  <PlayingCard key={c} card={c} size="sm" />
                ))}
              </div>
              <ol className="mt-4 flex list-none flex-col gap-5 p-0">
                {review.data.stages.map((stage) => (
                  <li key={stage.street} className="flex flex-col gap-2">
                    <h3 className="capitalize">{stage.street}</h3>
                    {stage.board.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {stage.board.map((c) => (
                          <PlayingCard key={c} card={c} size="sm" />
                        ))}
                      </div>
                    )}
                    <dl className="num m-0 grid grid-cols-2 gap-3">
                      <div>
                        <dt className="text-ink-2 text-sm">Against any two cards</dt>
                        <dd className="m-0 text-xl font-semibold">{percent(stage.equity_any)}</dd>
                      </div>
                      <div>
                        <dt className="text-ink-2 text-sm">Against strong hands</dt>
                        <dd className="m-0 text-xl font-semibold">{percent(stage.equity_strong)}</dd>
                      </div>
                    </dl>
                    {stage.decisions.map((d, i) => {
                      const text = describeDecision(d);
                      return (
                        <div key={i} className="text-sm">
                          <b>{text.did}</b> {text.price ?? "There was no bet to call."}
                        </div>
                      );
                    })}
                  </li>
                ))}
              </ol>
              <p className="caption mt-5">
                &ldquo;Strong hands&rdquo; is a fixed set, about {Math.round(review.data.strong_range_percent)}% of
                starting hands ({review.data.strong_range}). It does not change with the betting. Breaking even
                ignores later bets and the chance to raise, so this cannot tell you the best move.
              </p>
            </>
          ) : review.error ? (
            <div className="mt-3">
              <p className="error" role="alert">{friendlyError(review.error)}</p>
              <button type="button" className="btn-secondary mt-3" onClick={() => void review.refetch()}>
                Try again
              </button>
            </div>
          ) : (
            <p className="muted mt-3" role="status">
              <span className="spinner" aria-hidden="true" />
              Working out the numbers.
            </p>
          )}
        </section>
      )}
    </div>
  );
}
