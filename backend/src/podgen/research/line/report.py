"""The researcher's findings as a supplemental report: each item names the page it was read from."""


def render(config, findings, leads):
    # A question bound to script turns is one order shared by every run that asks it, and each run
    # names its sources itself. Its report cites pages by URL; a run's own line cites its sources.
    shared = "script_context" in config.assignment
    lines = ["# " + config.assignment["user_request"], ""]
    for item in findings:
        lines += [
            "## " + item["title"],
            "",
            item["what"] + " " + item["significance"],
            "",
            "> " + item["quote"],
            "",
            f"Source: {item['url']}"
            if shared
            else f"Source {item['source_id']}, characters {item['start']}–{item['end']}: {item['url']}"
            if "start" in item
            else f"Source {item['source_id']}: {item['url']}",
            "",
        ]
    if leads:
        lines += ["## Open leads", ""]
        lines += [
            "- " + row["description"] + (" — " + row["why_unconfirmed"] if row["why_unconfirmed"] else "")
            for row in leads
        ]
        lines.append("")
    return "\n".join(lines)
