# Swarm research

Small CPU experiments for a "vector bus" between separately trained models.
This folder is unrelated to the rest of the repository and is meant to move to
its own repo.

## Setup

```bash
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install torch --index-url https://download.pytorch.org/whl/cpu
uv pip install sentence-transformers datasets scipy
```

## 1. One rotation between two encoders (`rotate.py`)

Question: can two unrelated embedding models exchange vectors through a single
orthogonal map?

```bash
python rotate.py sentence-transformers/all-mpnet-base-v2 BAAI/bge-base-en-v1.5
```

Data: 2,500 Python functions with docstrings from CodeSearchNet (1,500 to fit
the rotation, 1,000 held out). Inputs truncated to 96 tokens. One run, CPU.

Same docstring embedded by both models; A's vector, rotated, must find B's
vector among 1,000 candidates (chance 0.1%):

| Pairs used to fit | Top-1 |
|---|---|
| no rotation | 0.1% |
| 100 | 54.4% |
| 400 | 83.4% |
| 768 | 86.6% |
| 1,000 | 87.2% |
| 1,500 | 88.4% |
| 1,500, unconstrained linear map | 84.7% |

Docstring query against a code index (top-1 of 1,000):

| Query model → index model | Top-1 |
|---|---|
| A → A (native) | 59.6% |
| B → B (native) | 69.7% |
| A rotated → B index | 53.4% |
| B rotated → A index | 59.5% |

Notes:

- A first attempt with `all-MiniLM-L6-v2` and `bge-small-en-v1.5` matched 71%
  with no rotation at all, which suggests a shared ancestor. That pair is not a
  test of independently trained models and was discarded.
- Both encoders here were trained with similar contrastive objectives. Models
  trained very differently may align less well.
- Retrieval only. This does not show that a generating model can read the
  vectors; `softtoken.py` tests that.

## 2. A language model reading vectors (`softtoken.py`)

Question: can a frozen small language model write a function's docstring when
it sees the function only as one vector, and can the encoder then be swapped
for an unrelated one through a rotation, with no retraining?

```bash
python softtoken.py sentence-transformers/all-mpnet-base-v2 BAAI/bge-base-en-v1.5 25
```

Results are written to `softtoken_results.json`.

### Run 1 (superseded: flawed evaluation)

SmolLM2-135M reader, 4 soft tokens, 3,285 training steps on CPU, one seed.
Raw output in `softtoken_results_v1.json`.

| Condition | Loss per token | Generated text finds true docstring, top-1 / top-5 of 150 |
|---|---|---|
| no vector | 5.109 | |
| encoder A, native | 3.769 | 19.3% / 47.3% |
| encoder B, rotated into A's space | 3.795 | 18.0% / 45.3% |
| encoder B, not rotated | 4.632 | |
| encoder A, neighbouring function's vector | 4.197 | 2.0% / 14.7% |

An independent review found these problems with the evaluation:

- The wrong-function control used the adjacent test item, and 240 of 300
  adjacent items come from the same file, so the control was too strong.
- The split was by position, not by repository: 137 of 300 test items share a
  repository with training items and 14 test docstrings appear in training.
- The judge for generated text was encoder A itself.
- "No vector" is not a fair baseline, because the trained map also learns a
  generic docstring-style prefix.
- The generated text is on topic but not correct.
- Both encoders are BERT-family and encoder A was probably trained on
  CodeSearchNet, so "unrelated encoders" is overstated.
- One seed, and training had not converged.

What run 1 supports: the vector carries function-specific signal that the
reader uses, and a rotation from the second encoder loses almost none of it.
It does not show correct docstrings or generalisation to unseen repositories.

### Run 2

Same script after fixes: split by repository, duplicate docstrings removed, a
random other function as the control, a mean-vector baseline, and a third
model as judge. Results are appended below when the run finishes.
