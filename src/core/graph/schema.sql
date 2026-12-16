-- The property graph (ARCHITECTURE.md §3.3). scope is 'ref' or a task ID.
CREATE TABLE nodes(scope TEXT, id TEXT, type TEXT, props TEXT, raw TEXT, PRIMARY KEY(scope, id));
CREATE TABLE edges(scope TEXT, src TEXT, type TEXT, dst TEXT, valid_from TEXT, valid_to TEXT, props TEXT);
