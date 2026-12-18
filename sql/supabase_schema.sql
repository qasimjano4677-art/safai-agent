-- Safai Agent: complaint store for Supabase.
-- Run this whole script once in Supabase -> SQL Editor -> New query -> Run.

-- Main table. `data` holds the complete Complaint JSON; other columns are copies for filtering.
create table if not exists public.complaints (
    tracking_id  text primary key,
    created_at   timestamptz not null,
    updated_at   timestamptz not null,
    status       text not null,
    phone        text not null,
    district     text,
    lat          double precision,
    lon          double precision,
    primary_type text,
    image_sha256 text,
    data         jsonb not null
);

-- Indexes for status filters, citizen history, duplicate checks and map/nearby queries.
create index if not exists idx_complaints_status       on public.complaints(status);
create index if not exists idx_complaints_phone        on public.complaints(phone);
create index if not exists idx_complaints_image_sha256 on public.complaints(image_sha256);
create index if not exists idx_complaints_lat          on public.complaints(lat);
create index if not exists idx_complaints_lon          on public.complaints(lon);
create index if not exists idx_complaints_created_at   on public.complaints(created_at);

-- Lock the table: only server-side code with the secret (service_role) key can read/write.
alter table public.complaints enable row level security;
-- Intentionally NO policies for anon/public users.

grant usage on schema public to service_role;
grant select, insert, update, delete on table public.complaints to service_role;