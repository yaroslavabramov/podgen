"""Bounded join clips and atomic publication of the assembly masters and result."""

from podgen.audio.media.recognition import clip

# Keep only a small page of join bytes in addition to the two full masters.
# A single large context clip may consume a page on its own.
_JOIN_BYTES = 8 * 1024 * 1024


def _clips(mapping, context, source_frames, source_rate, master, master_rate, master_frames):
    for i, left in enumerate(mapping[:-1]):
        boundary = left["assembly_end_frame"]
        start = max(0, boundary - round(context * source_rate))
        end = min(source_frames, boundary + round(context * source_rate))
        first, last = (
            max(0, round(start * master_rate / source_rate)),
            min(master_frames, round(end * master_rate / source_rate)),
        )
        audio, extraction = clip(master, first, last)
        yield (
            audio,
            dict(
                join_index=i + 1,
                at_master_frame=left["master_end_frame"],
                at_assembly_frame=boundary,
                left_part_result_ref=left["source_result_ref"],
                right_part_result_ref=mapping[i + 1]["source_result_ref"],
                assembly_range=dict(start_frame=start, end_frame=end),
                master_extraction=extraction,
                review_status="pending_actual_audio_review",
            ),
        )


def publish_assembly(journal, key, result, pcm, playback, context):
    timebase = result["playback_timebase"]
    clips = _clips(
        result["frame_map"],
        context,
        timebase["source_frames"],
        timebase["source_sample_rate_hz"],
        playback,
        timebase["playback_sample_rate_hz"],
        timebase["playback_frames"],
    )
    joined, metadata, values = [], [], []
    size = 0

    def attach(refs):
        return [dict(info, audio_blob=ref) for info, ref in zip(metadata, refs, strict=True)]

    for audio, info in clips:
        if values and (len(values) == journal.batch_size - 2 or size + len(audio) > _JOIN_BYTES):
            joined.extend(attach(journal.blob_many(values)))
            metadata, values, size = [], [], 0
        metadata.append(info)
        values.append((audio, "audio/wav"))
        size += len(audio)

    def build(refs):
        return {
            key: dict(
                result,
                joins=joined + attach(refs[2:]),
                assembly_pcm_blob=refs[0],
                master_pcm_blob=refs[1],
                playback_audio_blob=refs[1],
            )
        }

    journal.put_media([(pcm, "audio/wav"), (playback, "audio/wav"), *values], build)
