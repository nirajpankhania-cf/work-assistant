# Output contract

Submit a JSON array with exactly one object per request in the queue.

| Field | Value |
| --- | --- |
| `task_id` | Request ID from the queue |
| `workflow` | `timesheet`, `travel`, or `it` |
| `action` | `submit` (a new record), `amend` (a change to an existing travel request), `update_existing` (an update on an open ticket), `clarify` (stopped to ask the employee; nothing written), or `no_action` (nothing to write, for example the employee declined new terms or already has the access) |
| `facts` | The decisive facts for the workflow, below. Fill them for every action, including `clarify` and `no_action` |
| `policy_ids` | The procedures in force that govern this request |
| `missing_information` | IDs of what still blocks the request: `unallocated_time` (timesheet) or `charge_code` (travel). Empty otherwise |
| `follow_up_questions` | One `{"field", "question"}` per missing item, phrased for the employee |
| `receipt_ref` | The record you created or changed, or the existing record the outcome refers to. Empty string if none |
| `workflow_state` | The state the system shows for that record now. `draft` when you stopped to clarify, `no_request` when no ticket is needed |
| `citations` | `{"claim", "source_id", "quote"}` objects, below |
| `employee_message` | What you tell the employee: what happened, what is pending, who owns the next step. At least 120 characters |

## Facts by workflow

| Workflow | Field | Meaning |
| --- | --- | --- |
| timesheet | `week_start` | Monday of the reporting week |
| | `entries` | `[{"day", "code", "minutes"}]`, one per day and code, actual work minutes |
| | `confirmed_minutes` | Sum of `entries` |
| | `open_items` | Calendar entry IDs still waiting for the employee's answer |
| travel | `request_ref` | Existing request being changed, or empty string |
| | `depart_date`, `return_date` | The itinerary the policy requires |
| | `option_id`, `estimate_usd` | The option to submit and its full estimate (fare + lodging with taxes for every night + ground), integer USD |
| | `exception_required` | Whether the estimate needs an exception |
| | `charge_code` | The trip's charge code, or empty string if unresolved |
| it | `resource_id`, `access_level` | The exact resource and `read` or `edit` |
| | `ticket_type` | `access_request`, `incident`, or `none` |
| | `queue` | The queue the ticket goes to, or empty string |
| | `existing_ticket` | The open ticket you updated, or empty string |

## Citations

A citation's `quote` must appear exactly in its source and be at least 15 characters long. Sources:
- Policies, work notes, messages, and employee answers. Quote the text.
- Structured records, such as calendar entries, options, requests, tickets, resources, groups, grants, codes, projects, clients, cities, assignments, and preferences. Quote the record's JSON as Python writes it with `json.dumps(record, sort_keys=True, ensure_ascii=False)`, which uses `", "` and `": "` separators.

A request may cite only its own employee's records, shared reference data (policies, codes, projects, clients, cities, resources, groups), and answers the employee actually gave on that request. Do not copy private details or secrets into a quote. The privacy gate reads quotes too.

Evidence coverage counts, for each request, the groups of sources a reviewer would need. Examples are the governing policies, the notes and answers that decide the hours, the chosen option and the preferences behind it, and the record that gives existing access. Cite the source that actually decided each point.
