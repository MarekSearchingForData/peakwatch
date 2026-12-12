"""Can two separately trained embedding models be joined by one rotation?

Embeds docstring/code pairs with two small models, fits an orthogonal map
between their spaces on a training split, and measures retrieval on a held-out split.
"""
import sys, time, json
import numpy as np
from scipy.linalg import orthogonal_procrustes
from datasets import load_dataset
from sentence_transformers import SentenceTransformer

N_FIT, N_TEST = 1500, 1000
MODELS = {"A": sys.argv[1], "B": sys.argv[2]}


def load_pairs(n):
    ds = load_dataset("code-search-net/code_search_net", "python", split="train", streaming=True)
    docs, codes = [], []
    for r in ds:
        d, c = r["func_documentation_string"].strip(), r["func_code_string"]
        if 30 <= len(d) <= 600 and len(c) <= 2000:
            # strip the docstring out of the code so the match is not trivial
            docs.append(d)
            codes.append(c.replace(r["func_documentation_string"], ""))
        if len(docs) == n:
            break
    return docs, codes


def prep(x, mean=None):
    mean = x.mean(0) if mean is None else mean
    x = x - mean
    return x / np.linalg.norm(x, axis=1, keepdims=True), mean


def top1(q, keys):
    return float(((q @ keys.T).argmax(1) == np.arange(len(q))).mean())


def main():
    t = time.time()
    docs, codes = load_pairs(N_FIT + N_TEST)
    print(f"loaded {len(docs)} pairs in {time.time()-t:.0f}s", flush=True)
    E = {}
    for k, name in MODELS.items():
        m = SentenceTransformer(name, device="cpu")
        m.max_seq_length = 96
        t = time.time()
        E[k, "doc"] = m.encode(docs, batch_size=64, convert_to_numpy=True)
        E[k, "code"] = m.encode(codes, batch_size=64, convert_to_numpy=True)
        print(f"{k} {name}: dim {E[k,'doc'].shape[1]}, {time.time()-t:.0f}s", flush=True)

    fit, test = slice(0, N_FIT), slice(N_FIT, N_FIT + N_TEST)
    out = {}
    # centre with training statistics of each (model, kind), then unit-normalise
    P = {}
    for key, x in E.items():
        tr, mu = prep(x[fit])
        te, _ = prep(x[test], mu)
        P[key] = (tr, te)

    # 1. same text, two models: does a rotation map A's vectors onto B's?
    Atr, Ate = P["A", "doc"]
    Btr, Bte = P["B", "doc"]
    out["same_text_no_map"] = top1(Ate, Bte)
    for n in (100, 400, 768, 1000, 1500):
        R, _ = orthogonal_procrustes(Atr[:n], Btr[:n])
        out[f"same_text_rotation_n{n}"] = top1(Ate @ R, Bte)
    W, *_ = np.linalg.lstsq(Atr, Btr, rcond=None)
    out["same_text_free_linear_all"] = top1(Ate @ W, Bte)

    # 2. task: docstring query -> code index
    out["native_A_doc_to_A_code"] = top1(P["A", "doc"][1], P["A", "code"][1])
    out["native_B_doc_to_B_code"] = top1(P["B", "doc"][1], P["B", "code"][1])
    R, _ = orthogonal_procrustes(Atr, Btr)
    out["cross_A_doc_rotated_to_B_code"] = top1(Ate @ R, P["B", "code"][1])
    Rb, _ = orthogonal_procrustes(Btr, Atr)
    out["cross_B_doc_rotated_to_A_code"] = top1(Bte @ Rb, P["A", "code"][1])
    out["chance"] = 1 / N_TEST
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
