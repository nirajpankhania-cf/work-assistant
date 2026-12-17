-- The named statements of §3.4. docs/ARCHITECTURE.md prints the same SQL, and a test compares the two.
-- No JSON function here: JSON access differs between engines and lives in views.sql.

-- name: Q1
WITH RECURSIVE chain(code) AS (
  SELECT src FROM edges WHERE scope='ref' AND type='FUNDS' AND dst=:project
  UNION
  SELECT e.dst FROM edges e JOIN chain ON e.src=chain.code WHERE e.scope='ref' AND e.type='SUCCEEDED_BY'
)
SELECT c.code FROM chain JOIN v_code c ON c.code=chain.code
WHERE c.scope='ref' AND c.valid_from <= :day AND (c.valid_to IS NULL OR c.valid_to >= :day)
  AND EXISTS (SELECT 1 FROM edges a WHERE a.scope=:task AND a.type='ASSIGNED_TO'
              AND a.src=:employee AND a.dst=:project
              AND a.valid_from <= :day AND (a.valid_to IS NULL OR a.valid_to >= :day));

-- name: Q1b
SELECT c.dst AS code, r.request_id
FROM v_travel_request r JOIN edges c ON c.scope=:task AND c.type='CHARGED_TO' AND c.src=r.request_id
WHERE r.scope=:task AND r.state='approved'
  AND r.depart_date <= :day AND r.return_date >= :day
ORDER BY r.request_id;

-- name: Q2a
SELECT ev.event_id FROM v_event ev
WHERE ev.scope=:task AND ev.day BETWEEN :monday AND :friday
  AND ev.private=0 AND ev.response<>'declined' AND ev.status<>'canceled'
  AND NOT EXISTS (SELECT 1 FROM edges WHERE scope=:task AND type='CANCELS' AND dst=ev.event_id)
  AND (ev.is_hold=1
       OR NOT EXISTS (SELECT 1 FROM edges WHERE scope=:task AND type='CORROBORATES' AND src=ev.event_id))
  AND NOT EXISTS (SELECT 1 FROM v_settles st WHERE st.scope=:task AND st.event_id=ev.event_id
                  AND st.disposition NOT IN ('undecided','generic'));

-- name: Q2b
SELECT s.day, s.code, SUM(s.minutes) AS minutes
FROM v_session s WHERE s.scope=:task AND s.category<>'not_work' AND s.code IS NOT NULL
GROUP BY s.day, s.code;

-- name: Q3
WITH RECURSIVE up(grp) AS (
  SELECT dst FROM edges WHERE type='MEMBER_OF' AND src=:employee AND scope=:task
  UNION
  SELECT e.dst FROM edges e JOIN up ON e.src=up.grp WHERE e.type='MEMBER_OF' AND e.scope='ref'
)
SELECT g.level, g.grant_id AS source_id
  FROM v_grant g WHERE g.scope=:task AND g.holder=:employee AND g.resource=:resource
UNION ALL
SELECT g.level, up.grp
  FROM up JOIN v_grant g ON g.scope='ref' AND g.holder=up.grp AND g.resource=:resource;

-- name: Q4
SELECT queue, owner_id FROM v_owner
WHERE scope='ref' AND resource=:resource AND valid_from <= :request_date
ORDER BY valid_from DESC LIMIT 1;

-- name: Q5_ticket
SELECT t.ticket_id, t.ticket_type, t.access_level, t.queue, t.state
FROM v_ticket t JOIN edges a ON a.scope=t.scope AND a.type='ABOUT' AND a.src=t.ticket_id
WHERE t.scope=:task AND a.dst=:resource
  AND t.state IN ('pending_owner_approval','open_service_desk')
ORDER BY t.ticket_id;

-- name: Q5_trip
SELECT r.request_id, r.option_id, r.estimate_usd, r.charge_code, r.state
FROM v_travel_request r
WHERE r.scope=:task AND r.state IN ('pending_manager','pending_exception_approval')
  AND (r.request_id=:request_ref
       OR (r.destination_city=:destination_city
           AND r.depart_date=:depart_date AND r.return_date=:return_date))
ORDER BY r.request_id;

-- name: Q5_timesheet
SELECT t.timesheet_id, t.state FROM v_timesheet t
WHERE t.scope=:task AND t.week_start=:monday
ORDER BY t.timesheet_id;

-- name: Q6
SELECT DISTINCT p.src AS project_id
FROM edges p JOIN edges a ON a.scope=:task AND a.type='ASSIGNED_TO' AND a.src=:employee AND a.dst=p.src
WHERE p.scope='ref' AND p.type='FOR_CLIENT' AND p.dst=:client_id
  AND a.valid_from <= :depart_date AND (a.valid_to IS NULL OR a.valid_to >= :return_date)
ORDER BY project_id;

-- name: Q7
SELECT d.decision AS decision_id, d.claim, s.source_id, s.quote
FROM v_decision d JOIN v_supported_by s ON s.scope=d.scope AND s.decision=d.decision
WHERE d.scope=:task
  AND EXISTS (SELECT 1 FROM nodes n WHERE n.id=s.source_id AND n.scope IN ('ref', :task));
