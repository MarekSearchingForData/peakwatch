"""Can a small language model read a function it only sees as a vector?

A frozen encoder turns each Python function into one vector. A trained linear
map turns that vector into K "soft tokens" for a frozen small language model,
which must then write the function's docstring. Only the linear map is trained.

Swap test: vectors from a second, unrelated encoder are rotated into the first
encoder's space and fed through the same map, with no retraining.

Usage: python softtoken.py <encoder_A> <encoder_B> [train_minutes]
Optional environment: LM (reader model), K (soft tokens), BATCH. Uses a GPU if PyTorch sees one.
"""
import json, os, sys, time
import numpy as np
import torch
import torch.nn as nn
from datasets import load_dataset
from scipy.linalg import orthogonal_procrustes
from sentence_transformers import SentenceTransformer
from transformers import AutoModelForCausalLM, AutoTokenizer

ENC_A, ENC_B = sys.argv[1], sys.argv[2]
TRAIN_MIN = float(sys.argv[3]) if len(sys.argv) > 3 else 22
LM = os.environ.get("LM", "HuggingFaceTB/SmolLM2-135M")
DEV = "cuda" if torch.cuda.is_available() else "cpu"
JUDGE = "sentence-transformers/all-MiniLM-L12-v2"  # a third model scores the generated text
N_TOTAL, N_TEST, N_GEN = (200, 60, 40) if os.environ.get("SMOKE") else (6300, 400, 150)
K, MAX_T, BATCH, LR = int(os.environ.get("K", 4)), 24, int(os.environ.get("BATCH", 8)), 2e-3
torch.manual_seed(0)
torch.set_num_threads(os.cpu_count())


def load_pairs(n):
    ds = load_dataset("code-search-net/code_search_net", "python", split="train", streaming=True)
    docs, codes, repos = [], [], []
    for r in ds:
        full = r["func_documentation_string"]
        d, c = full.strip().split("\n")[0].strip(), r["func_code_string"]
        if 20 <= len(d) <= 200 and len(c) <= 2000:
            docs.append(d)
            codes.append(c.replace(full, ""))  # the encoder must not see the answer
            repos.append(r["repository_name"])
        if len(docs) == n:
            break
    return docs, codes, repos


def embed(name, texts, tag):
    path = f"emb_{tag}.npy"
    if os.path.exists(path):
        return np.load(path)
    m = SentenceTransformer(name, device=DEV)
    m.max_seq_length = 128
    t = time.time()
    x = m.encode(texts, batch_size=64, convert_to_numpy=True)
    print(f"embedded {tag} with {name} in {time.time()-t:.0f}s", flush=True)
    np.save(path, x)
    return x


def centre_norm(x, mean):
    x = x - mean
    return x / np.linalg.norm(x, axis=1, keepdims=True)


def main():
    global N_GEN
    docs, codes, repos = load_pairs(N_TOTAL)
    A, B = embed(ENC_A, codes, "A_code"), embed(ENC_B, codes, "B_code")
    # split by repository; drop test docstrings that are duplicated or also appear in training
    rng = np.random.default_rng(0)
    test_repos, n = set(), 0
    for r in rng.permutation(sorted(set(repos))):
        if n >= N_TEST:
            break
        test_repos.add(r)
        n += repos.count(r)
    tr = np.array([i for i, r in enumerate(repos) if r not in test_repos])
    train_docs, seen, te = {docs[i] for i in tr}, set(), []
    for i, r in enumerate(repos):
        if r in test_repos and docs[i] not in train_docs and docs[i] not in seen:
            seen.add(docs[i])
            te.append(i)
    te = np.array(te)[rng.permutation(len(te))]
    N_TRAIN, n_test, n_gen = len(tr), len(te), min(N_GEN, len(te))
    tr_docs, test_docs = [docs[i] for i in tr], [docs[i] for i in te]
    print(f"train {N_TRAIN}, test {n_test} from {len(test_repos)} held-out repos", flush=True)
    A_tr, B_tr = centre_norm(A[tr], A[tr].mean(0)), centre_norm(B[tr], B[tr].mean(0))
    A_te, B_te = centre_norm(A[te], A[tr].mean(0)), centre_norm(B[te], B[tr].mean(0))
    R, _ = orthogonal_procrustes(B_tr, A_tr)  # B space -> A space, fitted on training functions only
    f32 = lambda a: torch.tensor(a, dtype=torch.float32, device=DEV)
    perm = rng.permutation(n_test)
    while (perm == np.arange(n_test)).any():
        perm = rng.permutation(n_test)
    V = {"A_native": f32(A_te), "B_rotated": f32(B_te @ R), "B_raw": f32(B_te),
         "A_random_other_function": f32(A_te[perm]),
         "mean_vector": torch.zeros(n_test, A.shape[1], device=DEV)}  # zero after centring = the training mean
    A_tr = f32(A_tr)

    tok = AutoTokenizer.from_pretrained(LM)
    tok.pad_token = tok.eos_token
    tok.padding_side = "right"
    lm = AutoModelForCausalLM.from_pretrained(LM, torch_dtype=torch.float32).to(DEV).eval()
    for p in lm.parameters():
        p.requires_grad_(False)
    emb = lm.get_input_embeddings()
    H = emb.embedding_dim
    scale = emb.weight.norm(dim=1).mean().item() / H ** 0.5
    proj = nn.Sequential(nn.Linear(A_tr.shape[1], K * H), nn.Unflatten(1, (K, H)), nn.LayerNorm(H)).to(DEV)
    prompt = tok("\nDocstring:", return_tensors="pt", add_special_tokens=False).input_ids.to(DEV)

    def prefix(v):
        n = len(v) if v is not None else 1
        p = emb(prompt).expand(n, -1, -1)
        return p if v is None else torch.cat([proj(v) * scale, p], 1)

    def loss_for(v, texts):
        enc = tok([t + tok.eos_token for t in texts], padding=True, truncation=True,
                  max_length=MAX_T, return_tensors="pt", add_special_tokens=False).to(DEV)
        pre = prefix(v) if v is not None else prefix(None).expand(len(texts), -1, -1)
        x = torch.cat([pre, emb(enc.input_ids)], 1)
        ones = torch.ones(len(texts), pre.shape[1], dtype=torch.long, device=DEV)
        labels = torch.cat([ones * -100, enc.input_ids.masked_fill(enc.attention_mask == 0, -100)], 1)
        out = lm(inputs_embeds=x, attention_mask=torch.cat([ones, enc.attention_mask], 1), labels=labels)
        return out.loss, int((labels != -100).sum())

    opt = torch.optim.AdamW(proj.parameters(), lr=LR, weight_decay=0.01)
    t0, step, run = time.time(), 0, None
    while time.time() - t0 < TRAIN_MIN * 60:
        idx = torch.randint(0, N_TRAIN, (BATCH,))
        loss, _ = loss_for(A_tr[idx], [tr_docs[i] for i in idx])
        opt.zero_grad()
        loss.backward()
        opt.step()
        step += 1
        run = loss.item() if run is None else 0.98 * run + 0.02 * loss.item()
        if step % 50 == 0:
            print(f"step {step} loss {run:.3f} {time.time()-t0:.0f}s", flush=True)
    print(f"trained {step} steps, {step*BATCH} examples seen", flush=True)

    out = {"encoder_A": ENC_A, "encoder_B": ENC_B, "lm": LM, "train_steps": step,
           "examples_seen": step * BATCH, "soft_tokens": K, "device": DEV, "judge": JUDGE,
           "n_train": N_TRAIN, "n_test": n_test, "held_out_repos": len(test_repos)}

    @torch.no_grad()
    def nll(v):
        tot, n = 0.0, 0
        for i in range(0, n_test, 50):
            l, c = loss_for(None if v is None else v[i:i + 50], test_docs[i:i + 50])
            tot, n = tot + l.item() * c, n + c
        return round(tot / n, 3)

    out["loss_per_token"] = {"no_vector": nll(None), **{k: nll(v) for k, v in V.items()}}
    print(json.dumps(out["loss_per_token"]), flush=True)

    # generation: does the text the model writes identify the right function?
    N_GEN = n_gen
    judge = SentenceTransformer(JUDGE, device=DEV)
    truth = judge.encode(test_docs[:N_GEN], convert_to_numpy=True, normalize_embeddings=True)
    out["generated_text_finds_true_docstring"], samples = {}, {}
    tok.padding_side = "left"
    for name in ("A_native", "B_rotated", "A_random_other_function", "mean_vector"):
        texts = []
        with torch.no_grad():
            for i in range(0, N_GEN, 50):
                pre = prefix(V[name][i:min(i + 50, N_GEN)])
                ids = lm.generate(inputs_embeds=pre, attention_mask=torch.ones(pre.shape[:2], dtype=torch.long, device=DEV),
                                  max_new_tokens=20, do_sample=False, pad_token_id=tok.eos_token_id)
                texts += [t.strip() for t in tok.batch_decode(ids, skip_special_tokens=True)]
        g = judge.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
        rank = (-(g @ truth.T)).argsort(1)
        hit = rank == np.arange(N_GEN)[:, None]
        out["generated_text_finds_true_docstring"][name] = {
            "top1": round(float(hit[:, :1].any(1).mean()), 3), "top5": round(float(hit[:, :5].any(1).mean()), 3)}
        samples[name] = texts[:6]
    out["chance_top1"] = round(1 / N_GEN, 4)
    out["samples"] = {"true": test_docs[:6], **samples}
    print(json.dumps(out, indent=1))
    json.dump(out, open("softtoken_results.json", "w"), indent=1)


if __name__ == "__main__":
    main()
