# Model selection

## Contents
1. [Tiers, rank and complexity](#tiers-rank-and-complexity)
2. [Effort rules](#effort-rules)
3. [The cheapest-adequate rule](#the-cheapest-adequate-rule)
4. [The planner's own model](#the-planners-own-model)
5. [Worked examples](#worked-examples)
6. [Costs and calibration](#costs-and-calibration)

## Tiers, rank and complexity

- A **tier** is a named level (`small`, `medium`, `large` in the shipped policy), ordered from lowest to
  highest in `config/policy.yaml`. Every model in a `.models` file has one.
- A **rank** is a whole number: higher means stronger. Ranks must be comparable across ALL providers,
  because `high` effort and the evaluation judge compare models of different providers.
- A **complexity** (`low`, `medium`, `high`, `critical`) is the planner's honest rating of an agent's task.
  `complexity_min_tier` in the policy maps each complexity to the lowest adequate tier.

Tiers and ranks are your judgment; the pages of the providers do not state them.

## Effort rules

The effort applies to the whole plan. The rules are enforced by code, not by the planner.

| Effort | Allowed models | Who chooses | Rule |
|---|---|---|---|
| `low` | Eligible models whose tier is in `effort_tiers.low` | Code | Every agent, including the orchestrator, gets the cheapest allowed model |
| `medium` (default) | All eligible models | The planner, checked by the validator | Per agent: tier at or above the minimum for its complexity; the cheapest adequate model unless `upgrade_justification` explains why not |
| `high` | Eligible models whose tier is in `effort_tiers.high` | Code | Every agent gets the strongest allowed model |

Details of "cheapest" and "strongest":

- Cheapest = lowest total price (input plus output price per million tokens). If any price is unknown, or the
  currencies differ, prices cannot be compared and the lowest rank is used instead. Ties break by provider
  name, then model id.
- Strongest = highest rank. Ties break by provider name, then model id.
- If the effort allows no eligible model in the chosen providers, planning stops with a message naming the
  effort, the providers and the tiers. There is no silent fallback.
- For `low` and `high` the planner still decides agents, prompts, tools, topology and estimates; the code then
  overwrites the model of every agent, and the validator confirms it.

## The cheapest-adequate rule

For `medium` effort the validator checks each agent: its model's tier must be at or above the minimum tier for
its complexity. If a cheaper adequate model exists and the agent uses a pricier one, `upgrade_justification` is
required. When prices are unknown or in different currencies the check cannot be made, and the validator reports
the warning "cannot verify cost optimality" instead of an error.

## The planner's own model

`PLANNER_PROVIDER` selects the provider. The model is `PLANNER_MODEL_ID` if set (it must be eligible), otherwise
the highest-rank eligible model of that provider. The plan's notes say which model was used and why. The planner's
provider is independent of the providers chosen for the generated agents, but its credentials must be valid.

## Worked examples

Eligible models (fake names): `s-cheap` (small, rank 1, 1 / 2), `s-pricey` (small, rank 2, 5 / 9),
`m-1` (medium, rank 5, 3 / 6), `l-1` (large, rank 9, 10 / 30); policy: `effort_tiers.low = [small]`,
`effort_tiers.high = [large]`, complexity `high` needs tier `medium`.

- **low**: allowed `s-cheap` and `s-pricey`; total prices 3 and 14, so every agent gets `s-cheap`.
- **high**: allowed `l-1` only, so every agent gets `l-1`.
- **medium**, an agent of complexity `low`: adequate models are all four; the cheapest is `s-cheap`. Choosing `m-1`
  needs an `upgrade_justification`; without one the validator reports an error.
- **medium**, an agent of complexity `high`: adequate are `m-1` and `l-1`; the cheapest is `m-1`. Choosing `s-cheap`
  is an error (tier too low).
- **Unknown prices** (all `null`): "cheapest" falls back to lowest rank, so `low` picks the lowest-rank allowed
  model, and `medium` only produces the warning above.

## Costs and calibration

`cost = calls x (input tokens x input price + output tokens x output price) / 1,000,000` per agent, in the model's
currency. Calls and tokens are the planner's estimates (you can edit them), so the result is always labelled
"estimate". An unknown price makes the line "price unknown", leaves it out of the totals and marks them "partial".
Currencies are never added together. The evaluation estimate is cases x repetitions x the agents' estimates, plus
one judge call per rubric case priced like the entry agent's call on the judge model.

Not modeled: prices that depend on prompt length (for example higher prices above a long-context threshold), batch,
cached or fast-mode prices. For very long prompts the estimates are therefore low.

To calibrate the estimates, run the project with `--otel-out` (or read the traces an evaluation writes) and compare
the token counts in the spans with the estimates; the Strands template's spans carry `gen_ai.usage.prompt_tokens`
and `gen_ai.usage.completion_tokens`, and the Microsoft Agent Framework template emits its own GenAI usage
attributes (check a trace file for the exact names). The app does not record usage itself.
