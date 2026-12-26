-- Track when each job URL was submitted to the Google Indexing API
-- so GitHub Actions does not depend on ephemeral cache files or waste daily quota.
ALTER TABLE public.jobs
  ADD COLUMN IF NOT EXISTS google_indexed_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_jobs_google_indexed_at
  ON public.jobs (google_indexed_at)
  WHERE slug IS NOT NULL;
