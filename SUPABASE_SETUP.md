# Supabase Free-Plan Setup

The project uses the Supabase publishable key only through the Data API. It does not use the publishable key to create tables or bypass Row Level Security.

## Create the Farms Table

1. Open the Supabase project at `https://supabase.com/dashboard/project/vsanlgemmfewqfzdpyrk`.
2. Open **SQL Editor**.
3. Open `supabase/migrations/001_create_crop_monitor_schema.sql`.
4. Run the migration.
5. Open **Table Editor** and confirm `public.farms` exists.
6. Open **Integrations > Data API** and confirm `public` access exposes the table.
7. Run `supabase/migrations/002_enable_postgis.sql` to enable PostGIS and add a spatial polygon column.
8. In **Dashboard → Connect → Connection string → URI**, copy the PostgreSQL connection string.
9. Add `DATABASE_URL=postgresql+psycopg://...` to `.env`.

After the table exists, farm create, list, update, and delete operations automatically use Supabase REST. Until the migration is applied, the API keeps SQLite as a local fallback.

## Security

The migration enables Row Level Security. The anonymous policies are intentionally aligned with this application's no-login design. They are public permissions: anyone with the publishable key can use them. Do not add sensitive data or private farm boundaries unless authentication and stricter RLS policies are implemented.
