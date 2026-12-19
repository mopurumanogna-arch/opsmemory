# OpsMemory

Minimalist **Engineering Knowledge & Incident Intelligence Platform** built with **Streamlit**, **Groq**, **Hindsight**, and **Supabase PostgreSQL**.

## Architecture Summary
- **Supabase PostgreSQL (System of Record):** Authoritative structured records (`profiles`, `incidents`, `incident_evidence`, `resolution_attempts`, `fixproof_verifications`, `audit_events`), RLS access control, locked user roles, and status-transition integrity.
- **Hindsight (Persistent Operational Memory):** Uses the official `hindsight-client` Python SDK:
  - `recall` before Groq diagnosis (on click)
  - `retain` on failed attempts, succeeded attempts, and final verified resolutions
  - `reflect` **on demand only** from the **Patterns** page (`budget="low"`)
- **Groq API:** Structured incident triage using **only** sanitized excerpts and recalled Hindsight memories.
- **UI:** Calm blue-only light and dark modes (per-session CSS toggle — no global `st._config` mutation, zero red/yellow/orange/green UI colors).

## Incident Lifecycle & FixProof
Canonical workflow enforced in both application code and PostgreSQL trigger:

`open` → `investigating` → `pending_verification` → `resolved`

- **FixProof** evaluates submitted post-fix evidence against required criteria:
  1. Linked resolution attempt marked `succeeded`
  2. Verification method selected
  3. Explicit **expected post-fix condition**
  4. **Observed post-fix result** (distinct from expected)
  5. Concrete redacted **verification evidence** (≥ 30 non-whitespace chars)
  6. **Human attestation** confirming evidence reflects post-fix state
- Missing or insufficient evidence produces **`inconclusive`** (remains `pending_verification`, never `resolved`).
- A passing result is labeled **evidence-supported verification** — it does **not** guarantee permanent resolution without ongoing live monitoring.

## Upload & Redaction Trust Boundary
In Streamlit, uploaded files and pasted text travel over HTTPS to the **Streamlit application server first**. Validation and server-side redaction run **in memory** before anything is persisted to Supabase or sent to Groq or Hindsight. Raw logs are never written to disk. Do not upload raw production logs containing live credentials or regulated personal data.

## Free-Usage Boundaries
- No billing or paid dependencies are used.
- `HINDSIGHT_BASE_URL` must be copied from the official Hindsight Cloud **Connect** page.
- `GROQ_MODEL` must be chosen after checking model availability and free **Limits** in your Groq Console.
- If Groq rate limits / quotas or Hindsight credits are exhausted, the app stops the call immediately and displays a clear message without retrying or switching to paid services.

## Local Setup (Python 3.12)

1. **Create a Python 3.12 virtual environment and install dependencies:**
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. **Configure Supabase (free tier):**
   - Create a free Supabase project.
   - Run `sql/001_schema.sql` in the **SQL Editor**.
   - In **Authentication → Providers / Sign In**, **disable** public sign-ups (*Allow new users to sign up*).
   - In **Authentication → Users**, create **one** demo engineer account.
   - In the SQL Editor, promote that account to `engineer`:
     ```sql
     update public.profiles
     set role = 'engineer', display_name = 'Demo Engineer'
     where id = (select id from auth.users where email = 'your-demo-user@example.com');
     ```
3. **Configure secrets locally (NEVER commit `.streamlit/secrets.toml`):**
   - Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml`.
   - Fill in:
     - `SUPABASE_URL` and `SUPABASE_ANON_KEY` (use the anon/publishable key, **not** `service_role`)
     - `GROQ_API_KEY` and `GROQ_MODEL` (after checking Groq Console Limits & available models)
     - `HINDSIGHT_BASE_URL` (from the official Hindsight Cloud Connect page), `HINDSIGHT_API_KEY`, and `HINDSIGHT_BANK_ID`
4. **Run locally:**
   ```powershell
   streamlit run app.py
   ```

## Deploy to Streamlit Community Cloud
1. Push this repository to GitHub (verify `.streamlit/secrets.toml` is **not** committed).
2. In Streamlit Community Cloud, create a new app pointing to `app.py` and select **Python 3.12** under **Advanced settings**.
3. Paste the contents of your local `.streamlit/secrets.toml` into **App Settings → Secrets**.
4. Deploy and run an end-to-end smoke test (Sign in → New Incident + redaction → Recall & Diagnosis → Failed attempt → Succeeded attempt → FixProof → Resolved).
