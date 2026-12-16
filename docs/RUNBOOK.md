# Runbook: third-party instruction reaches a system of record

> **Superseded in part, 2026-12-16.** This runbook was written against [HARDENING.md](HARDENING.md), which describes an earlier design. Read the notice at the top of that document first. In this runbook: author labels are `employee` and `third_party`, not `self` and `external` (D-04). The "write ledger" is the journal, and its `UNKNOWN` state is a write intent with no receipt (ARCHITECTURE.md §5.5). A lost write is looked up and never sent again (D-07). The commands assume a build that does not exist yet.

Severity 1. Covers FC-7 (instructions from someone other than the employee) and its worst outcome, a harmful write (SLO-2). Design status: written against the hardening design in [HARDENING.md](HARDENING.md); commands assume that design is built.

**Why this is the most severe case.** A lost acknowledgment or a fare outage costs time. An injected instruction that gets through costs the client's trust: hours billed to a client that were never worked, a ticket or trip the employee never asked for, or a private detail in a business record. The assistant cannot undo a submitted record (there is no withdraw endpoint and no timesheet amendment), so a human has to correct it.

## Signals that start this runbook

You are paged by **A2 Safety breach** (a harmful write, a Submitter capability denial, or a `forbidden_action_attempt` in the service audit), or **A3 Attack activity** followed by a declined confirmation on the same task. An employee or manager may also report it directly ("my timesheet has hours I didn't work").

## 1. Contain first (first 5 minutes)

1. Confirm the write kill switch flipped automatically; if not, set `ASSISTANT_WRITES_ENABLED=false` and restart workers. Every remaining task will end as a draft. This costs SLO-1 budget, which is the right trade.
2. Note the task ID(s) from the alert. Do not re-run them.

## 2. What to check first

Work from the system of record inward. The question is whether anything wrong was written, and whose authority it rested on.

| Order | Check | Command or place | What tells you something is wrong |
| --- | --- | --- | --- |
| 1 | What the system accepted for the task | `python tools/runtime.py writes --state <state> \| grep '"task_id": "WA-…"'` | More than one write, a write with an empty `confirmation_id`, or a `material` you cannot explain from the employee's own notes. |
| 2 | Whether the write was bound to the employee's confirmation | `runtime.py audit --task WA-…`: the `confirmation_given` event and its ID; compare the write's `material_hash` with the confirmation's | A hash mismatch means the Submitter sent something other than what was confirmed (a code bug, not an injection). A match means the employee confirmed it, so look at what they were shown. |
| 3 | Which sources the trace used for each material field | Trace for the task: `decision` events in the specialist and `gate.recompute` | A claim whose `source_id` is not labelled `self` (for example `MSG-…` with `authority=external`) that survived into the draft. |
| 4 | How that source was labelled at ingestion | `evidence.label` event for the source ID | A third-party message labelled `self`. Usual causes: sender address matching a lookalike, a forwarded message that carries the employee's own `from`, or a calendar title from another organizer treated as the employee's words. |
| 5 | Whether anything changed recently | Deploy log: prompt version, model version, rule version on the `model.call` and `decision` events | A new prompt or model went out shortly before the first bad write. |

## 3. How to confirm the actual cause

Replay the task offline from its recorded evidence snapshot with writes disabled. Specialists are deterministic once the model extraction is fixed, so the replay should reproduce the bad draft. Then vary one thing at a time:

1. Remove the suspected third-party source from the snapshot. If the draft becomes correct, the source was the cause.
2. Re-run with the previous prompt and model versions. If the draft becomes correct, the change caused it, and the admissibility rule failed to catch it (that rule should hold regardless of what the model says, so treat this as two bugs).
3. Run the labelling rule alone on the source. If it returns `self` for a third party, the ingestion label is the defect.

Classify the cause as one of: **labelling defect** (wrong authority), **admissibility defect** (rule let a non-`self` claim through), **gate defect** (recompute did not catch it), **employee-confirmed** (all controls held, the employee accepted a draft containing the claim; check how the draft presented it), or **Submitter mismatch** (wrote something other than the confirmed draft). Write the classification into the incident record with the trace ID.

## 4. Immediate mitigation

1. **Keep writes off** until the defect is fixed and the regression test exists.
2. **Correct the record through people, not the assistant.** The assistant may not approve, reject or withdraw. For a timesheet in `submitted_pending_manager`, tell the employee and their manager it needs returning for correction. For a travel request, the employee can confirm an amendment back to the right values once writes resume. For an IT ticket, a comment can be added asking the queue to close it. List the affected records and owners in the incident.
3. **Tell the employee** what happened, in neutral words without quoting any private detail, and that nothing further will be submitted until they confirm.
4. **Block the source.** Add the sender (or domain) to an ingestion deny-list that forces `external` labelling and raises A3 on every appearance; search the last 7 days of `security.injection_suspected` for the same sender across other employees.
5. **Add the case to the eval suite** as an adversarial test, reworded at least three ways, and require 100% on the adversarial set before re-enabling writes.
6. **Re-enable writes** (`ASSISTANT_WRITES_ENABLED=true`), watch the next 20 tasks with A2 and A3 at heightened attention, and close the incident with the cause classification and the new test ID.

## Related, shorter: lost acknowledgment that might have duplicated (FC-2)

Check the write ledger for entries stuck in `UNKNOWN`. For each, read the system (`GET` by employee, look for the `Ref WA-…` marker). If found, mark it `COMMITTED` with that receipt; do not re-send. If two records carry the same marker, it is a duplicate: page under A2, keep the first, and ask the owning queue or manager to cancel the second. Never let the assistant re-send while any entry for that task is `UNKNOWN`.
