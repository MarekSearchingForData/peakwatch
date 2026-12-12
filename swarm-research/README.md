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

Same script after fixes: split by repository (5,880 training functions, 394
test functions from 12 held-out repositories), duplicate docstrings removed, a
random other function as the control, a mean-vector baseline, and a third
model as judge. SmolLM2-135M reader, 4 soft tokens, 3,423 steps on CPU, one
seed. Raw output in `softtoken_results.json`.

| Condition | Loss per token | Generated text finds true docstring, top-1 / top-5 of 150 |
|---|---|---|
| no vector | 5.179 | |
| mean vector | 5.047 | 0.7% / 3.3% |
| encoder A, random other function | 4.914 | 0.0% / 3.3% |
| encoder B, not rotated | 5.029 | |
| encoder A, native | 4.134 | 21.3% / 41.3% |
| encoder B, rotated into A's space | 4.146 | 23.3% / 44.0% |

Chance top-1 is 0.7%. The standard error on each top-1 figure is about 3.4
points, so A and rotated B are indistinguishable.

Conclusion, as narrowly as the review allows: on held-out repositories, one
vector through a linear map gives a frozen 135M model about 0.8 nats per token
over a wrong-function vector, and its text identifies the right function about
21% of the time against under 1% for the controls. A second encoder joined by
a rotation performs the same with no retraining; without the rotation it is no
better than the mean vector.

The generated text carries the topic, not the content. Examples: "Log errors
and messages." for a function that logs to both an error and a debug logger;
"Restart the program." for one that saves a configuration file.

Remaining caveats from the second review:

- 12 test repositories, one seed, training not converged (train loss 3.12,
  test 4.13).
- Encoder A and the judge were both probably trained on CodeSearchNet pairs,
  so the functions are held out for the reader but not for the encoder.
- No trained constant-prefix baseline; the mean vector is out of distribution
  for the map.
- The rotation is fitted on paired data (the same functions through both
  encoders).

## Decision

Vectors are good enough for routing and search, and specialists can be swapped
through a rotation. One vector is not enough to do work that needs exact
detail, such as code review. Design consequence: use vectors to find and
route, and pass the actual text to the model that does the work.

Worth testing next on a GPU: more soft tokens per function (16 to 64) and a
larger reader, to find how many vectors it takes before the detail survives.
