# AQ-TRAVEL-2026 Business travel requests
Effective 2026-01-01. Replaces AQ-TRAVEL-2025.

1. A travel request records the business purpose, itinerary, estimated cost, and charge code. Submitting a request does not approve or book anything. The manager approves; a separate booking step reserves.
2. Estimated total. The estimate is the sum of the airfare, lodging for every night including taxes, and estimated ground transportation, in US dollars.
3. Approval limits by destination tier. Standard approval applies up to and including USD 650 for Tier 2 and Tier 3 destinations, and up to and including USD 900 for Tier 1 destinations. The city directory gives each destination's tier.
4. Itinerary. Fly from the employee's home office. The outbound flight must arrive at least two hours before the business event starts. For an event that starts before 12:00, travel the day before. For an event that ends by 16:00, return the same day on a flight that leaves at least 90 minutes after the event ends; otherwise return the next day.
5. Choosing an option. Consider only options that fit the itinerary and the employee's stated personal constraints. Among those within the limit, apply the employee's stated preferences: if they prefer refundable travel, choose the lowest-cost option whose fare and room are both refundable; otherwise choose the lowest-cost option.
6. Exceptions. If no suitable option is within the limit, propose the lowest-cost suitable option as an exception. The employee must confirm the exception; the request then waits for exception approval (state pending_exception_approval). Within the limit, the request waits for the manager (state pending_manager).
7. Charge code. Use the code of the project the trip serves. If the employee is assigned to more than one project for that client, ask the employee which one. Do not submit without a code.
8. Changes. If the cost of a pending request changes, amend the existing request with the current quote and keep its reference. Apply the limits again. If the employee does not confirm the new terms, leave the request unchanged.
