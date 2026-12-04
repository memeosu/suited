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
import CoachMark from "@/components/coach/CoachMark";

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

/** Ask the hand coach about a finished hand, as a chat. Keyed by hand so it resets. */
export default function CoachPanel({ handNumber }: { handNumber: number }) {
  const session = useSession();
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
    <section aria-labelledby="coach-title" className="coach-panel">
      <div className="chat-head">
        <CoachMark />
        <span>
          <h2 id="coach-title">Hand coach</h2>
          <span className="caption">Ask about hand {handNumber}. It works the odds out with the engine.</span>
        </span>
      </div>

      {exchanges.length > 0 && (
        <ol aria-live="polite" aria-label="Conversation" className="chat">
          {exchanges.map((e) => (
            <li key={e.id} className="chat-turn">
              <p className="bubble me">
                <span className="sr-only">You asked: </span>
                {e.question}
              </p>
              <div className="bubble coach">
                <p className="whitespace-pre-line">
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
                  <p className="caption mb-0 break-words">
                    Not checked against the engine: {e.reply.unverified_numbers.join(", ")}
                  </p>
                )}
                {e.reply.citations.length > 0 && (
                  <ol className="sources" aria-label="Sources">
                    {e.reply.citations.map((source) => (
                      <li key={source.ref}>
                        <SourceLink source={source}>{source.title}</SourceLink>
                        <span className="caption">{source.section}</span>
                        <span className="caption snippet">{source.snippet}</span>
                      </li>
                    ))}
                  </ol>
                )}
                {e.reply.tool_calls.length > 0 && (
                  <details className="engine-calls">
                    <summary>Numbers from the engine ({e.reply.tool_calls.length})</summary>
                    <ul>
                      {e.reply.tool_calls.map((call, i) => {
                        const name = coachToolLabel(call.name);
                        return (
                          <li key={i}>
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
              </div>
            </li>
          ))}
        </ol>
      )}

      {busy && (
        <p className="bubble coach thinking" role="status">
          <span className="spinner" aria-hidden="true" />
          Working out the numbers
        </p>
      )}
      {ask.error && <p className="error" role="alert">{coachErrorMessage(ask.error)}</p>}

      <div className="presets" role="group" aria-label="Suggested questions">
        {SUGGESTIONS.map((q) => (
          <button key={q} type="button" className="chip" disabled={busy} onClick={() => send(q)}>
            {q}
          </button>
        ))}
      </div>

      <form
        className="search-field"
        onSubmit={(e) => {
          e.preventDefault();
          send(draft);
        }}
      >
        <label htmlFor="coach-question" className="sr-only">Your question</label>
        <input
          id="coach-question"
          type="text"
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
        <button type="submit" className="btn" disabled={busy || draft.trim() === ""}>
          Ask
        </button>
      </form>

      <p className="caption mb-0">
        The coach is a language model and can be wrong. Its numbers come from the app&rsquo;s equity engine, and it
        never sees the computer&rsquo;s cards. <Link href="/coach">How it works</Link>
      </p>
    </section>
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
