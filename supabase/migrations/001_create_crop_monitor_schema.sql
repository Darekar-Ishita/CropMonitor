create table if not exists public.farms (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  crop_type text not null,
  geometry jsonb not null,
  area_hectares double precision not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.farms enable row level security;

create policy "Allow anonymous read of farms"
on public.farms
for select
to anon
using (true);

create policy "Allow anonymous insert of farms"
on public.farms
for insert
to anon
with check (true);

create policy "Allow anonymous update of farms"
on public.farms
for update
to anon
using (true)
with check (true);

create policy "Allow anonymous delete of farms"
on public.farms
for delete
to anon
using (true);
