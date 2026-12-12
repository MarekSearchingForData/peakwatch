# Handoff: swarm research

Context for a new session picking this work up on the local PC.

## Goal

Find a practical way to run useful AI work on modest or older hardware by
combining small specialised models, storage, and parallelism, instead of one
large model. First workload: code generation and review, run as a batch queue
where slow is acceptable.

Working rules agreed with the user:

- Rudimentary experiments only: one question each, a number against a control.
- Short scripts, few comments, no building ahead of results.
- Every evaluation gets an independent review from other agents before it is
  called a finding. On the PC that means the herdr room seats (codex for
  ChatGPT, agy for Gemini, kilo, cline, opencode).
- Each result ends in a decision: continue, change approach, or drop.

## Hardware on the PC

i5-13600K, 64 GB DDR5, Radeon RX 9070 XT (16 GB), Windows. AMD GPU, so
CUDA-only code needs ROCm under WSL, a Vulkan build, or CPU.

## Architecture being tested

1. Specialists: tiny single-job models (parse, embed, classify, route), CPU.
2. Mid tier: a 9B to 24B model on the GPU, batched.
3. Heavy tier: a large mixture-of-experts model with experts in RAM; later a
   layer pipeline across machines.
4. Storage: retrieval index and saved contexts on NVMe.
5. Verifier: compiler, tests, and a second model pass.

The current research thread is a "vector bus": specialists pass vectors, not
text, and any specialist can be swapped by fitting one rotation.

## Results so far

See README.md. In short: two unrelated encoders exchange vectors through one
rotation at 88% top-1 (chance 0.1%), fitted on a few hundred shared examples.

`softtoken.py` shows a small frozen language model can read those vectors,
but only for the gist: its text identifies the right function about 21% of
the time (controls under 1%), and a rotated second encoder does the same.
Detail does not survive one vector. Decision: vectors for routing and search,
text for the model that does the work.

## Open questions, in order

1. How many soft tokens per function (16 to 64) and how large a reader does
   it take before detail survives? Needs a GPU.
2. Add a trained constant-prefix baseline and three seeds.
3. Repeat on code outside CodeSearchNet, with an encoder not trained on it.
4. Baseline to beat: the same task with plain text retrieval.

## Review brief for other agents

Give the reviewer the script and its raw JSON output, not the conclusions, and
ask: Is the control fair? Is there leakage between training and test data?
Does the metric measure what is claimed? What is the cheapest experiment that
would overturn the result?
