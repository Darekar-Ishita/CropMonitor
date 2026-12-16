create extension if not exists postgis;

alter table public.farms
  add column if not exists geom geometry(Polygon, 4326);

update public.farms
set geom = ST_GeomFromGeoJSON(geometry::text)
where geom is null
  and geometry is not null;

create index if not exists idx_farms_geom
  on public.farms using gist (geom);
