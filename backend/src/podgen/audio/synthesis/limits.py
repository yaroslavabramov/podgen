"""Request sizes shared by speech adapters and the episode partitioner."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ScriptLimits:
    max_units: int | None = None
    max_utterances: int | None = None
    utf16: bool = False
    separator: str = ""

    def units(self, text: str) -> int:
        return len(text.encode("utf-16-le")) // 2 if self.utf16 else len(text)

    def fits(self, units: int, count: int) -> bool:
        if not count or self.max_utterances is not None and count > self.max_utterances:
            return False
        total = units + (count - 1) * self.units(self.separator)
        return self.max_units is None or total <= self.max_units

    def accepts(self, utterances) -> bool:
        return self.fits(sum(self.units(row.text) for row in utterances), len(utterances))

    def stop(self, text: str, start: int, characters: int) -> int:
        """The exclusive character offset that fits an empty request. Never split a surrogate pair."""
        end = min(len(text), start + characters)
        if self.max_units is None:
            return end
        end = min(end, start + self.max_units)
        if self.utf16:
            remaining = self.max_units
            for i in range(start, end):
                remaining -= 2 if ord(text[i]) > 0xFFFF else 1
                if remaining < 0:
                    return i
        return end


UNRESTRICTED = ScriptLimits()
