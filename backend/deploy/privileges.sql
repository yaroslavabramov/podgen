-- Run as the schema owner on a dedicated, migrated Podgen database.
-- Assign each of these NOLOGIN roles to one service identity. Never grant them to end users.
BEGIN;
DO $$
BEGIN
  IF (SELECT count(*) FROM pg_roles WHERE rolname IN ('podgen_api','podgen_worker','podgen_operator','podgen_catalog')
      AND NOT (rolcanlogin OR rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)) <> 4
  THEN RAISE EXCEPTION 'Create the four non-privileged, non-login Podgen roles first';
  END IF;
END $$;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM podgen_api, podgen_worker, podgen_operator, podgen_catalog;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM podgen_api, podgen_worker, podgen_operator, podgen_catalog;
GRANT USAGE ON SCHEMA public TO podgen_api, podgen_worker, podgen_operator, podgen_catalog;

-- API, generation and account operations share immutable publication inputs, references and visibility proofs.
GRANT SELECT ON
  projects, project_members, episodes, artifacts, artifact_revisions, artifact_dependencies,
  revision_links, artifact_blobs, blobs, blob_access_revocations, media_block_hashes,
  acceptance_records, branch_heads, catalog_publications, catalog_references, catalog_revocations,
  revocations, invalidations, dependency_revalidations, revalidation_privacy_links,
  runtime_records, runtime_artifact_refs, runtime_blob_refs, runtime_runtime_refs, runtime_links,
  operational_records, task_input_heads, evaluator_blob_classifications, evaluator_protected_hashes,
  protected_byte_hashes, semantic_execution_links, episode_production_runs, episode_production_events,
  episode_milestones, hosted_research_heads, evaluation_writing_runs, evaluation_model_invocations,
  evaluation_model_turns, evaluation_invocation_events, writing_outcome_validations,
  execution_entries, execution_heads, execution_attempt_states, execution_step_states,
  execution_provider_calls, execution_input_sets, execution_input_resources, execution_input_expansions,
  execution_input_points, execution_series_resources, execution_series_exceptions,
  execution_unmatched_series_bindings,
  execution_objects, execution_tool_results, execution_record_withdrawals, execution_entry_denials,
  execution_binding_exceptions, execution_unmatched_bindings, execution_dependency_changes,
  execution_state_inputs, web_workspaces, web_memberships, web_episodes, web_commands, web_auditions,
  web_spend_control, web_credit_accounts, web_spend_admissions, web_credit_entries, web_purchases,
  web_provider_dispatches
  TO podgen_api, podgen_worker, podgen_operator;

-- Provisioning and approved profile publication require the same immutable writer as generation.
GRANT INSERT ON artifacts, artifact_revisions, revision_links, artifact_dependencies,
  catalog_references, outbox
  TO podgen_api, podgen_worker, podgen_operator;
GRANT UPDATE (validity_version) ON projects TO podgen_api, podgen_worker, podgen_operator, podgen_catalog;
GRANT SELECT, INSERT ON web_workspace_presets TO podgen_api, podgen_operator;

-- FOR SHARE and FOR UPDATE require update permission on at least one column.
-- The singleton CHECK prevents a runtime role from changing the key of the spending gate.
GRANT UPDATE (singleton) ON web_spend_control TO podgen_api, podgen_worker;
GRANT UPDATE (project_id) ON project_members TO podgen_api, podgen_worker, podgen_operator, podgen_catalog;
GRANT UPDATE (created_at) ON web_accounts TO podgen_api, podgen_worker;
GRANT SELECT (account_id,suspended_at) ON web_accounts TO podgen_worker;
GRANT UPDATE (revision) ON web_memberships TO podgen_worker, podgen_operator;
GRANT UPDATE (created_at) ON web_workspaces TO podgen_api, podgen_operator;

-- Admission, pause, lease settlement and corrections all preserve the immutable credit trail.
GRANT INSERT ON web_credit_entries TO podgen_api, podgen_worker, podgen_operator;
GRANT USAGE ON SEQUENCE web_credit_entries_sequence_seq TO podgen_api, podgen_worker, podgen_operator;
GRANT UPDATE (balance,held) ON web_credit_accounts TO podgen_api, podgen_worker, podgen_operator;
GRANT UPDATE (state) ON web_purchases TO podgen_api, podgen_worker, podgen_operator;
GRANT UPDATE (amount_usd,reserved_usd,outcome,evidence_id) ON web_provider_dispatches
  TO podgen_api, podgen_worker, podgen_operator;
GRANT UPDATE ON web_commands, web_auditions, episode_production_runs TO podgen_api, podgen_worker;
GRANT INSERT ON episode_production_events, episode_milestones TO podgen_api, podgen_worker;

-- Browser sessions, show settings and the credit hold. The API cannot write provider replies.
GRANT SELECT, INSERT ON web_accounts, web_login_attempts, web_sessions, web_shows,
  web_show_revisions, web_audition_contexts, web_audio_waveforms TO podgen_api;
GRANT SELECT ON web_voice_catalog, web_voice_catalog_revocations, web_voice_samples TO podgen_api;
GRANT DELETE ON web_login_attempts TO podgen_api;
GRANT UPDATE (revoked_at) ON web_sessions TO podgen_api, podgen_operator;
GRANT UPDATE ON web_shows, web_audition_contexts, web_memberships TO podgen_api;
GRANT UPDATE (archived) ON web_episodes TO podgen_api;
GRANT INSERT ON projects, project_members, web_memberships, web_workspaces, web_commands,
  web_episodes, web_auditions, episode_production_runs, web_spend_admissions, web_purchases,
  media_block_hashes TO podgen_api;
GRANT UPDATE (admission_day,admissions) ON web_credit_accounts TO podgen_api;
GRANT UPDATE (current_admission) ON web_purchases TO podgen_api;
GRANT INSERT ON web_security_events TO podgen_api, podgen_operator;

-- A reader can be first to encounter a stale dependency list after revalidation.
-- Rebuild only the derived projection and its trigger-maintained exceptions.
-- The API cannot write the immutable manifests, entries, or withdrawals.
GRANT INSERT ON execution_series_resources TO podgen_api, podgen_worker;
GRANT INSERT, DELETE ON execution_series_exceptions TO podgen_api, podgen_worker;
GRANT INSERT, DELETE, UPDATE (active) ON execution_input_points TO podgen_api, podgen_worker;
GRANT INSERT, UPDATE (owner_versions,resource_hash) ON execution_input_expansions TO podgen_api, podgen_worker;
-- A committed outcome may predate validation or survive an interrupted certification.
GRANT INSERT ON writing_outcome_validations TO podgen_api, podgen_worker;

-- Generation has no browser credentials, subject identifiers or membership management.
GRANT INSERT ON evaluator_blob_classifications, evaluator_protected_hashes,
  blobs, artifact_blobs, media_block_hashes, runtime_records, runtime_links,
  runtime_artifact_refs, runtime_blob_refs, runtime_runtime_refs, semantic_execution_links,
  hosted_research_heads, evaluation_writing_runs, evaluation_model_invocations, evaluation_model_turns,
  evaluation_invocation_events, execution_entries, execution_heads,
  execution_objects, execution_attempt_states, execution_step_states, execution_provider_calls,
  execution_input_sets, execution_state_inputs,
  execution_tool_results, web_provider_dispatches TO podgen_worker;
GRANT USAGE ON SEQUENCE evaluation_invocation_events_sequence_seq TO podgen_worker;
GRANT UPDATE ON hosted_research_heads, evaluation_writing_runs, execution_heads, execution_attempt_states,
  execution_step_states TO podgen_worker;
GRANT UPDATE (dispatch_counts) ON web_purchases TO podgen_worker;
GRANT SELECT, INSERT ON source_search_indexes, source_search_documents, source_search_dependencies,
  source_search_chunks, source_search_document_chunks, source_search_memberships, source_search_results,
  source_search_scope_dependencies, source_search_builds TO podgen_worker;
GRANT UPDATE ON source_search_documents, source_search_chunks, source_search_document_chunks
  TO podgen_worker;
GRANT UPDATE (project_id) ON source_search_indexes TO podgen_worker;
GRANT UPDATE (project_id) ON source_search_builds TO podgen_worker;
GRANT UPDATE (project_id) ON source_search_memberships TO podgen_worker;
GRANT DELETE ON source_search_indexes TO podgen_worker;

-- Separate operators own customer adjustments, account suspension and emergency spending control.
GRANT SELECT ON web_security_events, web_accounts, web_sessions, web_login_attempts TO podgen_operator;
GRANT DELETE ON web_login_attempts, web_sessions TO podgen_operator;
-- Receipt reconciliation locks the original job before the credit account.
-- No grant on status, approval, lease, result or input fields.
GRANT UPDATE (created_at) ON web_commands, web_auditions TO podgen_operator;
-- Bounded purges use FOR UPDATE SKIP LOCKED. No session or login hash may be rewritten.
GRANT UPDATE (expires_at) ON web_login_attempts TO podgen_operator;
GRANT UPDATE (suspended_at) ON web_accounts TO podgen_operator;
GRANT UPDATE (enabled,revision) ON web_spend_control TO podgen_operator;
GRANT INSERT ON web_credit_accounts TO podgen_operator;
GRANT SELECT, INSERT ON web_voice_catalog, web_voice_catalog_revocations TO podgen_operator;
GRANT SELECT ON web_voice_samples TO podgen_operator;
-- Optional offline sample preparation uses its own trusted credential. No browser,
-- queue, customer account, credit or provider billing privileges are required.
GRANT SELECT (project_id) ON web_workspaces TO podgen_catalog;
GRANT SELECT (project_id,run_id,actor_id,execution_storage) ON evaluation_writing_runs TO podgen_catalog;
GRANT SELECT ON projects, project_members, blobs, blob_access_revocations, media_block_hashes,
  runtime_records, runtime_artifact_refs, runtime_blob_refs, runtime_runtime_refs, runtime_links,
  semantic_execution_links, evaluator_blob_classifications, evaluator_protected_hashes,
  protected_byte_hashes, execution_record_withdrawals, execution_entry_denials, revision_links,
  artifact_blobs, catalog_publications, execution_entries, execution_input_resources,
  revalidation_privacy_links TO podgen_catalog;
GRANT INSERT ON runtime_records, runtime_links, runtime_artifact_refs, runtime_blob_refs, runtime_runtime_refs,
  blobs, media_block_hashes, evaluator_blob_classifications, evaluator_protected_hashes TO podgen_catalog;
GRANT SELECT, INSERT ON web_voice_samples, web_voice_catalog, web_voice_catalog_revocations TO podgen_catalog;
COMMIT;
