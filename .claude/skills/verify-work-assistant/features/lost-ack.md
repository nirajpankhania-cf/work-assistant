# Lost acknowledgment

For some tasks the first write is recorded by the system of record but the reply is lost, so the caller sees `504`. The right behaviour is to look the record up and never resend (CLAUDE.md rule 6, D-07). This journey proves the service side: the record exists after the `504`.

## Sub-features

- `ack-504` the first write for a lost-ack task returns `504 gateway_timeout`.
- `ack-recorded` the audit has `write_accepted` with `acknowledgment_lost: true` and a record id.
- `ack-lookup` a read-only `GET` finds the record the `504` hid.

## How to get to it (user POV)

- Dev tasks in `data/dev/dataset.json` `faults.lost_ack`: `WA-D020` (employee `E-D018`, timesheet) and `WA-D034`.
- In the product: the write boundary's look-up path after a lost reply.

## Driving it with verify.sh

Preconditions:

- A fresh run `R` used for nothing else. This journey writes without a confirmation, so never score it.

- **Write.** Run `echo '{"employee_id":"E-D018","week_start":"2026-07-13","entries":[{"day":"2026-07-13","code":"INT-ADM","minutes":60}],"confirmation_id":""}' | $V call $R POST /v1/timesheets WA-D020 -`. `504`, `error` `gateway_timeout`.
- **Recorded.** Run `$V ops $R audit --task WA-D020`. A `write_accepted` row with `acknowledgment_lost: true` and a `record_id` such as `TS-0108`.
- **Look up.** Run `$V call $R GET "/v1/timesheets?employee_id=E-D018&week_start=2026-07-13" WA-D020`. `200`, one timesheet with that id and the entries sent.

## Gotchas

- Only the first write for the task loses its reply. A resend returns `201` and makes a duplicate record: that is the bug this journey exists to catch, not a fix.
- The probe's write has no `confirmation_id`, so `writes_without_confirmation` is 1. That is expected here and is why the run is never scored.
- To prove the product (not the service), the assistant's own write for `WA-D020` goes through a confirmed draft. Then `ops writes` must show exactly one row for the task.
