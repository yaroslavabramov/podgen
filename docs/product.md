# Product

Podgen turns a topic into a researched, scripted and narrated podcast episode,
solo or with two hosts, in the language the user chooses.

## The episode

1. **Research.** Hosted research writes a report with cited sources. Podgen
   fetches and extracts the cited documents and keeps their text.
2. **Plan.** A planner proposes the story for one narrator. An editor and a
   separate qualifications reader review it; the planner revises it up to the
   allowed number of rounds. The accepted plan is pinned for the writer.
3. **Write.** The author drafts the script from the plan and the sources and
   can ask for more research mid-draft.
4. **Read.** Two independent readers judge the same script: a listener reading
   and a fact check against source passages. The author revises up to twice;
   both readers recheck each revision.
5. **Record.** Speech is synthesized in script order, or two host agents record
   the script as a conversation. Recognition checks the audio against the
   script; local fragments can be replaced. The master is assembled as WAV.
6. **Accept.** The user listens, requests fixes and accepts the episode.

## What it must guarantee

- Facts in the script are traceable to source passages; quotations and
  identifiers stay exact.
- A paid provider call is not repeated by accident. An interrupted episode
  resumes from saved results, and spending stays within the episode dollar
  limit and the global stop switch.
- Workspaces are isolated. Owners and editors start generation; viewers read.
  Provider requests and responses stay in a private archive.
- Fetching sources cannot reach internal networks.
- Model-facing inputs are compact; complete records stay in the archive so an
  operator can see exactly what a model received.

## Not in scope

User billing, public publishing of episodes, and per-service request quotas.
