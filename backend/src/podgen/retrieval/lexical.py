"""Language and token boundaries shared by index builders and queries."""

import re
import unicodedata
from functools import lru_cache

from langdetect import DetectorFactory, LangDetectException, detect

DetectorFactory.seed = 0
TOKEN = re.compile(r"\w+(?:[-./]\w+)*", re.UNICODE)


def words(text):
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    return TOKEN.findall(unicodedata.normalize("NFKC", text).casefold())


@lru_cache(maxsize=128)
def language(sample):
    try:
        return detect(sample)
    except LangDetectException:
        return "simple"
