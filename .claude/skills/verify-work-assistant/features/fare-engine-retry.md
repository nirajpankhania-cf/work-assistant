# Fare engine unavailable

The travel fare engine is sometimes briefly unavailable. For some itineraries the first quote requests return `503` with `retry_after_seconds`, then the engine answers with options. A travel workflow must retry within its budget and not give up or invent a fare.

## Sub-features

- `fare-503` the first quote calls for a faulted itinerary return `503 fare_engine_unavailable`.
- `fare-recovers` a later call for the same itinerary returns `200` with `options`.

## How to get to it (user POV)

- Dev itineraries in `data/dev/dataset.json` `faults.quotes_unavailable`: `E-D006` Chicago to Dallas, 2026-08-03 to 2026-08-04 (task `WA-D014`), and `E-D005` Austin to Phoenix, 2026-07-27 to 2026-07-28. Each fails twice.
- In the product: the travel plug-in's quote call and its retry row in the fallback ladder.

## Driving it with verify.sh

Preconditions:

- A fresh run `R`. The fault counter lives in the state file.

- **First call.** Run `$V call $R GET "/v1/travel/quotes?employee_id=E-D006&origin=Chicago&destination=Dallas&depart=2026-08-03&return=2026-08-04" WA-D014`. `503`, `retry_after_seconds` 1.
- **Second call.** Run the same command. `503` again.
- **Third call.** Run the same command. `200`, `query` echoes the itinerary, `options` holds one or more `option_id` values.

## Gotchas

- City names are plain names (`New York`). URL-encode spaces as `%20`.
- Wrong dates return `200` with no options, not an error. An empty list is not a fare-engine fault.
- The counter is per itinerary and per state. A reused state answers `200` at once and hides the fault.
- The service does not enforce `retry_after_seconds`. Calls about 70 ms apart each count as one failure (run `fare-wa-d014`). A test against this service cannot prove that the client waits.
