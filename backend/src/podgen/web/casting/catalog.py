"""A hosted workspace may use explicitly released samples, never another workspace's recordings."""

from itertools import batched

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.database import json_text, one, query

from .studio_voices import rows as studio_voices

PAGE_SIZE = 50

# A customer project can never act as a publisher. Both an operator withdrawal
# and withdrawal of the underlying bytes must remove discoverability and playback.
_ACTIVE = """
    FROM web_voice_catalog c
    JOIN web_voice_samples s USING(project_id,sample_key,voice_id)
    JOIN project_members m ON m.project_id=c.project_id AND m.actor_id=c.published_by AND m.role='operator'
    WHERE NOT EXISTS (SELECT FROM web_workspaces w WHERE w.project_id=c.project_id)
      AND NOT EXISTS (SELECT FROM web_voice_catalog_revocations v WHERE v.sample_key=c.sample_key)
      AND NOT EXISTS (SELECT FROM blob_access_revocations v
                      WHERE v.project_id=c.project_id AND v.sha256=s.audio_blob->>'sha256')
"""


def _profile(preset):
    synthesis = preset.config.settings.audio_profile.synthesis
    return digest(
        dict(
            language=preset.config.output_language,
            synthesis=synthesis.model_dump(mode="json", exclude={"voice_id"}),
        )
    )


def page(web, preset, search="", cursor="", *, identities=None):
    """Resolve a bounded page or exact cast in a single live lookup."""
    if web is None or not web.hosted:
        raise AccessDenied()
    with web.repo.database.read_transaction() as tx:
        web.authorize(tx)
        return _page(tx, preset, search, cursor, identities)


def require_selection(tx, preset, identities):
    """Validate a cast inside the authorized show write, without opening another connection."""
    voices, _ = _page(tx, preset, "", "", identities)
    if identities != {voice["id"] for voice in voices}:
        raise ContractError("voice_not_available")


def _page(tx, preset, search, cursor, identities):
    if identities is not None and len(identities) > PAGE_SIZE:
        raise ContractError("voice_sample_batch_too_large")
    if preset.config.settings.audio_profile.synthesis.provider != "gemini":
        raise ContractError("voice_library_not_supported_for_profile")
    records = query(
        tx,
        f"""SELECT c.voice_id,c.details {_ACTIVE}
        AND c.profile_hash=:profile AND c.voice_id COLLATE "C" > :cursor
        AND (CAST(:voices AS text[]) IS NULL OR c.voice_id=ANY(CAST(:voices AS text[])))
        AND strpos(lower(concat_ws(' ',c.voice_id,c.details->>'name',c.details->>'description')),
                   lower(:search)) > 0
        ORDER BY c.voice_id COLLATE "C" LIMIT :limit""",
        profile=_profile(preset),
        voices=None if identities is None else list(identities),
        cursor=cursor or "",
        search=search,
        limit=PAGE_SIZE + 1,
    ).mappings()
    combined = {
        r["id"]: r
        for r in studio_voices(search)
        if r["id"] > (cursor or "") and (identities is None or r["id"] in identities)
    }
    for row in records:
        data = row["details"]
        combined[row["voice_id"]] = dict(
            id=row["voice_id"],
            type="prebuilt",
            display_name=data["name"],
            description=data.get("description", ""),
            language_code=data.get("language"),
            gender=data.get("gender"),
        )
    keys = sorted(combined)
    selected = keys[:PAGE_SIZE]
    return [combined[k] for k in selected], selected[-1] if len(keys) > PAGE_SIZE else None


def lookup(tx, keys):
    if len(keys) > 100:
        raise ContractError("voice_sample_batch_too_large")
    return {
        row["sample_key"]: dict(row)
        for row in query(
            tx,
            f"""SELECT s.*,c.published_by {_ACTIVE} AND c.sample_key=ANY(CAST(:keys AS text[]))""",
            keys=list(keys),
        ).mappings()
    }


def require_operator(web, tx):
    if web.hosted:
        raise AccessDenied()
    web.authorize(tx, write=True)
    web.repo.authorize_project(tx, web.project, operator=True)


def excluded(web, keys):
    """Exclude permanent withdrawals before budgeting or starting any synthesis."""
    skipped = set()
    with web.repo.database.read_transaction() as tx:
        require_operator(web, tx)
        for group in batched(keys, 100):
            for row in query(
                tx,
                """SELECT c.sample_key,c.project_id,c.published_by,
                          (v.sample_key IS NOT NULL OR EXISTS (
                              SELECT FROM blob_access_revocations b WHERE b.project_id=s.project_id
                              AND b.sha256=s.audio_blob->>'sha256'
                          )) AS withdrawn
                   FROM web_voice_catalog c JOIN web_voice_samples s USING(project_id,sample_key)
                   LEFT JOIN web_voice_catalog_revocations v USING(sample_key)
                   WHERE c.sample_key=ANY(CAST(:keys AS text[]))""",
                keys=list(group),
            ).mappings():
                if row["withdrawn"]:
                    skipped.add(row["sample_key"])
                elif row["project_id"] != web.project or row["published_by"] != web.repo.actor_id:
                    raise Conflict("voice_catalog_publication_unavailable")
    return skipped


def publish(web, records):
    """Operator-only release of a complete batch. An earlier withdrawal is permanent."""
    with web.repo.database.transaction() as tx:
        require_operator(web, tx)
        for keys in batched(sorted(records), 100):
            _release(web, tx, {key: records[key] for key in keys})
    return len(records)


def _release(web, tx, records):
    pending = []
    for key, (preset, voice) in records.items():
        pending.append(
            dict(
                key=key,
                profile=_profile(preset),
                voice=voice["id"],
                details={k: voice.get(k) for k in ("name", "description", "language", "gender")},
            )
        )
    # Only the blind listening copy of a native, completed result is eligible.
    query(
        tx,
        """INSERT INTO web_voice_catalog(sample_key,project_id,published_by,voice_id,profile_hash,details)
           SELECT s.sample_key,s.project_id,:actor,s.voice_id,d.profile,d.details
           FROM jsonb_to_recordset(CAST(:batch AS jsonb)) AS d(key text,profile text,voice text,details jsonb)
           JOIN web_voice_samples s ON s.project_id=:p AND s.sample_key=d.key AND s.voice_id=d.voice
           JOIN runtime_records r ON r.project_id=s.project_id
              AND r.record_id=CAST(s.result_ref->>'record_id' AS uuid)
              AND r.record_kind=s.result_ref->>'record_kind'
              AND r.payload->>'contract'='audio-sample-result/1'
              AND CAST(r.payload->'blind_audio_blob' AS jsonb)=s.audio_blob
           ORDER BY s.sample_key ON CONFLICT DO NOTHING""",
        p=web.project,
        actor=web.repo.actor_id,
        batch=json_text(pending),
    )
    published = lookup(tx, records)
    if any(
        key not in published
        or published[key]["project_id"] != web.project
        or published[key]["published_by"] != web.repo.actor_id
        or published[key]["voice_id"] != voice["id"]
        for key, (_, voice) in records.items()
    ):
        raise Conflict("voice_catalog_publication_unavailable")


def revoke(web, sample_key):
    with web.repo.database.transaction() as tx:
        require_operator(web, tx)
        if not one(
            tx,
            "SELECT 1 FROM web_voice_catalog WHERE project_id=:p AND sample_key=:key",
            p=web.project,
            key=sample_key,
        ):
            raise ContractError("unknown_voice_publication")
        query(
            tx,
            """INSERT INTO web_voice_catalog_revocations(sample_key,revoked_by)
               VALUES(:key,:actor) ON CONFLICT DO NOTHING""",
            key=sample_key,
            actor=web.repo.actor_id,
        )
