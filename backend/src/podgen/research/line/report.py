"""Render the pinned report and label links by what was actually verified."""

from podgen.research.hosted.contracts import LINE_SYNTHESIS


def material(version, findings):
    synthesis = version == LINE_SYNTHESIS
    return dict(
        blocks=[],
        reported_sources=[
            dict(
                url=f["url"],
                origin="line_research_finding",
                evidence_status="reported_only" if synthesis else "read_and_quoted",
            )
            for f in findings
        ],
        source_list_scope="reported_links" if synthesis else "pages_read_and_quoted",
        annotation_offsets="none",
    )


def render(config, findings, leads):
    # Bound orders are shared across runs. Only the requesting run can assign its own S names.
    shared = "script_context" in config.assignment
    lines = ["# " + config.assignment["user_request"], ""]
    for item in findings:
        if item["title"]:
            lines += ["## " + item["title"], ""]
        lines += [" ".join(filter(None, (item["what"], item["significance"]))), ""]
        if "quote" in item:
            lines += ["> " + item["quote"], ""]
        label = "Source"
        if not shared:
            label += " " + item["source_id"] if item["source_id"] else " (document unavailable)"
            if "start" in item:
                label += f", characters {item['start']}–{item['end']}"
        lines += [f"{label}: {item['url']}", ""]
    if leads:
        lines += ["## Open leads", ""]
        lines += [
            "- " + row["description"] + (" — " + row["why_unconfirmed"] if row["why_unconfirmed"] else "")
            for row in leads
        ]
        lines.append("")
    return "\n".join(lines)
