Retrieval figures come from the offline eval (93 questions since 2026-12-19, 91 from 2026-12-18, 84 before; no model calls). Coach figures come from one live run of
`deepseek-flash` with thinking on at high effort, on the 40 `concept_question` items only. The full 240-item run was
left out to save credit. With 40 items, one item moves a rate by 2.5 points. There are two coach runs: v3
(prompt 81ed7952) and v3b (prompt 0c05365a). v3b adds one rule to the document-search paragraph: a cited sentence
says only what its source says, and numbers from the hand or other tools go in their own sentences without a ref.
A third run, v3c, keeps the v3b prompt and changes the code (coach `a179403`): the verifier checks each citation
against its passage, each passage comes with the next piece of its section, an empty reply is retried, the hand
context says who acts first, and search uses the glossary's other names with keyword matches counted double.

- **Retrieval before the changes (results file `retrieval-2026-12-04.json`).** Hybrid recall@5 was 90.5%, against 88.1%
  for BM25 alone and 72.6% for vectors alone. At k = 1, BM25 was ahead (56.0% against 50.0%): the static embedding
  model is small, and exact poker terms are matched better by words than by vectors. Glossary questions that describe
  a term without naming it reached only 63.6% recall@5, and fusion could bury a hit only BM25 found (rq-080: BM25's
  first result, outside the vector top 20).
- **Retrieval after the changes (`retrieval-2026-12-04b.json`).** Adding common other names to the
  glossary entries and counting the BM25 rank double in the fusion raised hybrid recall@5 to 94.0% and recall@1 to
  56.0%; glossary recall@5 rose from 63.6% to 81.8%, all of it from the other names. Treat the glossary gain as
  optimistic: the other names were written after some of the misses had been seen, so it is not a held-out measure.
  The BM25 weight gains one question at k = 5 and loses one (rq-072). The labels were not changed. A larger
  retrieval-tuned static model (about 129 MB) was not tried, to keep the repository small.
- **The slide back to 90.1%, and the fix (the tables above, `retrieval-2026-12-19.json`).** Re-running the eval at every
  commit since 2026-12-04 showed three steps down, all from changes to the documents and none to the search code:
  removing the Poker AI page (94.0% to 92.9%, rq-048), the app redesign's page text (91.7%, rq-040), and seven new
  coach articles with seven new questions (90.1%, losing rq-009, rq-033 and rq-075 while the new questions all hit).
  More chunks that share a question's words push the labelled one below fifth, and they shift BM25's word weights for
  every query. Two changes brought hybrid recall@5 to 95.6% (recall@1 58.2%, recall@10 96.7%). Fusing the top 30 from
  each side instead of 20 gives a chunk that only BM25 ranks high some vector credit; across 48 settings of depth,
  RRF k and BM25 weight, depth 30 gave the best recall@5 and recall@10, so only the depth was changed. Four passages
  were reworded where they did not actually answer in plain words: what a call costs (betting basics), what a rebuy
  gives (private tables), and the glossary's pocket pair ("the same number or letter") and button ("a small disc").
  Treat the gain from the rewording as optimistic: it was written after the misses had been seen. rq-033, rq-048,
  rq-067 and rq-074 still miss; their passages already answer in plain words, so they were not reworded to fit the
  questions.
- **The 3-bet article (`retrieval-2026-12-19b.json`).** A new strategy article on 3-bets added 8 chunks and two
  questions (rq-092, rq-093). On its first draft hybrid recall@5 fell to 93.5%: rq-093 asks whether the computer
  re-raises before the flop as a bluff, and the section that answers it said "3-bets" but never "re-raise" or "before
  the flop". The new chunks also shifted BM25's word weights enough to push rq-072's labelled chunk out of the
  top 5. Saying it in those plain words brought both back, and recall@5 is 95.7% on 93 questions (recall@1 57.0%,
  recall@10 95.7%). The same four questions miss. Recall@10 is lower than before only because rq-033 ("Why shouldn't
  I only bet when I have a strong hand?") left the top 10; the new section on the computer's 3-bets now ranks second
  for it.
- **The coach almost always cites.** 39 of 40 answers cite at least one source (3.7 citations on average). None of the
  citations had to be dropped for pointing at a ref that search_docs never returned. In 85% of answers the search results
  included a chunk labelled relevant. The judge scored the answers 4.85 out of 5, with no score below 4. No percentage in
  an answer was missing from a tool output.
- **About two thirds of citations are fully supported.** Of 148 citations checked by the judge, 64% were supported, 28%
  partly supported and 7% unsupported. Only 18% of cited answers had every citation fully supported. Read by hand, most
  partial and unsupported verdicts are sentences that mix a rule from the source with numbers from this hand ("you
  called 132 into 332, a 28.4% price [S2]"). The rule is in the source but the hand's numbers come from a tool, so the
  judge marks the citation as not covering the whole sentence. A few are real overreach: the coach cited the
  blinds article for details it does not state.
- **v3b fixes most of it.** With the rule above, supported citations rose from 64% to 77% and unsupported fell from
  7.4% to 2.7% (112 citations judged). Cited answers with every citation supported rose from 18% to 50%. Answers
  cite fewer passages (2.8 against 3.7 on average), and a larger share of them are labelled relevant (36% against 31%).
- **v3b costs little elsewhere.** The judge mean fell from 4.85 to 4.72, but most of the drop is one item (cq-026)
  where the model returned an empty reply on its first round and the coach gave its "could not finish" message. That is
  a one-off model failure, not a prompt effect; without it the mean is 4.82. Two answers cited nothing (one was that
  item), against one in v3. No percentage was left unverified in either run.
- **Cited-relevant rate is low, at 31%.** This rate counts only the chunks that were labelled relevant to the question. The
  coach often also cites neighbouring sections it used for context, such as the pot odds article when it explains a call.
  Those citations are often supported but not labelled, so this rate understates citation quality.
- **v3c almost removes unsupported citations and restores the judge score.** 1 of 128 judged citations was unsupported
  (0.8%, against 2.7% in v3b), 77% were supported and 51% of cited answers had every citation supported. The judge mean
  returned to 4.85 with no answer below 4; the two v3b answers that put the button first after the flop did not recur
  and no reply was empty. Answers cite a little more again (3.2 per answer, 97.5% with a citation). The recording does
  not store how many markers the verifier removed or moved, so this run cannot split the gain between the verifier, the
  wider passages and the better search; that needs an ablation. With 40 items these differences are a few items each.
  The 6 answers scored 4 lost a point for arithmetic or hand-reading slips (e.g. half of 100 written as 25), not for
  citations, with one exception where the judge said two refs were not in the tool results.
- **Tool use.** search_docs was called on 97.5% of the questions. One answer replied from the hand without searching,
  and the judge counted it as an over-refusal. 60% used exactly the expected tools; the rest also called review_hand or
  equity, 0.55 extra calls per answer. This costs a little but is not wrong for questions asked about a finished hand.
- **Cost.** Each 40-item run cost ¥1.36 to ¥1.70 (three runs ¥4.43 in all) (about $0.19 to $0.24) off-peak, including both judges. At peak rates the table shows $0.69
  per 100 questions, but the coach's own answers are only $0.12 per 100. The judges are the rest.
