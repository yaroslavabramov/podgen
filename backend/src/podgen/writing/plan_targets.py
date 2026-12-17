"""Exact, server-enumerated plan addresses."""


def allowed_review_targets(candidate):
    paths = []

    def walk(value, prefix=""):
        if isinstance(value, dict):
            children = ((key.replace("~", "~0").replace("/", "~1"), child) for key, child in value.items())
        elif isinstance(value, list):
            children = ((str(index), child) for index, child in enumerate(value))
        else:
            return
        for key, child in children:
            path = prefix + "/" + key
            paths.append(path)
            walk(child, path)

    walk(candidate)
    return paths
