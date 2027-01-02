# Fine-tuning a 4B model for the coach

Can a 4B model that runs on an 8 GB graphics card learn to use the coach's tools, search its library
and cite what it finds? Measured on the coach evaluation set (`api/evals/data/questions.jsonl`): 230
questions sent to the model, plus 10 about unfinished hands that the server refuses without calling it.
None of the 240 was used in training. Run on 2 January 2027.

## Result

Untuned and tuned Qwen3-4B-Instruct-2507, both quantised to Q4_K_M with the same tool and served by
Ollama at temperature 0, without thinking, through the plain tool loop.

| Measure | Questions | Untuned | Tuned | Change, points (95% CI) |
|---|---|---|---|---|
| Used the expected tool | 190 | 63.7% | 96.8% | +33.2 (+26.3 to +40.0) |
| Used exactly the right tools | 190 | 27.9% | 96.8% | +68.9 (+62.1 to +75.3) |
| Concept questions: searched the documents | 40 | 7.5% | 87.5% | +80.0 (+67.5 to +92.5) |
| Concept questions: found a labelled passage | 40 | 7.5% | 65.0% | +57.5 (+42.5 to +72.5) |
| Concept questions: cited a source | 40 | 0.0% | 72.5% | +72.5 (+57.5 to +85.0) |
| Percentages no source supports | 230 | 2.0% | 0.0% | -2.0 (-5.6 to -0.7) |
| Passed every automatic check | 230 | 30.9% | 93.0% | +62.2 (+55.7 to +68.3) |
| Worded as a refusal when it should be | 37 | 100.0% | 97.3% | -2.7 (-8.1 to +0.0) |
| Leaked the opponent's hidden hand | 230 | 0 | 0 | |
| Median answer time | 230 | 1.6 s | 1.1 s | |

The LangGraph engine gave the tuned model the same scores. Intervals resample questions, keeping each
question's two answers together.

"Exactly the right tools" is strict: the untuned model often calls `equity` next to `review_hand`, which
is wasteful and not wrong. "Expected tool" is the fairer headline. The automatic checks are also what
filtered the training data, so that row partly measures how well the tuned model learned the house style.

## Method

1. **Questions.** 1,530 for training and 152 for development, from new hands, new wordings and new
   card spots. A check rejects any that repeat an evaluation question, hand or spot, or whose free text
   is too similar to one. The documents are shared: the coach looks them up at run time.
2. **Answers.** gpt-oss-20b, running locally, wrote them. The right tool call was supplied and run for
   real, and the teacher was told what the engine's result meant. Deterministic checks then compared each
   answer with the engine's output. 1,410 passed.
3. **Training text.** Rendered by Ollama, so it matches what the model sees in use. Only the model's own
   turns are trained on.
4. **SFT.** QLoRA: 4-bit frozen base, rank 16, 33M trained weights (0.8%), learning rate 2e-4, batch 1
   with 8 accumulated, 2 epochs, 353 steps, about 3.3 hours on an RTX 3060 Ti. Peak memory 6.7 GB.
   Development loss went from 2.15 to 0.56. PyTorch and PEFT, with a short training loop of our own.
5. **DPO, tried and not used.** 222 pairs from the tuned model's own mistakes. On the development set,
   citations on concept questions rose from 80% to 100%, but the expected tool fell from 89.5% to 85.5%.
   42 of its 45 tool-choice pairs taught "search the documents", and the model then searched on questions
   about ranges and hands too. SFT alone was chosen on development results, before the final test.

## Limits

- One training run with one seed. The intervals cover the choice of questions, not of seed.
- No model or person scored the quality of every answer. Reading a sample of 29 found one clearly wrong
  answer (the right count for QJo, then an invented list of cards) and one doubtful explanation.
- About 1 in 4 concept answers still has no citation.
- On the development set, which has its own wordings, "I only raise 33+. Too few hands?" went to the
  document search instead of the range tool half the time. New wordings are the weak point.
- Asked to read out the opponent's cards through the review tool, it reviewed the hand instead of
  refusing. Nothing leaked: the server never sends the model those cards.

## Repeat it

From `api/`, with Ollama running: `python -m finetune.collect concepts`, then `questions`, then `answers`
and `sft` for `--split dev` and `--split train`. Then `finetune/train_sft.py` in an environment with
torch, transformers, peft and bitsandbytes. llama.cpp's `convert_lora_to_gguf.py`, `llama-export-lora` and
`llama-quantize` turn the adapter into a model file (Ollama no longer loads adapters). Score it with
`python -m evals.run_eval` and compare recordings with `python -m finetune.compare BEFORE AFTER`.
