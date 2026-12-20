# Writing reads only research packets

Status: accepted, 2026-12-20

Context. Writing accepted two input families: the research packet that
episodes produce, and hand-built card dossiers (`editorial-input/1` and `/2`)
with their own tools, prompt variants, staging importer and schemas. Only the
November evaluation cases and the cast preview still used cards.

Decision. The writing pipeline reads `research-editorial-input/1` only. The
cast preview no longer writes a scene with a model; the chosen voices read a
fixed text in one speech request.

Consequences. A writing experiment starts from an episode's research packet
or one prepared from a hosted research run. The preview lets a user hear the
voices, not the hosts' manner. The card cases remain in git history.
