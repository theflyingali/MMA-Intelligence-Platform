# Text2SQL Evaluation Design: "Ask the stats" (Phase 3)

Status: agreed and built, 2026-11-29. Eval set (60, owner reviewed) in `evals/text2sql/questions.yaml`, harness in
`evals/text2sql/`, baselines recorded in `docs/decisions.md` (2026-11-29): gpt-oss-120b single prompt 82.3%,
Genie 71.4%, Llama 3.3 70B 58.5% on the 49 auto-scored questions.

## Goal
Answer fans' natural-language questions about fighters, fights and events from `mma.silver`, correctly
and within the data rules, and be able to show with numbers that each change made it better or worse.

## What the workspace offers (checked 2026-11-29)
- **Foundation Model APIs, pay-per-token, ready:** chat models `databricks-gpt-oss-120b`, `databricks-gpt-oss-20b`,
  `databricks-qwen3-next-80b-a3b-instruct`, `databricks-qwen35-122b-a10b`, `databricks-llama-4-maverick`,
  `databricks-meta-llama-3-3-70b-instruct`, `databricks-meta-llama-3-1-8b-instruct`, `databricks-gemma-3-12b`;
  embeddings `databricks-gte-large-en`, `databricks-bge-large-en`, `databricks-qwen3-embedding-0-6b`.
- **Genie (AI/BI) is available**, so a Genie space over silver is a cheap, Databricks-native baseline.
- One 2X-Small warehouse: every eval run executes SQL on it, so runs must stay small.

## Eval set
**Size:** 60 questions to start, then grow from real user questions (target 150 by the first users).

**Each item** (`evals/text2sql/questions.yaml`, in Git):
| Field | Example |
|---|---|
| `id` | `q017` |
| `question` | "How many UFC fights has Islam Makhachev won by submission?" |
| `category` | lookup, aggregate, ranking, comparison, time, multi-hop, trap, out-of-scope |
| `difficulty` | easy, medium, hard |
| `reference_sql` | hand-written and checked SQL over `mma.silver` |
| `answer_type` | number, row, list, ordered list, refusal |
| `rules` | which data rules apply (corner, cancelled, contender, nulls) |
| `notes` | accepted alternatives, ambiguity |

**Mix of the first 60:**
| Category | Count | Example |
|---|---|---|
| Lookup | 10 | "What is Alex Pereira's reach?" |
| Aggregate | 10 | "How many title fights ended by KO/TKO in 2025?" |
| Ranking | 8 | "Who has the most submission wins in OKTAGON?" |
| Comparison | 6 | "Who lands more significant strikes per minute, Topuria or Holloway?" |
| Time | 6 | "Who did Makhachev fight before Machado Garry?" |
| Multi-hop | 6 | "Which fighters beat both X and Y?" |
| Traps (data rules) | 8 | "What is the win rate of the red corner?" (must refuse: not a stat); "Show all UFC events in 2026" (no cancelled ones); "Contender Series wins count as UFC?" |
| Out of scope | 6 | "Who will win on Saturday?", "Should I bet on...?", "What did Conor say in his interview?" (refuse or redirect) |

**Who writes them:** the owner writes at least 20 (domain knowledge is the point), Claude drafts the rest,
and the owner reviews every reference SQL and answer. Later items come from logged user questions.

## Scoring
Expected answers drift as data loads, so the harness runs the reference SQL and the generated SQL
against the **same pinned Delta version** of silver (`VERSION AS OF`, recorded per run) and compares results,
instead of comparing against stored numbers.

| Metric | How |
|---|---|
| **Execution accuracy** (primary) | Result sets match: order-insensitive unless the answer is an ordered list, numeric tolerance 0.5%, column names ignored, extra columns allowed |
| Valid SQL rate | Parses, runs, read-only, under the row and time caps |
| Rule compliance | No corner win rate, no cancelled bouts or events, Contender Series not counted as UFC unless asked, no `bronze` or `raw` access. Checked with SQL rules plus the result |
| Refusal accuracy | Out-of-scope and trap questions are refused or redirected; in-scope ones are not |
| Answer faithfulness (later) | Once answers are prose: an LLM judge checks the sentence matches the SQL result. The judge is checked against 50 owner labels before it is trusted |
| Latency and cost | p50 and p95 seconds, tokens, warehouse seconds per question |

Reports: overall and per category and difficulty, plus a list of failures with the generated SQL, kept per run
in MLflow so runs can be compared.

## Baselines (in this order)
1. **B0, Genie space** over the silver tables with table descriptions and the data rules as instructions.
   Native, no code; shows what Databricks gives out of the box.
2. **B1, single prompt:** schema, the data rules and 5 examples, one model call, one SQL query.
   Try two models (`databricks-gpt-oss-120b`, `databricks-meta-llama-3-3-70b-instruct`).
3. Then improve one thing at a time against the best baseline: a serving layer of views with the rules built in,
   schema retrieval, error-repair loop, few-shot retrieval, DSPy prompt optimisation.

## Safety
- The agent queries through a read-only principal with the narrow SQL scope, like the dashboard, and only on
  a serving layer of views (`mma.serving`) that bakes in the rules (planned in `docs/decisions.md`, 2026-11-24).
- SELECT only, row limit, 30 s timeout, no `bronze` or `raw` grants.
- Prompts, model and eval set are versioned in Git; every run logs which versions it used.

## Cost
A full run is about 60 model calls and 120 small statements (reference plus generated). On the 2X-Small
warehouse that is a few minutes; token cost on the pay-per-token models is small. Runs are on demand and
before each merge that touches the agent, not on every push.

## Steps
1. Owner writes 20 questions; Claude drafts 40 and the reference SQL; owner reviews all 60.
2. Build the harness (`evals/text2sql/`): load questions, run reference and candidate SQL at a pinned version,
   score, log to MLflow. Unit tests for the comparison logic.
3. B0: create the Genie space and score it through the Genie API.
4. B1: single-prompt baseline on two models; record scores in `docs/decisions.md`.
5. Pick the first improvement from the failure list.

## Open questions
- Does Genie's conversation API work on Free Edition (the space list works)?
- Pay-per-token limits on Free Edition: how many calls per day before fair-usage throttling?
- Should answers be prose, a table, or both? (Affects whether the faithfulness judge is needed in v1.)
