"""Shared immutable paid-attempt and local-processing history layout."""


def revisions(journal, key):
    values, number = [], 1
    root = key + ":processing:"
    with journal.read_operation():
        prepared = journal.get(root + "1")
        while prepared is not None:
            key = root + str(number)
            number += 1
            result, failure, following = journal.get_many(
                [key + ":result", key + ":failure", root + str(number)]
            )
            values.append(dict(key=key, prepared=prepared, result=result, failure=failure))
            prepared = following
    return values


def attempts(journal, key):
    rows = []
    with journal.read_operation():
        prepared = journal.get(key + ":attempt:1:prepared")
        while prepared is not None:
            number = len(rows) + 1
            where = f"{key}:attempt:{number}"
            intent, receipt, following = journal.get_many(
                [where + ":submit", where + ":receipt", f"{key}:attempt:{number + 1}:prepared"]
            )
            rows.append(
                dict(
                    key=where,
                    number=number,
                    prepared=prepared,
                    intent=intent,
                    receipt=receipt,
                    processing=revisions(journal, where),
                )
            )
            prepared = following
    return rows
