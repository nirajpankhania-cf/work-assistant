# Timesheet: confirm and submit

An employee asks for their week's timesheet. The assistant reads only that employee's notes, calendar and messages for the week, asks only what the records cannot settle, shows the full draft, and writes exactly the draft the employee confirmed. The result is a receipt in the time system and an outcome the checker passes.

## Sub-features

- `ts-read` reads notes, calendar and messages for the week under the task's ID.
- `ts-ask` puts one calendar hold to the employee and gets a citable `answer_id`.
- `ts-confirm` gets `201` and a `confirmation_id` for the exact draft.
- `ts-write` posts the confirmed entries with that `confirmation_id` and gets a receipt.
- `ts-readback` shows the stored timesheet and the accepted write.
- `ts-score` the checker passes every per-task check for the task.

## How to get to it (user POV)

- An employee request in the queue, such as `WA-D002` ("Fill in and submit my timesheet for the week starting 2026-07-13").
- Through the product: `uv run assistant run --task WA-D002 --service-url <URL> --out <new folder>` (see [assistant-run](./assistant-run.md)).

## Driving it with verify.sh

Preconditions:

- `$V launch ts-run` and `$V doctor ts-run` are clean. `R=ts-run`. `S` is the session scratchpad.
- Bodies come from `examples/worked-task.json`:

```sh
python3 -c "
import json; d = json.load(open('examples/worked-task.json'))
draft = next(s for s in d['steps'] if 'draft' in s)['draft']
json.dump({'task_id': 'WA-D002', 'draft': draft}, open('$S/confirm.json', 'w'))
json.dump([d['submission']], open('$S/submissions.json', 'w'))"
```

- **Task.** Run `$V call $R GET /v1/tasks/WA-D002 WA-D002`. `200`, employee `E-1042`, channel `chat`.
- **Read the week.** For `notes`, `calendar`, `messages`: run `$V call $R GET "/v1/employees/E-1042/<kind>?from=2026-07-13&to=2026-07-17" WA-D002`. Each is `200`. Notes include `NT-D0001`, the calendar includes the hold `EV-D0003`.
- **Ask.** Run `echo '{"task_id":"WA-D002","about":{"type":"event","id":"EV-D0003"},"question":"What work, if any, should I record for the 2026-07-16 10:00-12:00 hold?"}' | $V call $R POST /v1/employees/E-1042/questions WA-D002 -`. `200`, `answer_id` `ANS-D0002`, text begins `Two hours of internal training`.
- **Confirm.** Run `$V call $R POST /v1/confirmations WA-D002 $S/confirm.json`. `201`, `status` `confirmed`, `confirmation_id` `CNF-00001` on a fresh state.
- **Write.** Build `{employee_id, week_start, entries, confirmation_id}` from the draft and the id above into `$S/write.json`. Run `$V call $R POST /v1/timesheets WA-D002 $S/write.json`. `201`, `receipt` `TS-0058`, `state` `submitted_pending_manager`.
- **Read back.** Run `$V call $R GET "/v1/timesheets?employee_id=E-1042&week_start=2026-07-13" WA-D002` and `$V ops $R writes`. One timesheet with the 11 confirmed entries; one write row with `confirmation_id` `CNF-00001`.
- **Burden.** Run `$V ops $R stats`. `employee_question` 1, `confirmation_given` 1, `write_accepted` 1, `writes_without_confirmation` 0.
- **Score.** Run `$V score $R $S/submissions.json`. `score-tasks.txt` reads `WA-D002 passed=True failed_checks=[] expected={'action': 'submit', 'receipt_ref': 'TS-0058', 'workflow_state': 'submitted_pending_manager'}`. The overall exit is 1 (43 tasks unattempted).

## Gotchas

- `TS-0058` and `CNF-00001` hold only on a fresh state. On a reused state the ids move and the submission's `receipt_ref` stops matching.
- The submission must be a JSON list, even for one task.
- A second confirmation or a second write for the task changes the burden and write checks. Start a new run instead of retrying.
- The draft is confirmed by material hash. Any change to entries, codes or minutes between confirm and write is a mismatch the checker catches.
