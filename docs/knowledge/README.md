# Knowledge articles

This folder holds the articles that the hand coach can search and cite. Each article explains one
rule, concept, strategy idea, solver, or app page in plain language. The coach quotes them with a
link, so every rule must match what the app actually does, and every number must come from
running the engine or be a definition.

## Layout

- `rules/`: how the game is played (blinds, minimum raises, short all-ins, side pots, showdown).
- `concepts/`: ideas used to think about a hand (equity, ranges, position, expected value).
- `strategy/`: short stacks, preflop play, value bets and bluffs, bet sizing.
- `solvers/`: what the solver code computes and what its numbers mean.
- `app/`: one page per screen of the app, with a link to the live page.
- `sources.json`: the manifest. It lists every file the index reads.
- `LICENSE.md`: the licence for the articles (CC BY 4.0).

The glossary is not in this folder. It lives in `web/content/glossary.json` and is listed in the
manifest too.

## Front matter

A Markdown article may start with front matter:

```
---
title: Short all-ins and reopening the betting
url: https://example.test/page   (optional)
---
```

- `title` is optional. Without it, the first `# ` heading is the title.
- `url` is optional, and articles should leave it out. Without it, "Read the full article" goes to
  this file on GitHub, at the section that matched. Set it only when that page shows this
  article's own text; a link to the tool an article describes does not show the article.

Use `## ` headings for sections. Each section should answer one question. Chunks are made from
these headings, so a clear heading helps the search find the right part.

## Writing rules

- Write in your own words. Do not copy from books or websites.
- Plain, short sentences. No bold text for emphasis.
- Length: 250 to 700 words per article.
- Rules must match `engine/src/pokerengine/game.py`, `table.py` and `docs/TABLES.md`.
- Every number must come from running the engine (for example `python -c` with
  `pokerengine.equity`) or be a definition. Mark a rounded value with "about".
- Play money only. Never give advice for real-money games.

## Adding an article

1. Create the Markdown file in the right folder.
2. Add its path to `sources.json`, for example
   `{"path": "docs/knowledge/rules/new-article.md", "kind": "markdown"}`.
3. Re-run the index build, as described in `api/README.md`:
   `python -m pokerapi.rag.build`. The build writes the bundled data that the API reads.
   CI runs the same build with `--check`, so an edit without a rebuild fails the check.
4. Check the word count and the web checks before you commit.
