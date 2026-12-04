"use client";
import Link from "next/link";
import { useMutation } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import {
  answerParts,
  coachErrorMessage,
  coachToolLabel,
  gameApi,
  sourceTarget,
  type CoachCitation,
  type CoachResponse,
} from "@/lib/game";
import { useSession } from "@/lib/session";

const SUGGESTIONS = [
  "Was my last decision good?",
  "How did my equity change on each street?",
  "What would you do differently?",
];
const MAX_QUESTION = 500;

interface Exchange {
  id: number;
  question: string;
  reply: CoachResponse;
}

const pretty = (value: unknown) => JSON.stringify(value, null, 2);

/** Ask the hand coach about a finished hand. Collapsed until asked for; keyed by hand so it resets. */
export default function CoachPanel({ handNumber }: { handNumber: number }) {
  const session = useSession();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [exchanges, setExchanges] = useState<Exchange[]>([]);

  const ask = useMutation({
    // Questions are never retried automatically: each one may be a paid model call.
    mutationFn: ({ question }: { question: string }) => gameApi.coach(session!, handNumber, question),
    onSuccess: (reply, { question }) => {
      setExchanges((prev) => [...prev, { id: prev.length, question, reply }]);
      setDraft("");
    },
  });

  const busy = ask.isPending;

  const send = (question: string) => {
    const text = question.trim();
    if (!text || !session || busy) return;
    // Shown in the box, so a failed question can be sent again without retyping it.
    setDraft(text);
    ask.mutate({ question: text });
  };

  return (
    <div className="mt-5">
      <div className="flex justify-center">
        <button type="button" className="btn-secondary" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide coach" : "Ask the coach"}
        </button>
      </div>

      {open && (
        <section aria-labelledby="coach-title" className="surface mt-4">
          <h2 id="coach-title">Hand coach</h2>
          <p className="text-ink-2 mt-2 text-sm">Ask about this finished hand.</p>

          <div className="mt-4 flex flex-wrap gap-2" role="group" aria-label="Suggested questions">
            {SUGGESTIONS.map((q) => (
              <button
                key={q}
                type="button"
                className="chip disabled:cursor-not-allowed disabled:opacity-50"
                disabled={busy}
                onClick={() => send(q)}
              >
                {q}
              </button>
            ))}
          </div>

          <form
            className="mt-4 flex items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              send(draft);
            }}
          >
            <label htmlFor="coach-question" className="sr-only">Your question</label>
            <input
              id="coach-question"
              type="text"
              className="min-w-0 flex-1"
              maxLength={MAX_QUESTION}
              autoComplete="off"
              enterKeyHint="send"
              placeholder="Ask about this hand"
              value={draft}
              // Read-only rather than disabled while waiting, so focus stays in the box after Enter.
              readOnly={busy}
              aria-busy={busy}
              onChange={(e) => setDraft(e.target.value)}
            />
            <button type="submit" className="btn shrink-0" disabled={busy || draft.trim() === ""}>
              Ask
            </button>
          </form>

          {busy && (
            <p className="muted mt-3" role="status">
              <span className="spinner" aria-hidden="true" />
              The coach is working out the numbers.
            </p>
          )}
          {ask.error && <p className="error" role="alert">{coachErrorMessage(ask.error)}</p>}

          {exchanges.length > 0 && (
            <ol aria-live="polite" aria-label="Conversation" className="mt-5 flex list-none flex-col gap-5 p-0">
              {exchanges.map((e) => (
                <li key={e.id} className="flex min-w-0 flex-col gap-3">
                  <p className="ms-auto m-0 max-w-[85%] break-words rounded-xl bg-surface-2 px-3 py-2 text-sm">
                    <span className="sr-only">You asked: </span>
                    {e.question}
                  </p>
                  <div className="min-w-0 text-sm">
                    <p className="m-0 break-words whitespace-pre-line leading-relaxed">
                      <span className="sr-only">Coach: </span>
                      {answerParts(e.reply.answer, e.reply.citations).map((part, i) =>
                        part.kind === "text" ? (
                          part.text
                        ) : (
                          <sup key={i} className="cite">
                            <SourceLink
                              source={part.source}
                              className="cite-link"
                              label={`Source ${part.number}: ${part.source.title}, ${part.source.section}`}
                            >
                              {part.number}
                            </SourceLink>
                          </sup>
                        ),
                      )}
                    </p>
                    {e.reply.unverified_numbers.length > 0 && (
                      <p className="caption mt-2 mb-0 break-words">
                        Not checked against the engine: {e.reply.unverified_numbers.join(", ")}
                      </p>
                    )}
                    {e.reply.citations.length > 0 && (
                      <div className="mt-3 min-w-0">
                        <p className="caption m-0">Sources</p>
                        <ol className="mt-1 mb-0 ps-5 flex min-w-0 list-decimal flex-col gap-2">
                          {e.reply.citations.map((source) => (
                            <li key={source.ref} className="min-w-0 break-words">
                              <SourceLink source={source}>
                                {source.title} &mdash; {source.section}
                              </SourceLink>
                              <p className="caption m-0 truncate">{source.snippet}</p>
                            </li>
                          ))}
                        </ol>
                      </div>
                    )}
                  </div>
                  {e.reply.tool_calls.length > 0 && (
                    <details className="min-w-0">
                      <summary>Numbers from the engine</summary>
                      <ul className="m-0 flex list-none flex-col gap-4 p-0">
                        {e.reply.tool_calls.map((call, i) => {
                          const name = coachToolLabel(call.name);
                          return (
                            <li key={i} className="min-w-0 text-sm">
                              <div className="flex flex-wrap items-center gap-2">
                                <b>{name}</b>
                                {call.is_error && <span className="tag">Error</span>}
                              </div>
                              <ToolBlock label="Input" name={name} value={call.input} />
                              <ToolBlock label="Output" name={name} value={call.output} />
                            </li>
                          );
                        })}
                      </ul>
                    </details>
                  )}
                </li>
              ))}
            </ol>
          )}

          <p className="caption mt-5">
            The coach is a language model. It uses the app&rsquo;s own equity engine for its numbers and never sees the
            computer&rsquo;s cards.
          </p>
        </section>
      )}
    </div>
  );
}

/** A link to a cited passage. Pages of this site stay in the tab; other sites open in a new one. */
function SourceLink({
  source,
  className,
  label,
  children,
}: {
  source: CoachCitation;
  className?: string;
  label?: string;
  children: ReactNode;
}) {
  const target = sourceTarget(source.url);
  if (!target) return <span className={className}>{children}</span>;
  if (target.kind === "internal") {
    return (
      <Link href={target.path} className={className} aria-label={label}>
        {children}
      </Link>
    );
  }
  return (
    <a href={target.href} target="_blank" rel="noopener noreferrer" className={className} aria-label={label}>
      {children}
    </a>
  );
}

function ToolBlock({ label, name, value }: { label: string; name: string; value: unknown }) {
  return (
    <div className="mt-1 min-w-0">
      <p className="caption m-0">{label}</p>
      {/* Focusable so keyboard users can scroll a long block. */}
      <pre
        tabIndex={0}
        aria-label={`${label} for ${name}`}
        className="num m-0 max-h-40 overflow-auto rounded-lg bg-surface-2 p-2 text-xs leading-snug"
      >
        {pretty(value)}
      </pre>
    </div>
  );
}
