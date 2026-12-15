"""Recognize transparent Latin spellings of Russian words; uncertain pronunciations go to listening."""

import re

# Multiple common spellings are allowed only for a corresponding Russian grapheme.
# Match complete tokens so a shared prefix or a change of writing system alone cannot hide a discrepancy.
SPELLINGS = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "(?:e|ye)",
    "ё": "yo",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "й": "[iy]",
    "к": "[kc]",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "[sc]",
    "т": "t",
    "у": "u",
    "ф": "(?:f|ph)",
    "х": "(?:kh|h)",
    "ц": "(?:ts|c)",
    "ч": "ch",
    "ш": "sh",
    "щ": "shch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
}


def matches(latin, russian):
    parts = re.findall(r"кс|.", russian)
    pattern = "".join("(?:ks|x)" if part == "кс" else SPELLINGS[part] for part in parts)
    return re.fullmatch(pattern, latin) is not None
