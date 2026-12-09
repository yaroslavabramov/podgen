"""The researcher's findings as a supplemental report: each item names its read source."""


def render(config, findings, leads):
    lines = ["# " + config.assignment["user_request"], ""]
    for item in findings:
        lines += [
            "## " + item["title"],
            "",
            item["what"] + " " + item["significance"],
            "",
            "> " + item["quote"],
            "",
            f"Source {item['source_id']}, characters {item['start']}–{item['end']}: {item['url']}"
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
