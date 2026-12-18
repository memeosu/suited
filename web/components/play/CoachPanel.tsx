"use client";
import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  answerParts,
  coachErrorMessage,
  coachToolLabel,
  coachToolProgress,
  gameApi,
  sourceTarget,
  type CoachCitation,
  type CoachResponse,
  type Session,
} from "@/lib/game";
import { useSession } from "@/lib/session";
import CoachMark from "@/components/coach/CoachMark";

const SUGGESTIONS = [
  "Was my last decision good?",
  "How did my equity change on each street?",
  "What would you do differently?",
  "What are my habits this match?",
];
const MAX_QUESTION = 500;

interface Exchange {
  id: number;
  question: string;
  reply: CoachResponse;
}

const pretty = (value: unknown) => JSON.stringify(value, null, 2);

// The chat is kept for the browser tab, so opening a source or reloading does not lose it.
const chatKey = (session: Session | null | undefined, hand: number) =>
  session ? `coach-chat:${session.id}:${hand}` : null;

function loadChat(key: string | null): Exchange[] {
  if (!key || typeof window === "undefined") return [];
  try {
    const saved = JSON.parse(window.sessionStorage.getItem(key) ?? "[]");
    return Array.isArray(saved) ? (saved as Exchange[]) : [];
  } catch {
    return [];
  }
}

function saveChat(key: string | null, exchanges: Exchange[]) {
  if (!key) return;
  try {
    window.sessionStorage.setItem(key, JSON.stringify(exchanges));
  } catch {
    /* storage blocked or full: the chat lasts until the page is closed */
  }
}

/** Ask the hand coach about a finished hand, as a chat. Keyed by hand so it resets. */
export default function CoachPanel({ handNumber }: { handNumber: number }) {
  const session = useSession();
  const key = chatKey(session, handNumber);
  const [draft, setDraft] = useState("");
  const [exchanges, setExchanges] = useState<Exchange[]>(() => loadChat(key));
  const [loadedKey, setLoadedKey] = useState(key);
  // The source the reader opened, as "<exchange id>:<ref>", shown expanded under that answer.
  const [openSource, setOpenSource] = useState<string | null>(null);
  const latest = useRef<HTMLLIElement | null>(null);
  const pending = useRef<HTMLDivElement | null>(null);
  // What the coach is doing and the answer text so far, while a question is being answered.
  const [live, setLive] = useState({ status: "", text: "" });

  // The session is read from storage after the first render: load its chat once it is known.
  if (key !== loadedKey) {
    setLoadedKey(key);
    setExchanges(loadChat(key));
  }

  const ask = useMutation({
    // Questions are never retried automatically: each one may be a paid model call.
    mutationFn: ({ question }: { question: string }) => {
      setLive({ status: "Thinking about your question", text: "" });
      return gameApi.coachStream(session!, handNumber, question, (event) =>
        setLive((prev) => {
          if (event.type === "tool") return { ...prev, status: coachToolProgress(event.name) };
          if (event.type === "reset") return { ...prev, text: "" };
          return { status: "Writing the answer", text: prev.text + event.delta };
        }),
      );
    },
    onSettled: () => setLive({ status: "", text: "" }),
    onSuccess: (reply, { question }) => {
      setExchanges((prev) => {
        const next = [...prev, { id: prev.length, question, reply }];
        saveChat(key, next);
        return next;
      });
      setDraft("");
    },
  });

  const busy = ask.isPending;
  const asked = new Set(exchanges.map((e) => e.question));
  const suggestions = SUGGESTIONS.filter((q) => !asked.has(q));

  // Bring the newest answer (or the "working" bubble) into view, starting at its top.
  useEffect(() => {
    latest.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [exchanges.length]);
  useEffect(() => {
    if (busy) pending.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [busy]);

  const send = (question: string) => {
    const text = question.trim();
    if (!text || !session || busy) return;
    // Shown in the box, so a failed question can be sent again without retyping it.
    setDraft(text);
    ask.mutate({ question: text });
  };

  const toggleSource = (exchangeId: number, ref: string) => {
    const id = `${exchangeId}:${ref}`;
    const opening = openSource !== id;
    setOpenSource(opening ? id : null);
    if (opening) {
      // After the list item expands, make sure it is on screen.
      requestAnimationFrame(() =>
        document.getElementById(`src-${id}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" }),
      );
    }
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
          {exchanges.map((e, index) => (
            <li
              key={e.id}
              className="chat-turn"
              ref={index === exchanges.length - 1 ? latest : undefined}
              style={{ scrollMarginTop: "5rem" }}
            >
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
                        <button
                          type="button"
                          className="cite-link"
                          aria-expanded={openSource === `${e.id}:${part.source.ref}`}
                          aria-controls={`src-${e.id}:${part.source.ref}`}
                          aria-label={`Show source ${part.number}: ${part.source.title}, ${part.source.section}`}
                          onClick={() => toggleSource(e.id, part.source.ref)}
                        >
                          {part.number}
                        </button>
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
                    {e.reply.citations.map((source) => {
                      const id = `${e.id}:${source.ref}`;
                      const open = openSource === id;
                      return (
                        <li key={source.ref} id={`src-${id}`} className={open ? "is-open" : undefined}>
                          <button
                            type="button"
                            className="source-toggle"
                            aria-expanded={open}
                            onClick={() => toggleSource(e.id, source.ref)}
                          >
                            {source.title}
                          </button>
                          <span className="caption">{source.section}</span>
                          <span className="caption snippet">{source.snippet}</span>
                          {open && (
                            <SourceLink source={source} className="source-open">
                              Read the full article
                            </SourceLink>
                          )}
                        </li>
                      );
                    })}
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

      {busy && ask.variables && (
        <div className="chat-turn">
          <p className="bubble me">
            <span className="sr-only">You asked: </span>
            {ask.variables.question}
          </p>
          <div className="bubble coach" ref={pending}>
            <p className="thinking-line" role="status">
              <span className="spinner" aria-hidden="true" />
              {live.status || "Thinking about your question"}
            </p>
            {live.text ? (
              <p className="whitespace-pre-line" aria-live="off">
                {/* Source markers become links once the answer is checked. */}
                {live.text.replace(/\s*\[S\d+\]/g, "")}
                <span className="caret" aria-hidden="true" />
              </p>
            ) : (
              <p className="caption m-0">Hard questions can take up to a minute.</p>
            )}
          </div>
        </div>
      )}
      {ask.error && !busy && (
        <div className="error flex flex-wrap items-center gap-2" role="alert">
          <span>{coachErrorMessage(ask.error)}</span>
          {ask.variables && (
            <button type="button" className="chip" onClick={() => send(ask.variables!.question)}>
              Try again
            </button>
          )}
        </div>
      )}

      {suggestions.length > 0 && (
      <div className="presets" role="group" aria-label="Suggested questions">
        {suggestions.map((q) => (
          <button key={q} type="button" className="chip" disabled={busy} onClick={() => send(q)}>
            {q}
          </button>
        ))}
      </div>
      )}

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
        never sees the computer&rsquo;s cards.{" "}
        <a href="/coach" target="_blank" rel="noopener">
          How it works
        </a>
      </p>
    </section>
  );
}

/**
 * A link to a cited passage. It always opens in a new tab, so the chat stays where it is; a page
 * of this site keeps the current origin.
 */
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
  const href = target.kind === "internal" ? target.path : target.href;
  return (
    <a
      href={href}
      target="_blank"
      rel={target.kind === "internal" ? "noopener" : "noopener noreferrer"}
      className={className}
      aria-label={label ? `${label} (opens in a new tab)` : undefined}
    >
      {children}
      <span aria-hidden="true"> ↗</span>
      <span className="sr-only"> (opens in a new tab)</span>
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
