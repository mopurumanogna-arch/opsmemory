-- OpsMemory — Single Demo Workspace Schema (Supabase PostgreSQL)
-- Run this in Supabase SQL Editor after creating your free-tier project.
--
-- Security design:
--   * Single workspace (no multi-tenant org tables).
--   * Public registration should be DISABLED in Supabase Auth Settings.
--   * Pre-create one demo engineer account in Supabase Auth, then insert/promote
--     its profile row to role = 'engineer' (see bottom of this file).
--   * Users cannot escalate their own role (enforced by RLS + BEFORE UPDATE trigger).
--   * Incidents can ONLY transition to 'resolved' when an evidence-supported
--     FixProof verification record exists (verification_status = 'verified').
--   * audit_events is append-only for application roles.

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- 1. Profiles (extends auth.users)
-- ---------------------------------------------------------------------------
create table if not exists public.profiles (
    id uuid primary key references auth.users(id) on delete cascade,
    display_name text not null,
    role text not null default 'viewer' check (role in ('admin', 'engineer', 'viewer')),
    created_at timestamptz not null default now()
);

-- Automatically create a locked-down 'viewer' profile on new auth user creation.
-- Never trusts client metadata for role assignment.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
    insert into public.profiles (id, display_name, role)
    values (
        new.id,
        coalesce(nullif(split_part(new.email, '@', 1), ''), 'Engineer'),
        'viewer'
    )
    on conflict (id) do nothing;
    return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
    after insert on auth.users
    for each row execute function public.handle_new_user();

-- Helper functions for RLS policies
create or replace function public.current_user_role()
returns text
language sql
stable
security definer
set search_path = public
as $$
    select role from public.profiles where id = auth.uid();
$$;

create or replace function public.is_admin()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
    select coalesce(public.current_user_role() = 'admin', false);
$$;

create or replace function public.is_engineer_or_admin()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
    select coalesce(public.current_user_role() in ('engineer', 'admin'), false);
$$;

-- Prevent any non-admin user from modifying their own (or anyone's) role.
create or replace function public.prevent_role_self_escalation()
returns trigger
language plpgsql
as $$
begin
    if new.role is distinct from old.role then
        -- Allow direct SQL Editor / postgres superuser migrations and admins
        if current_user in ('postgres', 'supabase_admin') or public.is_admin() then
            return new;
        end if;
        raise exception 'Role changes are restricted to administrators.';
    end if;
    return new;
end;
$$;

drop trigger if exists trg_prevent_role_self_escalation on public.profiles;
create trigger trg_prevent_role_self_escalation
    before update on public.profiles
    for each row execute function public.prevent_role_self_escalation();

-- ---------------------------------------------------------------------------
-- 2. Incidents (canonical status machine)
--    open -> investigating -> pending_verification -> resolved
-- ---------------------------------------------------------------------------
create sequence if not exists public.incident_code_seq start 1;

create table if not exists public.incidents (
    id uuid primary key default gen_random_uuid(),
    incident_code text not null unique default (
        'INC-' || to_char(now() at time zone 'UTC', 'YYYY') || '-' ||
        lpad(nextval('public.incident_code_seq')::text, 3, '0')
    ),
    title text not null check (char_length(trim(title)) >= 3),
    service text not null check (char_length(trim(service)) >= 2),
    environment text not null check (environment in ('dev', 'staging', 'prod', 'unknown')),
    severity text not null check (severity in ('critical', 'high', 'medium', 'low')),
    status text not null default 'open' check (
        status in ('open', 'investigating', 'pending_verification', 'resolved')
    ),
    symptoms text not null check (char_length(trim(symptoms)) >= 5),
    sanitized_log_excerpt text,
    redaction_summary jsonb not null default '{}'::jsonb,
    ai_diagnosis jsonb,
    memory_synced boolean not null default false,
    hindsight_document_id text,
    created_by uuid references public.profiles(id) on delete set null,
    assigned_to uuid references public.profiles(id) on delete set null,
    resolved_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists idx_incidents_status_updated
    on public.incidents(status, updated_at desc);
create index if not exists idx_incidents_service
    on public.incidents(service);

create or replace function public.set_updated_at()
returns trigger
language plpgsql
as $$
begin
    new.updated_at := now();
    return new;
end;
$$;

drop trigger if exists trg_incidents_updated_at on public.incidents;
create trigger trg_incidents_updated_at
    before update on public.incidents
    for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- 3. Incident Evidence (sanitized excerpts only — never raw logs)
-- ---------------------------------------------------------------------------
create table if not exists public.incident_evidence (
    id uuid primary key default gen_random_uuid(),
    incident_id uuid not null references public.incidents(id) on delete cascade,
    evidence_type text not null check (
        evidence_type in ('log_upload', 'stack_trace', 'config_diff', 'diagnostic_note')
    ),
    filename text,
    sanitized_content text not null,
    sha256_hash text not null,
    redaction_count integer not null default 0 check (redaction_count >= 0),
    uploaded_by uuid references public.profiles(id) on delete set null,
    created_at timestamptz not null default now()
);

create index if not exists idx_evidence_incident
    on public.incident_evidence(incident_id, created_at desc);

-- ---------------------------------------------------------------------------
-- 4. Resolution Attempts (both failed and succeeded attempts are tracked)
-- ---------------------------------------------------------------------------
create table if not exists public.resolution_attempts (
    id uuid primary key default gen_random_uuid(),
    incident_id uuid not null references public.incidents(id) on delete cascade,
    action_taken text not null check (char_length(trim(action_taken)) >= 5),
    outcome text not null check (outcome in ('succeeded', 'failed', 'inconclusive')),
    notes text,
    memory_retained boolean not null default false,
    attempted_by uuid references public.profiles(id) on delete set null,
    created_at timestamptz not null default now()
);

create index if not exists idx_attempts_incident
    on public.resolution_attempts(incident_id, created_at desc);

-- ---------------------------------------------------------------------------
-- 5. FixProof Verifications (evidence-supported verification)
--    NOTE: 'verified' means evidence-supported verification based on submitted
--    post-fix evidence and human attestation — NOT a guarantee of permanent
--    resolution without ongoing live monitoring.
-- ---------------------------------------------------------------------------
create table if not exists public.fixproof_verifications (
    id uuid primary key default gen_random_uuid(),
    incident_id uuid not null references public.incidents(id) on delete cascade,
    attempt_id uuid references public.resolution_attempts(id) on delete set null,
    verification_method text not null check (
        verification_method in (
            'health_check',
            'error_rate_drop',
            'synthetic_test',
            'log_absence_check',
            'manual_check'
        )
    ),
    expected_condition text not null,
    observed_result text not null,
    evidence_excerpt text not null,
    human_attested boolean not null default false,
    check_results jsonb not null default '{}'::jsonb,
    checks_passed boolean not null default false,
    verification_status text not null check (
        verification_status in ('verified', 'inconclusive', 'rejected')
    ),
    verified_by uuid references public.profiles(id) on delete set null,
    verified_at timestamptz not null default now()
);

create index if not exists idx_fixproof_incident
    on public.fixproof_verifications(incident_id, verified_at desc);

-- Enforce that an incident can ONLY enter 'resolved' when an evidence-supported
-- FixProof verification record exists with verification_status = 'verified'.
create or replace function public.enforce_incident_status_transition()
returns trigger
language plpgsql
as $$
declare
    has_verified_proof boolean;
begin
    if new.status = 'resolved' and old.status is distinct from 'resolved' then
        select exists (
            select 1
            from public.fixproof_verifications fp
            where fp.incident_id = new.id
              and fp.verification_status = 'verified'
              and fp.checks_passed = true
              and fp.human_attested = true
        ) into has_verified_proof;

        if not has_verified_proof then
            raise exception
                'Incident cannot be marked resolved without an evidence-supported FixProof verification.';
        end if;

        if new.resolved_at is null then
            new.resolved_at := now();
        end if;
    end if;

    if new.status <> 'resolved' and old.status = 'resolved' then
        new.resolved_at := null;
    end if;

    return new;
end;
$$;

drop trigger if exists trg_enforce_incident_status on public.incidents;
create trigger trg_enforce_incident_status
    before update on public.incidents
    for each row execute function public.enforce_incident_status_transition();

-- ---------------------------------------------------------------------------
-- 6. Audit Events (append-only)
-- ---------------------------------------------------------------------------
create table if not exists public.audit_events (
    id uuid primary key default gen_random_uuid(),
    actor_id uuid references public.profiles(id) on delete set null,
    actor_email text,
    event_type text not null,
    entity_type text not null check (
        entity_type in ('auth', 'incident', 'evidence', 'attempt', 'fixproof', 'memory')
    ),
    entity_id uuid,
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now()
);

create index if not exists idx_audit_created
    on public.audit_events(created_at desc);
create index if not exists idx_audit_entity
    on public.audit_events(entity_id);

-- ---------------------------------------------------------------------------
-- Row Level Security (RLS)
-- ---------------------------------------------------------------------------
alter table public.profiles enable row level security;
alter table public.incidents enable row level security;
alter table public.incident_evidence enable row level security;
alter table public.resolution_attempts enable row level security;
alter table public.fixproof_verifications enable row level security;
alter table public.audit_events enable row level security;

-- profiles
create policy "profiles_select_authenticated"
    on public.profiles for select
    to authenticated
    using (true);

create policy "profiles_update_own_display_name"
    on public.profiles for update
    to authenticated
    using (id = auth.uid() or public.is_admin())
    with check (
        public.is_admin()
        or (id = auth.uid() and role = public.current_user_role())
    );

-- incidents
create policy "incidents_select_authenticated"
    on public.incidents for select
    to authenticated
    using (true);

create policy "incidents_insert_engineer"
    on public.incidents for insert
    to authenticated
    with check (public.is_engineer_or_admin() and status = 'open');

create policy "incidents_update_engineer"
    on public.incidents for update
    to authenticated
    using (public.is_engineer_or_admin())
    with check (public.is_engineer_or_admin());

create policy "incidents_delete_admin"
    on public.incidents for delete
    to authenticated
    using (public.is_admin());

-- incident_evidence
create policy "evidence_select_authenticated"
    on public.incident_evidence for select
    to authenticated
    using (true);

create policy "evidence_insert_engineer"
    on public.incident_evidence for insert
    to authenticated
    with check (public.is_engineer_or_admin());

-- resolution_attempts
create policy "attempts_select_authenticated"
    on public.resolution_attempts for select
    to authenticated
    using (true);

create policy "attempts_insert_engineer"
    on public.resolution_attempts for insert
    to authenticated
    with check (public.is_engineer_or_admin());

create policy "attempts_update_engineer"
    on public.resolution_attempts for update
    to authenticated
    using (public.is_engineer_or_admin())
    with check (public.is_engineer_or_admin());

-- fixproof_verifications
create policy "fixproof_select_authenticated"
    on public.fixproof_verifications for select
    to authenticated
    using (true);

create policy "fixproof_insert_engineer"
    on public.fixproof_verifications for insert
    to authenticated
    with check (public.is_engineer_or_admin());

-- audit_events (append-only for non-admins: no UPDATE or DELETE policy)
create policy "audit_select_authenticated"
    on public.audit_events for select
    to authenticated
    using (true);

create policy "audit_insert_engineer"
    on public.audit_events for insert
    to authenticated
    with check (public.is_engineer_or_admin() and actor_id = auth.uid());

-- ---------------------------------------------------------------------------
-- Demo Engineer Setup (Run manually AFTER creating the user in Supabase Auth)
-- ---------------------------------------------------------------------------
-- Replace the email below with your pre-created demo engineer account email:
--
-- update public.profiles
-- set role = 'engineer', display_name = 'Demo Engineer'
-- where id = (
--     select id from auth.users where email = 'engineer@example.com'
-- );
