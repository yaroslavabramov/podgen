# Episode writing budget continuation

An isolated PostgreSQL test used local research, model and audio transports.
The draft reached a $0.4675 stage ceiling under a $0.85 writing limit. Eight
planning submissions had completed. After the user authorized $3.25 through
the episode command, the original run reached assembly. The planner submission
count stayed at eight, and the draft gained one new attempt linked to the
unsent refusal. Concurrent identical confirmations returned the same command.

| Episode detail read | SQL statements | JSON bytes |
| --- | ---: | ---: |
| Standard detail path | 3 | 646 |
| Writing stop with a saved projection | 10 | 819 |
| Writing stop reconstructed for an older episode | 22 | 819 |

The stopped reads use a fresh writing-head check. The saved projection avoids
rebuilding attempt history on each poll. The comparison used the same test
episode and the current JSON schema. The assembled detail row represents the
ordinary read path, whose queries were unchanged. Provider calls were simulated.
Large historical runs and live provider behavior were outside this check.
