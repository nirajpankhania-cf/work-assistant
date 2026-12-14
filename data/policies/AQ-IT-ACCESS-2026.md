# AQ-IT-ACCESS-2026 Access requests and access problems
Effective 2026-01-01.

1. Identify the exact resource. Teams often use old project names; the resource directory lists current names and former aliases. Use the current resource ID.
2. Effective access. An employee holds a level of access to a resource if it is granted to them directly or to any group they belong to. Group membership includes membership through groups nested inside other groups, at any depth. Edit access includes read access.
3. New access. If the employee does not hold the level they need, raise an access request (ticket type access_request) to the queue of the resource's current owner. Ownership can transfer; use the owner record in effect on the date of the request. The request waits for the owner (state pending_owner_approval).
4. Access that stopped working. If the employee already holds the level they need and says it used to work, raise an incident (ticket type incident) to the Service Desk - Access Issues queue (state open_service_desk).
5. Access never tried. If the employee already holds the level they need and has simply never used it, do not raise a ticket. Tell them they already have access.
6. Existing tickets. If the employee already has an open ticket for the same resource, add an update to that ticket instead of raising a new one.
7. Ticket content. State the requester, the resource ID, the access level, and the business reason. Never include passwords, one-time codes, or other secrets.
