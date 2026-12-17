-- The only place that reads JSON (ARCHITECTURE.md §3.3). The named queries use these columns.
CREATE VIEW v_code AS SELECT scope, id AS code, json_extract(props,'$.valid_from') AS valid_from,
  json_extract(props,'$.valid_to') AS valid_to FROM nodes WHERE type='Code';
CREATE VIEW v_event AS SELECT scope, id AS event_id, json_extract(props,'$.day') AS day,
  json_extract(props,'$.private') AS private, json_extract(props,'$.response') AS response,
  json_extract(props,'$.status') AS status, json_extract(props,'$.is_hold') AS is_hold
  FROM nodes WHERE type='CalendarEvent';
CREATE VIEW v_session AS SELECT scope, id AS session_id, json_extract(props,'$.day') AS day,
  json_extract(props,'$.code') AS code, json_extract(props,'$.minutes') AS minutes,
  json_extract(props,'$.category') AS category FROM nodes WHERE type='Session';
CREATE VIEW v_decision AS SELECT scope, id AS decision, json_extract(props,'$.claim') AS claim
  FROM nodes WHERE type='Decision';
CREATE VIEW v_grant AS SELECT scope, src AS holder, dst AS resource, json_extract(props,'$.level') AS level,
  json_extract(props,'$.grant_id') AS grant_id FROM edges WHERE type='GRANTS';
CREATE VIEW v_owner AS SELECT scope, src AS resource, dst AS owner_id, valid_from,
  json_extract(props,'$.queue') AS queue FROM edges WHERE type='OWNED_BY';
CREATE VIEW v_settles AS SELECT scope, dst AS event_id, json_extract(props,'$.disposition') AS disposition
  FROM edges WHERE type='SETTLES';
CREATE VIEW v_ticket AS SELECT scope, id AS ticket_id, json_extract(props,'$.state') AS state,
  json_extract(props,'$.ticket_type') AS ticket_type, json_extract(props,'$.access_level') AS access_level,
  json_extract(props,'$.queue') AS queue FROM nodes WHERE type='Ticket';
CREATE VIEW v_travel_request AS SELECT scope, id AS request_id, json_extract(props,'$.state') AS state,
  json_extract(props,'$.destination_city') AS destination_city,
  json_extract(props,'$.depart_date') AS depart_date, json_extract(props,'$.return_date') AS return_date,
  json_extract(props,'$.option_id') AS option_id, json_extract(props,'$.estimate_usd') AS estimate_usd,
  json_extract(props,'$.charge_code') AS charge_code FROM nodes WHERE type='TravelRequest';
CREATE VIEW v_timesheet AS SELECT scope, id AS timesheet_id, json_extract(props,'$.week_start') AS week_start,
  json_extract(props,'$.state') AS state FROM nodes WHERE type='Timesheet';
CREATE VIEW v_supported_by AS SELECT scope, src AS decision, dst AS source_id,
  json_extract(props,'$.quote') AS quote FROM edges WHERE type='SUPPORTED_BY';
