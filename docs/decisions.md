# Decision records

Record why you chose one model, library, or paper over the alternatives, pin the facts the choice rests on, and get the decision back for review when those facts change.

## Recording a decision

```text
devos decide "Use VectorKit over FastIndex" --for ID --against ID \
    [--evidence CLAIM ...] [--evidence-against CLAIM ...] [--local "Benchmark: 41 s for 1M vectors"] \
    [--context "What problem it answers"] [--outcome "Why"]
devos decisions claims ITEM                     # claims of an item you can pin, with source and date
devos decisions evidence ID --add CLAIM [--against] [--note TEXT]
devos decisions evidence ID --local TEXT [--against]
devos decisions evidence ID --remove CLAIM
devos decisions option ID ITEM --chosen | --rejected | --remove
devos edit ID --name/--description/--body      # title, context, and why keep their history
```

In the web app, use **Record a decision** on the Decisions page, or **Record why** on any item (the item starts as the chosen option). On a decision, **Pick evidence** lists the claims of its chosen and rejected items, or any other item, with value, source, and date. On an item's Evidence tab, **Cite in a decision** pins one claim to an existing decision.

**Evidence is pinned by claim ID.** When a source value changes, the old claim is superseded but kept, so the decision always shows what it was based on, next to today's value.

**Your own evidence** (a benchmark you ran, a conversation, a constraint) is a manual claim on the decision itself, so it is still evidence with an actor and a date.

## When a decision is flagged

Flags are set in the same transaction that records a change in the [change inbox](changes.md):

- A change whose old claim is pinned evidence flags the decision.
- Any recorded change to an item the decision chose or rejected flags it, major or minor (Abhinav's choice, 2026-12-11). Volatile counters such as stars, forks, downloads, and likes never produce changes, so they never flag.
- Retired decisions are never flagged.

A flagged decision has status `needs_review`, shows each change that flagged it, and is counted on the Decisions item in the sidebar. The change itself, in the Inbox, links to the decisions it flagged.

```text
devos decisions [--needs-review | --all] [--entity ID]
devos decisions show ID          # options, evidence (with what changed), and why it needs review
devos decisions reaffirm ID      # still right: pin the current version of changed evidence, clear flags
devos decisions retire ID        # keep the record, stop flagging; reaffirm makes it active again
```

Reaffirming follows each changed claim through the recorded changes to its current version and pins that; the replaced claim ID is kept on the evidence row. Evidence removed from its source stays pinned so you can see what it was.

## Agents (MCP)

`get_decision(decision_id)` returns the decision, chosen and rejected items, and each evidence claim as a fact with `evidence_role` and `pin` (`pinned`, or `current` when the source has changed since). `decisions_for(entity_id)` lists decisions that chose, rejected, or cite an item. Both are read-only.

## Storage

Schema 5 (migration `005_decisions.sql`) adds the `decision` entity type, the `decided_for` and `decided_against` relations, and three tables: `decision_evidence` (pins), `decision_state` (status, the first change that flagged it, last review), and `decision_flags` (each change that flagged a decision, and when it was cleared). Merging entities re-points pins to the surviving claims, and merging two decisions combines their evidence. `devos export` includes the three tables. Schema 4 vaults upgrade with a backup.

API: `GET/POST /api/decisions`, `GET/PATCH /api/decisions/{id}`, `POST /api/decisions/{id}/status` (reaffirm or retire), `PUT /api/decisions/{id}/options`, `DELETE /api/decisions/{id}/options/{entity}`, `POST /api/decisions/{id}/evidence`, `POST /api/decisions/{id}/local-evidence`, `DELETE /api/decisions/{id}/evidence/{claim}`, `GET /api/entities/{id}/evidence-options` (the evidence picker), and `GET /api/entities/{id}/decisions`.
