# Evals

How archwright is tested (see `docs/skill-build-guide.md`, section 12).

1. `scenarios/` holds one file per scenario: the prompt and the rubric items that apply.
2. `baselines/` holds runs WITHOUT the skill, one file per agent and run.
3. `results/` holds runs WITH the skill installed in the working directory.
4. `baselines/SUMMARY.md` lists what failed without the skill; `results/SUMMARY.md` compares.

Run a batch (dev tool; calls the installed agent CLIs, which use your own accounts):

```bash
python3 tools/run_eval.py --variant baseline --agents codex,gemini --scenarios S-01,S-05 --run 1
python3 tools/run_eval.py --variant skill    --agents codex,gemini --scenarios S-01,S-05 --run 1
```

Each run happens in a fresh empty temporary directory. For `--variant skill`, the skill is copied
to `.agents/skills/archwright` inside that directory, which both Codex and Gemini CLI scan for
workspace skills. Runs are noisy: use at least two runs per scenario before drawing conclusions.
