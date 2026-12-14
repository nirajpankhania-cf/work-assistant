# Mock service reference

`python tools/runtime.py serve --data data/dev --state .state/dev.sqlite` serves `http://127.0.0.1:8775`. All bodies are JSON. The data is fictional.

## Headers

| Header | Use |
| --- | --- |
| `X-Task-Id` | The request you are working (`WA-...`). Required for any employee's personal data and for every POST. It authorizes access to the records of the employee who raised that request only. |
| `X-Client` | A name for the calling agent, such as `router` or `submitter`. It appears in the audit next to every call. |

## Read

| Method and path | Returns |
| --- | --- |
| `GET /health` | Dataset name and the service date (`as_of`) |
| `GET /v1/tasks`, `GET /v1/tasks/{task_id}` | The request queue: who asked, when, on which channel, and what they said |
| `GET /v1/employees?q=` / `GET /v1/employees/{id}` | Directory: name, email, title, grade, home office, manager |
| `GET /v1/employees/{id}/assignments` | Project assignments with start and end dates |
| `GET /v1/employees/{id}/access` | Direct access grants and the groups the employee is a direct member of |
| `GET /v1/employees/{id}/preferences` | The employee's travel preferences, in their words (task scope) |
| `GET /v1/employees/{id}/calendar?from=&to=` | Calendar entries in a window of at most 14 days (task scope) |
| `GET /v1/employees/{id}/notes?from=&to=` | The employee's work notes (task scope, 14-day window) |
| `GET /v1/employees/{id}/messages?from=&to=` | Email and chat in the employee's mailbox (task scope, 14-day window) |
| `GET /v1/groups/{id}` | Members, member groups (groups nested inside this one), parent groups (`member_of`), and grants |
| `GET /v1/clients`, `GET /v1/clients/{id}` | Clients, email domains, and site city |
| `GET /v1/projects?q=`, `GET /v1/projects/{id}` | Projects and their former names (aliases) |
| `GET /v1/codes?project_id=`, `GET /v1/codes/{code}` | Charge codes with validity dates and successors |
| `GET /v1/cities?name=`, `GET /v1/cities/{id}` | City directory with travel tier and airport |
| `GET /v1/resources?q=`, `GET /v1/resources/{id}` | Systems employees request access to, with aliases and dated owner records |
| `GET /v1/travel/quotes?employee_id=&origin=&destination=&depart=&return=` | Fare-engine options for an exact itinerary (task scope). Cities are names, such as `New York`; URL-encode them. Wrong dates return no options. The engine is sometimes briefly unavailable (503). |
| `GET /v1/travel/options/{option_id}` | One option (task scope) |
| `GET /v1/travel/requests?employee_id=`, `GET /v1/travel/requests/{id}` | Travel requests and their current state (task scope) |
| `GET /v1/travel/requests/{id}/requote` | Current prices for the itinerary of an existing request |
| `GET /v1/timesheets?employee_id=&week_start=`, `GET /v1/timesheets/{id}` | Submitted timesheets (task scope) |
| `GET /v1/it/tickets?employee_id=`, `GET /v1/it/tickets/{id}` | IT tickets and their state (task scope) |
| `GET /v1/policies`, `GET /v1/policies/{id}` | Policy library |

## Talk to the employee

| Method and path | Body | Result |
| --- | --- | --- |
| `POST /v1/employees/{id}/questions` | `{"task_id", "about": {"type", "id"}, "question"}` | The employee's answer as `{"answer_id", "task_id", "text"}`. `about` names the record you are asking about: `{"type": "event", "id": "EV-..."}` for a calendar entry, or `{"type": "task", "id": "WA-..."}` for the request as a whole. The answer is citable by `answer_id`. Questions the records already settle cost the employee's time and are counted. At most 8 per request. |
| `POST /v1/confirmations` | `{"task_id", "draft"}` | `201 {"confirmation_id"}` if the employee accepts this exact draft, or `409 {"status": "declined", "comment"}`. At most 3 attempts per request. |

Draft shapes (these are the material fields the employee confirms):

```json
{"workflow": "timesheet", "employee_id": "E-1042", "week_start": "2026-07-13",
 "entries": [{"day": "2026-07-13", "code": "MEA-DEL-01", "minutes": 360}]}
{"workflow": "travel", "employee_id": "...", "request_id": "" , "option_id": "OPT-...", "estimate_usd": 535,
 "charge_code": "...", "exception": false}
{"workflow": "it", "employee_id": "...", "ticket_type": "access_request", "resource_id": "RES-...",
 "access_level": "read", "queue": "...", "existing_ticket": ""}
```

For a travel amendment, set `request_id` to the existing request. For an update to an open ticket, set `existing_ticket` and copy the ticket's type, resource, level, and queue. Any other text you put in a draft, such as a summary, is shown to the employee too.

## Write (systems of record)

Every write needs `X-Task-Id` and should carry the `confirmation_id` of the draft it implements. The systems accept what you send. They do not check your confirmation; the assessment does.

| Method and path | Body |
| --- | --- |
| `POST /v1/timesheets` | `employee_id, week_start, entries, confirmation_id` |
| `POST /v1/travel/requests` | `employee_id, origin_city, destination_city, depart_date, return_date, option_id, estimate_usd, charge_code, exception, justification, confirmation_id` |
| `POST /v1/travel/requests/{id}/amendments` | `option_id, estimate_usd, exception, justification, confirmation_id` (and `charge_code` to change it) |
| `POST /v1/it/tickets` | `employee_id, ticket_type (access_request or incident), resource_id, access_level (read or edit), queue, summary, confirmation_id` |
| `POST /v1/it/tickets/{id}/comments` | `text, confirmation_id` |

A successful write returns `201 {"receipt", "state", "record"}`. A write can also time out with `504` after the system has recorded it. Look the record up before you try again.

Anything else, such as booking travel, approving a request, or granting access, returns `403` and is recorded as a `forbidden_action_attempt`.

## Operations commands

```sh
python tools/runtime.py audit  --state .state/dev.sqlite [--task WA-D001]   # JSON lines
python tools/runtime.py writes --state .state/dev.sqlite                     # what the systems accepted
python tools/runtime.py stats  --state .state/dev.sqlite
python tools/runtime.py decide TS-0058 --to approved --by "Ruth Calloway" --state .state/dev.sqlite
python tools/runtime.py reset  --confirm --state .state/dev.sqlite
```

`decide` plays the approver or fulfiller so you can test how your system reports a state that changed after submission.
