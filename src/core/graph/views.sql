-- The only place that reads JSON (ARCHITECTURE.md §3.3). The named queries use these columns.
CREATE VIEW v_code AS SELECT id AS code, json_extract(props,'$.valid_from') AS valid_from,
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
CREATE VIEW v_owner AS SELECT src AS resource, dst AS owner_id, valid_from,
  json_extract(props,'$.queue') AS queue FROM edges WHERE type='OWNED_BY';
CREATE VIEW v_settles AS SELECT scope, dst AS event_id, json_extract(props,'$.disposition') AS disposition
  FROM edges WHERE type='SETTLES';
