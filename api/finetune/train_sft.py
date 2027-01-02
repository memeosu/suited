"""QLoRA supervised fine-tuning of Qwen3-4B-Instruct on the coach's conversations.

Runs in its own environment (torch, transformers, peft, bitsandbytes), not the API's:

    python train_sft.py --data work/sft-train.jsonl --out RUN_DIR

The base model is loaded in 4 bits and frozen; only small LoRA matrices are trained. Two things
let 4,096-token examples fit on an 8 GB card: gradient checkpointing, and working out the next-token
scores only where the loss needs them. Scoring every position would take 4096 x 151,936 floats,
about 2.3 GB, to use some 200 of them.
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
from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE = "unsloth/Qwen3-4B-Instruct-2507-bnb-4bit"  # Qwen/Qwen3-4B-Instruct-2507, quantised
TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
IGNORE = -100


def read_jsonl(path):
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x]


def encode(tokenizer, parts):
    ids, labels = [], []
    for part in parts:
        t = tokenizer(part["text"], add_special_tokens=False)["input_ids"]
        ids += t
        labels += t if part["train"] else [IGNORE] * len(t)
    return ids, labels


def load_model(adapter=None, rank=16, alpha=16, trainable=True):
    model = AutoModelForCausalLM.from_pretrained(
        BASE, device_map={"": 0}, dtype=torch.bfloat16, attn_implementation="sdpa"
    )
    model.config.use_cache = False
    if trainable:
        model = prepare_model_for_kbit_training(
            model, gradient_checkpointing_kwargs={"use_reentrant": False}
        )
    if adapter:
        return PeftModel.from_pretrained(model, adapter, is_trainable=trainable)
    config = LoraConfig(
        r=rank, lora_alpha=alpha, lora_dropout=0.0, target_modules=TARGETS, task_type="CAUSAL_LM"
    )
    return get_peft_model(model, config)


def token_logps(model, ids, labels):
    """Log-probability of each trained token, scoring only those positions."""
    ids = torch.tensor([ids], device="cuda")
    target = torch.tensor(labels[1:], device="cuda")
    inner = model.get_base_model()
    with torch.autocast("cuda", dtype=torch.bfloat16):
        hidden = inner.model(input_ids=ids, use_cache=False).last_hidden_state[0, :-1]
        keep = target != IGNORE
        logits = inner.lm_head(hidden[keep])
    return -F.cross_entropy(logits.float(), target[keep], reduction="none")


def rest(started, share):
    """Idle for a share of the time just worked, to hold down the card's average load and heat."""
    if share:
        torch.cuda.synchronize()
        time.sleep((time.perf_counter() - started) * share)


def save(folder, model, optimizer, schedule, **state):
    """Everything needed to carry on from this step. ``last`` names it only once it is complete."""
    model.save_pretrained(folder)
    state |= {"optimizer": optimizer.state_dict(), "schedule": schedule.state_dict()}
    torch.save(state, folder / "state.pt")
    (folder.parent / "last").write_text(folder.name)


def last_checkpoint(out):
    mark = out / "last"
    return out / mark.read_text().strip() if mark.exists() else None


def restore(folder, optimizer, schedule, rng):
    state = torch.load(folder / "state.pt", map_location="cuda", weights_only=False)
    optimizer.load_state_dict(state["optimizer"])
    schedule.load_state_dict(state["schedule"])
    rng.setstate(state["rng"])
    return state


@torch.no_grad()
def evaluate(model, rows):
    model.eval()
    total = count = 0
    for ids, labels in rows:
        logps = token_logps(model, ids, labels)
        total -= logps.sum().item()
        count += len(logps)
    model.train()
    return total / count


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True)
    p.add_argument("--dev")
    p.add_argument("--out", required=True)
    p.add_argument("--epochs", type=float, default=2)
    p.add_argument("--steps", type=int, default=0, help="stop early, for a memory test")
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--rank", type=int, default=16)
    p.add_argument("--accumulate", type=int, default=8)
    p.add_argument("--max-length", type=int, default=4096)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--rest", type=float, default=0.5)
    p.add_argument("--save-every", type=int, default=25)
    p.add_argument("--pad-to", type=int, default=0, help="repeat text to this length, for a test")
    args = p.parse_args()
    torch.manual_seed(args.seed)
    rng = random.Random(args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    tokenizer = AutoTokenizer.from_pretrained(BASE)
    rows = [encode(tokenizer, r["parts"]) for r in read_jsonl(args.data)]
    if args.pad_to:
        rows = [
            ((ids * 9)[: args.pad_to], ([IGNORE] * len(ids) * 9)[: args.pad_to - 200] + ids[:200])
            for ids, _ in rows
        ]
    long = sum(len(r[0]) > args.max_length for r in rows)
    rows = [r for r in rows if len(r[0]) <= args.max_length]  # dropped, never cut short
    dev = [encode(tokenizer, r["parts"]) for r in read_jsonl(args.dev)] if args.dev else []
    dev = [r for r in dev if len(r[0]) <= args.max_length]
    lengths = sorted(len(r[0]) for r in rows)
    print(f"{len(rows)} examples ({long} too long), tokens p50 {lengths[len(lengths) // 2]} "
          f"max {lengths[-1]}; dev {len(dev)}", flush=True)  # fmt: skip

    resume = last_checkpoint(out)
    model = load_model(adapter=resume, rank=args.rank, alpha=args.rank)
    model.print_trainable_parameters()
    model.train()
    params = [q for q in model.parameters() if q.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=args.lr, weight_decay=0.01)
    total = args.steps or math.ceil(len(rows) * args.epochs / args.accumulate)
    warmup = max(1, total // 20)
    schedule = torch.optim.lr_scheduler.LambdaLR(
        optimizer,
        lambda s: min(1, (s + 1) / warmup) * 0.5 * (1 + math.cos(math.pi * min(1, s / total))),
    )
    history, queue, first = [], [], 1
    if resume:
        state = restore(resume, optimizer, schedule, rng)
        history, queue, first = state["history"], state["queue"], state["step"] + 1
        print(f"carrying on from step {first - 1}", flush=True)
    elif dev:
        history.append({"step": 0, "dev_loss": evaluate(model, dev)})
        print(history[-1], flush=True)
    for step in range(first, total + 1):
        started = time.perf_counter()
        loss_sum = 0.0
        for _ in range(args.accumulate):
            if not queue:
                queue = rng.sample(range(len(rows)), len(rows))
            loss = -token_logps(model, *rows[queue.pop()]).mean()
            (loss / args.accumulate).backward()
            loss_sum += loss.item()
        norm = torch.nn.utils.clip_grad_norm_(params, 1.0).item()
        optimizer.step()
        schedule.step()
        optimizer.zero_grad(set_to_none=True)
        rest(started, args.rest)
        row = {
            "step": step,
            "loss": round(loss_sum / args.accumulate, 4),
            "grad_norm": round(norm, 3),
            "seconds": round(time.perf_counter() - started, 1),
        }
        if step % args.save_every == 0 or step == total:
            if dev and (step % 50 == 0 or step == total):
                row["dev_loss"] = round(evaluate(model, dev), 4)
        history.append(row)
        if step % args.save_every == 0 or step == total:
            save(out / f"step-{step}", model, optimizer, schedule, step=step, history=history,
                 queue=queue, rng=rng.getstate())  # fmt: skip
        if step <= 3 or step % 10 == 0 or step == total:
            peak = torch.cuda.max_memory_reserved() / 2**30
            print(f"{step}/{total} {row} peak {peak:.2f} GB", flush=True)
        (out / "history.json").write_text(json.dumps({"args": vars(args), "log": history}))
    model.save_pretrained(out / "final")


if __name__ == "__main__":
    main()
