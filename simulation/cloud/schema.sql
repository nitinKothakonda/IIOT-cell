-- Cloud database for the MFG598 inspection cell (PostgreSQL / Supabase).
-- Run once: Supabase > SQL Editor > paste > Run   (or: psql "$DATABASE_URL" -f schema.sql)

create table if not exists part_events (
    id          bigserial primary key,
    cell        text        not null default 'cell',
    ts          timestamptz not null,
    label       text        not null,          -- blue / green / metal / none
    confidence  real,
    result      text        not null           -- good / defect
);
create index if not exists part_events_ts on part_events (ts desc);

create table if not exists oee_snapshots (
    id            bigserial primary key,
    cell          text        not null default 'cell',
    ts            timestamptz not null,
    availability  real, performance real, quality real, oee real,
    run_s         integer, down_s integer,
    parts         integer, good integer, reject integer,
    running       boolean
);
create index if not exists oee_snapshots_ts on oee_snapshots (ts desc);

create table if not exists edge_status (
    cell        text primary key,
    online      boolean     not null,
    last_seen   timestamptz not null
);

create table if not exists alerts (
    id        bigserial primary key,
    cell      text        not null default 'cell',
    ts        timestamptz not null default now(),
    kind      text        not null,            -- quality_low / stopped / edge_offline
    message   text        not null,
    cleared   timestamptz
);
create index if not exists alerts_open on alerts (cell, kind) where cleared is null;
