"use client";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import Icon from "@/components/Icon";
import { friendlyError } from "@/lib/api";
import { searchDocs, type DocHit } from "@/lib/docs";
import { sourceTarget } from "@/lib/game";

const TRY = ["short all-in", "pot odds", "side pots", "minimum raise", "push or fold"];

/** Search the articles the coach cites, with the same hybrid search it uses. No model is called. */
export default function SourceSearch() {
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState("");
  const results = useQuery({
    queryKey: ["docs-search", query],
    queryFn: () => searchDocs(query),
    enabled: query !== "",
    staleTime: Infinity,
  });

  const run = (q: string) => {
    const text = q.trim();
    if (!text) return;
    setDraft(text);
    setQuery(text);
  };

  return (
    <div className="source-search">
      <form
        className="search-field"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          run(draft);
        }}
      >
        <span className="text-ink-3"><Icon name="search" /></span>
        <label htmlFor="source-q" className="sr-only">Search the coach&rsquo;s sources</label>
        <input
          id="source-q"
          type="text"
          maxLength={200}
          autoComplete="off"
          enterKeyHint="search"
          placeholder="Search rules and strategy"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <button type="submit" className="btn" disabled={draft.trim() === ""}>Search</button>
      </form>
      <div className="presets mt-3" role="group" aria-label="Try a search">
        {TRY.map((q) => (
          <button key={q} type="button" className="chip" aria-pressed={query === q} onClick={() => run(q)}>
            {q}
          </button>
        ))}
      </div>

      <div aria-live="polite">
        {results.isFetching && (
          <p className="muted mt-4" role="status"><span className="spinner" aria-hidden="true" />Searching</p>
        )}
        {results.error && <p className="error" role="alert">{friendlyError(results.error)}</p>}
        {results.data && !results.isFetching && (
          results.data.length === 0 ? (
            <p className="muted mt-4">Nothing matched. Try a rule or a term, such as &ldquo;check-raise&rdquo;.</p>
          ) : (
            <ol className="hits" aria-label={`Passages for “${query}”`}>
              {results.data.map((hit, i) => <Hit key={hit.chunk_id} hit={hit} rank={i + 1} />)}
            </ol>
          )
        )}
      </div>
    </div>
  );
}

function Hit({ hit, rank }: { hit: DocHit; rank: number }) {
  const target = sourceTarget(hit.url);
  const title = (
    <>
      {hit.title}
      {target?.kind === "external" && <span className="sr-only"> (opens in a new tab)</span>}
    </>
  );
  const ranks = [
    hit.bm25_rank ? `word match #${hit.bm25_rank}` : null,
    hit.vector_rank ? `meaning match #${hit.vector_rank}` : null,
  ].filter(Boolean);
  return (
    <li className="hit">
      <span className="hit-rank num" aria-hidden="true">{rank}</span>
      <div className="min-w-0">
        <p className="hit-title">
          {!target ? (
            <b>{title}</b>
          ) : target.kind === "internal" ? (
            <Link href={target.path}>{title}</Link>
          ) : (
            <a href={target.href} target="_blank" rel="noopener noreferrer">{title}</a>
          )}
          <span className="caption"> &middot; {hit.section}</span>
        </p>
        <p className="hit-snippet">{hit.snippet}</p>
        {ranks.length > 0 && <p className="caption m-0">{ranks.join(" · ")}</p>}
      </div>
    </li>
  );
}
