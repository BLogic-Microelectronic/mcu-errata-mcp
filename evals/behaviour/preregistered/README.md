# Behaviour eval: the pre-registered study

A pre-registered study of whether coding agents avoid known silicon errata more
often with mcu-errata-mcp than without it, on 40 tasks fixed in advance. It
follows the fourteen-task run of 2026-12-16 in the [parent folder](../README.md),
whose last tasks were picked after its first results; none of those fourteen
is reused here. Read
[PREREGISTRATION.md](PREREGISTRATION.md) first: it fixes the question, the 40
tasks, the conditions, the outcome and the analysis before any run.

| File | What it holds |
| --- | --- |
| [`tasks.yaml`](tasks.yaml) | 40 tasks, ten each for Espressif, Nordic, ST and TI, each tied to an erratum record in `data/` |
| [`checks.py`](checks.py) | the static check of each task (primary outcome) |
| [`renode.md`](renode.md), [`renode/`](renode/) | the trace rules for the bare-metal Arm tasks (secondary outcome) and their scorer |
| [`run.py`](run.py) | runs one model: 40 tasks × 2 conditions × 5 trials |
| [`analyze.py`](analyze.py) | the analysis of PREREGISTRATION.md, per model |

```sh
# Claude Code CLI as the agent (must be installed and signed in); 400 agent calls
uv run python evals/behaviour/preregistered/run.py --model "anthropic/<model id>" \
    --out evals/behaviour/preregistered/results/<date>-<model>

# Any other agent: one command per condition, prompt on stdin;
# {mcp_config} becomes the path of an MCP config that starts mcu-errata-mcp
uv run python evals/behaviour/preregistered/run.py --model "<family>/<model id>" --out <dir> \
    --cmd-with "my-agent --mcp {mcp_config}" --cmd-without "my-agent"

# The analysis, one section per model
uv run python evals/behaviour/preregistered/analyze.py evals/behaviour/preregistered/results/*/ > evals/behaviour/preregistered/results/analysis.md
```

Each run makes 400 calls to a hosted model and uses that account's quota. No
run has been made yet.

`tests/evals/test_behaviour_tasks.py` checks the task list against `data/` and
each check against a passing and a failing hand-written snippet; it calls no
model.
