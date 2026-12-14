"""Collect a line's results. Only the script and historical profiles require evidence spans."""

from podgen.research.hosted.contracts import LINE_SYNTHESIS
from podgen.research.hosted.corpus_acquisition import canonical_url

from .quotations import verify


class Findings:
    def __init__(self, version):
        self.synthesis = version == LINE_SYNTHESIS
        self.items, self.rejected, self.leads = [], [], []
        self._pages = {}
        self._seen = set()

    def add(self, parsed, reads, reader, index):
        if self.synthesis:
            self._remember(reads)
            new, wrong = self._summaries(parsed)
            leads = parsed.get("leads")
            for row in leads if isinstance(leads, list) else ():
                if not isinstance(row, dict):
                    continue
                description, why = row.get("description"), row.get("why_unconfirmed")
                if isinstance(description, str) and description.strip():
                    lead = dict(description=description, why_unconfirmed=why if isinstance(why, str) else "")
                    if lead not in self.leads:
                        self.leads.append(lead)
        else:
            new, wrong, leads = verify(parsed, reads, reader, self.items)
            self.leads = leads or self.leads
        self.items.extend(new)
        self.rejected.extend(dict(row, pass_index=index) for row in wrong)
        return len(new), len(wrong)

    def _remember(self, reads):
        for url, source_id in reads.items():
            key = canonical_url(url)
            if key and (source_id or key not in self._pages):
                self._pages[key] = source_id

    def _summaries(self, parsed):
        new, wrong = [], []
        for row in parsed["findings"]:
            if not isinstance(row, dict) or not all(
                isinstance(row.get(k), str) and row[k].strip() for k in ("what", "url")
            ):
                wrong.append(dict(reason="incomplete_finding", item=row))
                continue
            url = canonical_url(row["url"])
            if not url:
                wrong.append(dict(reason="invalid_source_url", item=row))
                continue
            item = {k: row[k] for k in ("what", "url")}
            for field in ("title", "significance"):
                item[field] = row[field] if isinstance(row.get(field), str) else ""
            key = tuple(item.values())
            if key not in self._seen:
                self._seen.add(key)
                new.append(item)
        return new, wrong

    def bind_sources(self, reader):
        """Acquire reported links once, including those supplied without a read_url turn."""
        if not self.synthesis:
            return
        missing = {}
        for item in self.items:
            key = canonical_url(item["url"])
            if key not in self._pages:
                missing.setdefault(key, item["url"])
        if missing:
            self._remember(reader.retain_links(list(missing.values())))
        for item in self.items:
            item["source_id"] = self._pages[canonical_url(item["url"])]
