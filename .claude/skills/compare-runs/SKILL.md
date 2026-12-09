---
name: compare-runs
description: Present a before-versus-after comparison of two solver runs. Use after any what-if, or when the planner asks "what changed between these two runs", "compare Nov and Dec", "is the new plan better".
---

# Compare runs

All arithmetic is done by `compare_runs` (deterministic Python). Quote its numbers; never recompute, round differently, or estimate.

## Rules
1. Compare the same plan mode only (Constrained with Constrained, Unconstrained with Unconstrained). The tool refuses mixed modes.
2. Lead with `headline`: fill % and shortfall before and after, with the sign of the change.
3. Then in this order: lost units by cause (RM/PM orange, capacity purple, data/other rose), by month, SKUs at 0 days by month, additional MP peak by plant, overtime person-hours, validation checks that changed. With full runs also the top SKU loss changes and bottlenecks new, cleared, still limiting.
4. A preview run has no cause buckets and no bottleneck list: say "preview: causes not available" and offer a full run. Never state a cause from a preview.
5. If Unconstrained moved after a material-only change, flag it: it should not.
6. Say what the two runs differ in: the input files (names, versions) and the approved change set id with its `old -> new` values. Say whether either input is SYNTHETIC.
7. Explain each number's source (sheet and row, or "preview computed from the solver's result").
8. Close with what was not verified (not opened in Excel; open planner assumptions with Confirmed = N, including the what-if's own `WHATIF_<id>` row) and the next step.
