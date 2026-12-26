---
status: accepted
date: 2026-12-26
---

# The review room's rating model: four scales where 5 is always best, a reason per rating, and the old data keys

Every option on a question card is rated on four scales. The page names them **Easy to use**, **Gets it right**, **Safe to do** and **Cheap to build**, and 5 is the best score on every one of them, also for risk and cost. Each rating may carry a short reason (`{"score": 4, "why": "dates become plain text"}`); a bare number still works for old rounds. The fixed meaning of each score on each scale, its anchor, lives in one file, `page/scales.js`, and Claude rates against it. The data keys stay `user_experience`, `correctness`, `risk` and `cost`.

The leader asked "what does correctness 4 mean?" and read "risk 5" as high risk. Names that say what 5 means, anchors and reasons make a rating readable without a legend.

## Considered Options

- **Keep "Risk" and "Cost" with 5 = least risk and lowest cost.** Rejected: the label reads backwards, as the leader's question showed.
- **Rename the data keys too.** Rejected: every stored round and every test would need a migration, for no gain to the reader. The keys are data; the names are what people read.
- **Ratings without reasons.** Rejected: a bare number says nothing about why an option got it.

## Consequences

- Do not "fix" `risk` back to 5 = high risk, and do not rename the keys to match the labels: both break stored rounds.
- A new scale needs a key, a name, five anchors in `page/scales.js`, and a server rule that accepts it.
