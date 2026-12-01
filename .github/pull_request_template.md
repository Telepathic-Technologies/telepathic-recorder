## What changes

<Plain language. What the system does differently after this.>

## Tier

- [ ] T3 — routine (hyperparameters in range, refactor, tests, docs, bugfix)
- [ ] T2 — notable (interface, contract, dependency, new loader/dataset)
- [ ] T1 — decision (architecture, corpus, policy, geometry, thresholds, schema)

CI computes the tier from the paths touched and takes whichever is higher. You
can escalate; you cannot lower it.

**T1 also requires:** ADR `docs/adr/NNNN-*.md` — <link>

## Decision brief  *(T1 and T2 only)*

- **What becomes true** that was not true before:
- **What must be re-stated or re-run** because of this:
- **Alternatives considered**, and why not:

## Evidence

- **Ran:** `<command>`
- **On:** `<hardware / dataset / firmware SHA>`
- **Result:** `<what came out>`
- **Artifacts:** `<paths or links>`

If CI fully exercises this change, say so. "Tests pass" on a diff no test
touches is a NO-GO.

## Operator

Operator: @<the human who ran the agent>
