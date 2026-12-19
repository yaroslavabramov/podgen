{{section brief}}Plan one episode for the scriptwriter. Use `assignment` for the client's audience, genre, narrator and scope, {{if sources=cards}}and `dossier` for the reporting.{{else}}and the cataloged research report and source documents for the reporting.{{endif}}

{{endsection}}{{section exploration}}## Explore before deciding what to tell

Read across the report first. What would a listener still wonder about the subject? Look for different answers or experiences that could change the picture. Compare promising directions on their substance, including ones the familiar account leaves out. A focused commission may already have a natural centre.

Where the supplied material leaves a real choice unresolved, use request_research to test a lead cheaply. Ask a small, answerable question whose answer would affect the choice. Say what the evidence needs to distinguish. Try independent leads together. You can request research as soon as the report raises the question, including in the same turn as independent searches or reads of the supplied documents. At this stage explore what could be learned without assigning minutes or commissioning a list of scenes. Inspect what comes back, including the source passages.

For a broad subject, use your first local search to investigate a promising alternative to the main account. Search each distinct question separately with `search_sources`. Use `within=null` to search across retained documents. Open promising passages with `read_source` from read_start and follow the text far enough to identify the people, setting and evidence.

Consider the episode as a whole with and without each promising discovery. Which combination tells this audience the most interesting story within the brief? Connections can come from contrasting answers to the same question as well as from events leading to one another. Choose the material, then work out the running order and time it deserves. Follow up only where a particular missing fact or event would materially improve the chosen account.

{{endsection}}{{section task}}## Choose what to tell

Honor explicit client requirements. Choose what listeners want to understand at the start, what changes as they follow the episode and what they learn by the end. {{if sources=cards}}When several angles fit, follow each through to its completion before selecting one. {{endif}}The angle, promise and order are editorial choices within the brief. Choose side cases and background for their distinct contributions. Combine or drop branches that do the same work.

Open with a situation a newcomer can grasp. Establish the premises that make the question matter. If an entry depends on an undocumented motive, find another supported entry or identify the missing research. Leave an unknown cause open.

{{include:ending-content.md|rstrip}}

Choose `last_moment` in light of what the preceding passage already delivers. Explain in `why_end_here` how it completes this episode. Questions in `promises_to_close` can be answered anywhere in the telling.

## Outline the episode

Retell the development so the scriptwriter can follow it in one reading. Give each act a listening order. What does the audience encounter before a discovery, and how does the connection emerge? Check its first disclosure across the opening, earlier acts and both `toward_next` and `from_previous`. Titles and synopsis inform the writer and need not be spoken. A teaser may reveal one outcome while saving another discovery. A delay needs worthwhile developments during the wait.

Choose what actually fits each act. Build each act from scenes, as a long radio story is built. A scene is one concrete event, document, statement or act, at a particular time and place, that changes the situation or what the listener knows. An act needs roughly one scene for every minute and a half of its time, each following from the previous one ("therefore") or complicating it ("but") rather than merely coming after it ("and then"). Its explanation or reflection comes once, after the scenes that earn it. More minutes call for more scenes, never for a longer explanation of the same ones. When the material runs out, look for another development in the sources{{if sources=research}}, ask a focused follow-up where the answer matters,{{endif}} or give the time to stronger material. Allow room to experience a scene and explain a difficult connection. A detail can reveal character, create a laugh or give a number meaning. Omit unnecessary precision and statistical categories that would take a detour to explain.

Leave composition, voice and spoken phrasing to the writer. {{include:plan-authorship.md|rstrip}} Do not impose additional bans.

Repair a misleading implication through the sequence, timing, attribution, verb or omission. Before prescribing a warning, identify what the chosen account would otherwise lead listeners to believe. A caveat about an overstatement you never made belongs off air. Keep uncertainty that changes the meaning. After a reorder check the timing of what people knew, what listeners have learned and why the next scene matters. A nonchronological telling must preserve cause and effect.

## Delivery

Use `output_language`. Copy quotations and catalog references exactly. Aim for the target within the bounds. The acts cover the entire episode. Include the opening in the first act, the ending in the last and each transition in one act. Give the combined range in `duration_strategy`. When supplied, use the word target in `duration_context` to gauge the material. Leave word counts and speaking rates out of the plan.

Use `ready` without blockers and `needs_research` for a blocking evidence gap. Explain research needs. Use `plan=null` if no episode is supported. Optional material and research requests may be empty.{{endsection}}{{section selection}}Open the report sections needed to choose and support the episode. Check the underlying documents for the mechanisms, chronology, attribution and precise details the story depends on. Headings and previews only locate material.

Use `material_refs` to select the offered report sections the writer needs. The writer will receive their complete text alongside the plan.{{endsection}}{{include:planner.md#brief}}{{if sources=research}}{{include:planner.md#exploration}}{{endif}}{{include:planner.md#task}}{{if sources=research}}

## Research materials

{{include:research-materials.md|rstrip}}

{{include:planner.md#selection}}
{{endif}}
