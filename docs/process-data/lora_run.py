"""kanana-2-v-decide-3b에 단계마다 따로 LoRA 어댑터를 학습해, 학습 안 한 kanana와 같은 평가 묶음에서 비교한다(2026-12-14 16시 반, 성일
"kanana-decide를 이 프로젝트의 각 단계에서 개선 여지가 있는지만 빠르게 modal에 돌려서 판별해줘. LoRA 학습이면 될 것 같아 … 단계 별로 모델 따로").
이번에는 모델의 가중치를 실제로 바꾼다(앞서 learn_*.py는 모델이 낸 확률 위에 로지스틱 회귀를 얹은 것이다).

모델의 판정은 (상태+질문) 임베딩과 선택지 임베딩의 코사인 유사도를 decision_temperature로 나눈 뒤 softmax한 값이다
(modeling_kanana_v_decide.py system_one). 그 안의 embed_messages는 no_grad라서, 같은 계산(_inputs → 순전파 → 마지막 토큰 →
앞 2,560차원 정규화 → 유사도/온도)을 미분되게 다시 짜서 선택지 교차 엔트로피로 학습한다. LoRA는 언어 모델의 attention·MLP 선형층
(q,k,v,o,gate,up,down)에만 단다. 평가 답은 모델의 answer_from_logits로 만들어 k_*.json과 같은 모양으로 돌려준다.
일감은 lora_prep.py가 만든다(out4/lora_jobs_<단계>.json).
  modal run research/2026-12-12-selector/lora_run.py --stage A
결과: out4/lora_raw_<단계>.json (평가 답 + 학습 손실 + 걸린 시간과 GPU)"""
import json
import time
from pathlib import Path

import modal

HERE = Path(__file__).resolve().parent
REV = "12820d654ed9789a0f7f48daeee1703c3483c464"  # kanana_run.py와 같은 가중치

app = modal.App("bid-judge-kanana-lora")
vol = modal.Volume.from_name("easy-lens-kanana")
image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("torch==2.10.0", "torchvision==0.25.0", "transformers==5.5.3", "pillow==12.1.1",
                 "einops==0.8.2", "safetensors==0.7.0", "huggingface_hub", "numpy")
    .env({"HF_HOME": "/vol/hf", "HF_HUB_OFFLINE": "1"})
)
TARGETS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")


def _work(job: dict) -> dict:
    import math
    import random
    import sys

    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    from transformers import AutoModel

    cfg_run = job["cfg"]
    t0 = time.time()
    model = AutoModel.from_pretrained("kakaocorp/kanana-2-v-decide-3b-2611", revision=REV, trust_remote_code=True,
                                      dtype=torch.bfloat16).to("cuda")
    mm = sys.modules[type(model).__module__]
    cfg = model.config
    dim = cfg.embedding_dimension
    scale = 1.0 / float(cfg.decision_temperature)
    load_s = time.time() - t0
    for p in model.parameters():
        p.requires_grad_(False)

    class LoRALinear(nn.Module):
        def __init__(self, base, r, alpha):
            super().__init__()
            self.base = base
            self.A = nn.Parameter(torch.empty(r, base.in_features, device=base.weight.device, dtype=torch.float32))
            nn.init.kaiming_uniform_(self.A, a=math.sqrt(5))
            self.B = nn.Parameter(torch.zeros(base.out_features, r, device=base.weight.device, dtype=torch.float32))
            self.s = alpha / r
            self.on = True

        def forward(self, x):
            y = self.base(x)
            if self.on:
                y = y + F.linear(F.linear(x, self.A.to(x.dtype)), self.B.to(x.dtype)) * self.s
            return y

    loras = []
    for name, mod in list(model.named_modules()):
        if "visual" in name:
            continue
        for child, sub in list(mod.named_children()):
            if child in TARGETS and isinstance(sub, nn.Linear):
                lo = LoRALinear(sub, cfg_run["r"], cfg_run["alpha"])
                setattr(mod, child, lo)
                loras.append(lo)
    params = [p for lo in loras for p in (lo.A, lo.B)]

    def set_lora(on):
        for lo in loras:
            lo.on = on

    tok, proc = model.processor.tokenizer, model.processor

    def prep(state, questions, max_len):
        qs = {qid: mm._question_dict(q) for qid, q in questions.items()}
        pairs = mm.build_pairs(state, qs, cfg.show_criteria, None)
        out = {}
        for qid, (payload, keys, cands) in pairs.items():
            qm = mm.query_messages(payload, tok, proc, max_len, "", truncate=True,
                                   truncate_question_candidates=cfg.truncate_question_candidates)
            docs = mm.validate_candidates(cands, tok, proc, cfg.max_length, mm.DOC_INSTRUCTION, truncate=True)
            out[qid] = (qm, keys, docs)
        return qs, out

    def emb(messages):
        inputs = {k: v.to("cuda") for k, v in model._inputs(messages).items()}
        hidden = model(**inputs).last_hidden_state
        return F.normalize(hidden[:, -1][:, :dim].float(), dim=-1)[0], int(inputs["input_ids"].shape[1])

    def logits_of(qm, docs):
        zq, n = emb(qm)
        za = torch.stack([emb(m)[0] for m, _ in docs])
        return scale * (za @ zq), n

    # 학습: 예제 하나 = (상태, 질문 하나, 양성으로 셀 선택지, 라벨 y, 무게 w). 손실 = -w·[y·log P(양성) + (1-y)·log P(음성)]
    log = []
    train = job["train"]
    t1 = time.time()
    if train:
        if cfg_run["max_train_tokens"] > 4096:
            model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        model.train()
        opt = torch.optim.AdamW(params, lr=cfg_run["lr"], weight_decay=0.0)
        rng = random.Random(cfg_run["seed"])
        prepped = []
        for ex in train:
            qs, pr = prep(ex["state"], {ex["qid"]: ex["question"]}, cfg_run["max_train_tokens"])
            qm, keys, docs = pr[ex["qid"]]
            pos = torch.tensor([k in ex["pos"] for k in keys], device="cuda")
            prepped.append((qm, docs, pos, float(ex["y"]), float(ex["w"])))
        acc = cfg_run["accum"]
        step = 0
        for ep in range(cfg_run["epochs"]):
            order = list(range(len(prepped)))
            rng.shuffle(order)
            tot, cnt = 0.0, 0
            opt.zero_grad(set_to_none=True)
            for i, k in enumerate(order):
                qm, docs, pos, y, w = prepped[k]
                lg, _ = logits_of(qm, docs)
                ls = F.log_softmax(lg, dim=-1)
                lp = torch.logsumexp(ls[pos], 0) if pos.any() else torch.tensor(-1e4, device="cuda")
                ln = torch.logsumexp(ls[~pos], 0) if (~pos).any() else torch.tensor(-1e4, device="cuda")
                loss = -w * (y * lp + (1 - y) * ln)
                (loss / acc).backward()
                tot += float(loss)
                cnt += 1
                if (i + 1) % acc == 0 or i + 1 == len(order):
                    torch.nn.utils.clip_grad_norm_(params, 1.0)
                    opt.step()
                    opt.zero_grad(set_to_none=True)
                    step += 1
                if time.time() - t0 > cfg_run["max_train_seconds"]:
                    break
            log.append({"epoch": ep, "mean_loss": tot / max(1, cnt), "examples": cnt, "seconds": time.time() - t1})
            if time.time() - t0 > cfg_run["max_train_seconds"]:
                log.append({"stopped": "max_train_seconds"})
                break
        if cfg_run["max_train_tokens"] > 4096:
            model.gradient_checkpointing_disable()
    train_s = time.time() - t1

    model.eval()

    def run_eval(on):
        set_lora(on)
        rows = []
        cache = {}
        with torch.inference_mode():
            for j in job["eval"]:
                t = time.time()
                try:
                    qs, pr = prep(j["state"], j["questions"], cfg.max_length)
                    answers, ntok = {}, 0
                    for qid, (qm, keys, docs) in pr.items():
                        zq, n = emb(qm)
                        ntok = max(ntok, n)
                        za = []
                        for m, ids in docs:
                            if ids not in cache:
                                cache[ids] = emb(m)[0]
                            za.append(cache[ids])
                        lg = scale * (torch.stack(za) @ zq)
                        answers[qid] = mm.answer_from_logits(qs[qid], keys, lg.tolist())
                    rows.append({"id": j["id"], "seconds": time.time() - t, "input_tokens_max": ntok,
                                 "truncated": ntok >= cfg.max_length, "answers": answers})
                except Exception as e:  # 한 일감의 실패가 묶음 전체를 멈추지 않게 남긴다
                    rows.append({"id": j["id"], "error": str(e)[:300]})
                    torch.cuda.empty_cache()
        return rows

    res = {"stage": job["stage"], "cfg": cfg_run, "n_train": len(train), "n_eval": len(job["eval"]),
           "load_seconds": load_s, "train_seconds": train_s, "train_log": log, "n_lora_params": sum(p.numel() for p in params)}
    t2 = time.time()
    res["lora_rows"] = run_eval(True)
    res["eval_seconds"] = time.time() - t2
    res["base_rows"] = []
    for _ in range(cfg_run.get("base_runs", 0)):
        t3 = time.time()
        res["base_rows"].append(run_eval(False))
        res.setdefault("base_eval_seconds", []).append(time.time() - t3)
    res["total_seconds"] = time.time() - t0
    res["gpu"] = torch.cuda.get_device_name(0)
    return res


@app.function(gpu="A100-80GB", image=image, volumes={"/vol": vol}, timeout=60 * 60)
def work(job: dict) -> dict:
    return _work(job)


@app.local_entrypoint()
def main(stage: str):
    """stage: A, B, C0, C1(독소 줄의 두 묶음) 가운데 하나 또는 쉼표로 여럿."""
    names = stage.split(",")
    jobs = [json.loads((HERE / "out4" / f"lora_jobs_{s}.json").read_text()) for s in names]
    t = time.time()
    for s, res in zip(names, work.map(jobs, return_exceptions=True)):
        out = HERE / "out4" / f"lora_raw_{s}.json"
        if isinstance(res, Exception):
            out.write_text(json.dumps({"stage": s, "error": repr(res)[:2000]}, ensure_ascii=False))
            print(s, "실패", repr(res)[:500])
            continue
        res["wall_seconds_local"] = time.time() - t
        out.write_text(json.dumps(res, ensure_ascii=False))
        print(s, "끝", round(res["total_seconds"]), "초", res["gpu"], res["train_log"][-1:] if res["train_log"] else "")
