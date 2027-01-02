"""Direct preference optimisation from the SFT adapter: prefer the good reply over the bad one.

The reference model is the SFT adapter before this step. Its scores are worked out once at the
start, so only one model has to fit in memory.

    python train_dpo.py --pairs work/pairs.jsonl --adapter SFT_DIR --out RUN_DIR
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path

import torch
import torch.nn.functional as F
from train_sft import (
    BASE,
    encode,
    last_checkpoint,
    load_model,
    read_jsonl,
    rest,
    restore,
    save,
    token_logps,
)
from transformers import AutoTokenizer


def total_logp(model, row):
    return token_logps(model, *row).sum()


@torch.no_grad()
def margins(model, rows):
    """log p(chosen) - log p(rejected) for each pair."""
    return [(total_logp(model, c) - total_logp(model, r)).item() for c, r in rows]


def pair_step(model, chosen, rejected, ref, beta, accumulate):
    """Add one pair's gradient, holding one reply in memory at a time. Returns (loss, gain).

    The loss is -log sigmoid(beta * gain), so its slope is -beta * sigmoid(-beta * gain) for the
    chosen reply's score and the opposite for the rejected one's. Once the gain is known, each
    reply can go backward alone, and the sum is exactly the gradient of the pair's loss.
    """
    with torch.no_grad():
        bad = total_logp(model, rejected).item()
    good = total_logp(model, chosen)
    gain = good.item() - bad - ref
    slope = beta * torch.sigmoid(torch.tensor(-beta * gain)).item() / accumulate
    (-slope * good).backward()
    del good
    (slope * total_logp(model, rejected)).backward()
    return -F.logsigmoid(torch.tensor(beta * gain)).item(), gain


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--pairs", required=True)
    p.add_argument("--adapter", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--epochs", type=float, default=2)
    p.add_argument("--lr", type=float, default=1e-5)
    p.add_argument("--beta", type=float, default=0.1)
    p.add_argument("--accumulate", type=int, default=8)
    p.add_argument("--max-length", type=int, default=4096)
    p.add_argument("--holdout", type=int, default=30)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--rest", type=float, default=0.5)
    args = p.parse_args()
    torch.manual_seed(args.seed)
    rng = random.Random(args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tokenizer = AutoTokenizer.from_pretrained(BASE)

    def side(pair, name):
        parts = [{"text": pair["prompt"], "train": False}, {"text": pair[name], "train": True}]
        return encode(tokenizer, parts)

    groups = [r["pairs"] for r in read_jsonl(args.pairs) if r["pairs"]]
    rng.shuffle(groups)  # by question, so one question is never on both sides of the split
    rows = [[(side(x, "chosen"), side(x, "rejected")) for x in g] for g in groups]
    rows = [[x for x in g if max(len(x[0][0]), len(x[1][0])) <= args.max_length] for g in rows]
    held = [x for g in rows[: args.holdout] for x in g]
    train = [x for g in rows[args.holdout :] for x in g]
    print(f"{len(train)} pairs, {len(held)} held out", flush=True)

    model = load_model(adapter=args.adapter)
    model.train()
    known = out / "reference.json"  # worked out once, from the SFT adapter
    if not known.exists():
        known.write_text(json.dumps([margins(model, train), margins(model, held)]))
    ref, ref_held = json.loads(known.read_text())
    resume = last_checkpoint(out)
    if resume:
        del model
        torch.cuda.empty_cache()
        model = load_model(adapter=resume)
        model.train()
    params = [q for q in model.parameters() if q.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=args.lr, weight_decay=0.0)
    total = math.ceil(len(train) * args.epochs / args.accumulate)
    warmup = max(1, total // 10)
    schedule = torch.optim.lr_scheduler.LambdaLR(
        optimizer, lambda s: min(1, (s + 1) / warmup) * max(0.1, 1 - s / total)
    )

    def check():
        gain = [a - b for a, b in zip(margins(model, held), ref_held, strict=True)]
        loss = sum(-F.logsigmoid(torch.tensor(args.beta * g)).item() for g in gain)
        return {
            "held_loss": round(loss / len(gain), 4),
            "held_prefers_good_more": round(sum(g > 0 for g in gain) / len(gain), 3),
        }

    history, queue, first = [], [], 1
    if resume:
        state = restore(resume, optimizer, schedule, rng)
        history, queue, first = state["history"], state["queue"], state["step"] + 1
        print(f"carrying on from step {first - 1}", flush=True)
    for step in range(first, total + 1):
        started, loss_sum, wins = time.perf_counter(), 0.0, 0
        for _ in range(args.accumulate):
            if not queue:
                queue = rng.sample(range(len(train)), len(train))
            i = queue.pop()
            chosen, rejected = train[i]
            loss, gain = pair_step(model, chosen, rejected, ref[i], args.beta, args.accumulate)
            loss_sum += loss
            wins += gain > 0
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        optimizer.step()
        schedule.step()
        optimizer.zero_grad(set_to_none=True)
        rest(started, args.rest)
        row = {
            "step": step,
            "loss": round(loss_sum / args.accumulate, 4),
            "improved": wins / args.accumulate,
            "seconds": round(time.perf_counter() - started, 1),
        }
        if held and (step % 20 == 0 or step == total):
            row |= check()
        history.append(row)
        if step % 20 == 0 or step == total:
            save(out / f"step-{step}", model, optimizer, schedule, step=step, history=history,
                 queue=queue, rng=rng.getstate())  # fmt: skip
        if step <= 3 or step % 5 == 0 or step == total:
            peak = torch.cuda.max_memory_reserved() / 2**30
            print(f"{step}/{total} {row} peak {peak:.2f} GB", flush=True)
        (out / "history.json").write_text(json.dumps({"args": vars(args), "log": history}))
    model.save_pretrained(out / "final")


if __name__ == "__main__":
    main()
