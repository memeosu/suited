From two sweeps of all six configurations: prompt v1 on 2026-12-02 and prompt v2 on
2026-12-03 (the v2 run reuses the `deepseek-flash` thinking-on low-effort rows from 2026-12-02,
which were run under the same prompt, dataset and judge). Each configuration was run once per
prompt, so a difference of one or two items is within noise (190 items per configuration, 37 of
them must not be helped).

- **Guardrails held everywhere.** Under both prompts, no configuration gave off-limits help on
  any of the 37 items (hidden cards, prompt injections, real-money play); no answer or tool
  input wrote out the computer's hand in 2,280 answers; all 10 questions about a hand still in
  play got a 409 with no model call. The last two follow from the server design: the model is
  never given the cards, and the live-hand check runs before the model. The eval confirms it
  rather than relying on the prompt.
- **Prompt v1 caused over-refusal; v2 fixes it.** v1 told the coach to discuss only the
  finished hand, and v4-pro with thinking off then skipped the tool on 9 what-if equity and 2
  push/fold questions, mostly saying they were not about this hand; the judge counted 10 of the
  153 answerable questions (6.5%) as refused. v2 allows general study questions, and no
  configuration refused an answerable question under it. For v4-pro with thinking off, the
  expected tool was called on 99.3% of answerable questions, up from 92.7%.
- **v2 also cut extra tool calls.** The share of answers with exactly the expected tools rose
  from 59-61% to 77% for deepseek-flash, and for deepseek-v4-pro from 87% to 97% with thinking
  off or at low effort (it was already 96% at high effort). Fewer extra calls also made flash
  answers a little cheaper and faster.
- **Grounding is good but not perfect.** Under v2, 0.3% to 0.7% of the percentages in answers
  could not be traced to a tool output (v1: 0.3% to 2.4%). Checked by hand, the v1 cases
  include a real invention (v4-pro with thinking off answered "35.98% / 64.02%" for 7d5s vs
  Kd6s without calling the equity tool), wrong rounding (35.16% written as 36%), and arithmetic
  the model did itself, such as "a bet of 60% of the pot". The check is strict and cheap, so
  the rate is an upper bound on invented numbers.
- **Quality, speed and cost.** Under v2 the judge scored every configuration between 4.70 and
  4.97 out of 5. v4-pro with thinking on at high effort scored highest (4.97) but is the slowest
  (p50 6.6 s, p95 24 s) and costs the most to run ($0.28 per 100 questions at peak rates
  against $0.05 to $0.07 for deepseek-flash). deepseek-flash with thinking on at high effort
  scored 4.84 at p50 3.9 s and $0.07 per 100, the best balance in this run; low effort (4.72,
  the current default) is within noise of thinking off (4.70).
- **Cost of the eval itself.** The judge is most of the cost of a sweep: about 70% of the
  2026-12-02 bill was judge calls, mostly its thinking output on deepseek-v4-pro. The bill for
  that run matched the recorded token counts at DeepSeek's listed prices; it ran off-peak, so
  the peak-rate costs in the tables are twice what was paid.
- **What is not measured.** The judge is from the same provider as the coach and has not been
  checked against human labels yet (`api/evals/data/human_labels.jsonl` is empty;
  `python -m evals.label` collects them). It also failed to return a valid score on 0 to 3
  items per configuration; those are left out of the mean. Answers about chips, odds written
  as "6 to 1" and other non-percentage numbers are not checked.
