"""Versioned multilingual studio voices from the official Gemini TTS catalog.

Source: https://aistudio.google.com/docs/speech-generation#prebuilt-voices
Checked 2026-12-02. Extended locale-specific voices are fetched separately.
"""

VOICES = dict(
    Zephyr="Bright",
    Puck="Upbeat",
    Charon="Informative",
    Kore="Firm",
    Fenrir="Excitable",
    Leda="Youthful",
    Orus="Firm",
    Aoede="Breezy",
    Callirrhoe="Easy-going",
    Autonoe="Bright",
    Enceladus="Breathy",
    Iapetus="Clear",
    Umbriel="Easy-going",
    Algieba="Smooth",
    Despina="Smooth",
    Erinome="Clear",
    Algenib="Gravelly",
    Rasalgethi="Informative",
    Laomedeia="Upbeat",
    Achernar="Soft",
    Alnilam="Firm",
    Schedar="Even",
    Gacrux="Mature",
    Pulcherrima="Forward",
    Achird="Friendly",
    Zubenelgenubi="Casual",
    Vindemiatrix="Gentle",
    Sadachbia="Lively",
    Sadaltager="Knowledgeable",
    Sulafat="Warm",
)


def rows(search=""):
    return [
        dict(id=k, type="prebuilt", display_name=k, description=v, language_code=None)
        for k, v in VOICES.items()
        if search.casefold() in (k + " " + v).casefold()
    ]
