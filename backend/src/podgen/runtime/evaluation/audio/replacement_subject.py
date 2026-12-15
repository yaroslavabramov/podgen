from uuid import UUID

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError


def resolve(journal, ref):
    result = journal.base.read(ref)
    if result.get("contract") != "audio-local-master/1" or result["comparison_run_id"] != str(journal.run_id):
        raise ContractError("local_master_outside_comparison")
    key = "local-master:" + str(UUID(result["version_id"])) + ":result"
    if journal.ref(key) != ref or journal.get(key) != result:
        raise ContractError("local_master_not_registered")
    source = journal.base.read(RuntimeRef.model_validate(result["source_ref"]))
    return dict(
        kind="local_master",
        audio_ref=ref.model_dump(mode="json"),
        result=result,
        audio_blob=result["master_pcm_blob"],
        playback_audio_blob=result["master_pcm_blob"],
        audio_variant="human_replaced_final_playback_pcm",
        decoded_ref=None,
        playback_normalization=result["normalization"],
        source_ref=result["source_ref"],
        source=source,
        profile=result["profile"],
    )
