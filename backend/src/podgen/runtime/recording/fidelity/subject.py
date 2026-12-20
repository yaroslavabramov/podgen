from ..subjects import synthesis_result


def resolve(journal, subject_ref, *, kind="synthesis_result"):
    if kind == "local_master":
        from podgen.runtime.recording.replacement_subject import resolve as local_subject

        return local_subject(journal, subject_ref)
    if kind == "assembly":
        from ..assembly.subject import resolve as assembly_subject

        return assembly_subject(journal, subject_ref)
    return synthesis_result(journal, subject_ref)
