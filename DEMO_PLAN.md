# Demo plan - stable Harari model by Tuesday 08:15

Target: a working demo at 8:15 AM Tuesday. "Stable" = the best measured model we have, served through translate.harar.dev, with numbers we can quote and a fallback that never shows a fabricated translation.

## Workstreams

| # | Workstream | Owner | State |
|---|---|---|---|
| 1 | Sentence MT training (v2 splits, wide LoRA) | AX | running on T4 |
| 2 | Latinization A/B: train on Harari in Latin-with-diacritics instead of Fidel (tokenizer cost, unification with Leslau material, convert back to Fidel/Arabic for display) | AX | dispatched |
| 3 | Translate app deploy at translate.harar.dev (container + tunnel ingress + DNS) | AX, needs runner token | app built, tunnel + DNS manageable via API |
| 4 | Demo page: the app + honest numbers + 3 canned examples with real outputs | AX | not started |
| 5 | Human checks: gold sample (200 entries), script review queue | Ash | tool ready |

## Schedule

- **Thu night**: finish the sentence MT run; start the Latinization A/B when the T4 frees up; keep the worker pool saturated.
- **Fri**: compare Fidel vs Latinized runs on the same eval; keep the winner; grow training data from the master parallel corpus.
- **Sat/Sun**: iterate on the winner (epochs, LoRA rank, data filters); deploy the translate app and wire translate.harar.dev end to end; build the demo page.
- **Mon**: freeze the model, regenerate exports, write the demo script, verify every number on the page.
- **Tue 08:15**: demo.

## Rules

- Every number on the demo page comes from a saved artifact - no rounding up.
- The app always shows confidence + alternatives, never a bare confident guess.
- Retrieval first, model second: covered words resolve from the 19k lexicon (98.1% top-1), the model handles OOV and sentences.
- Fallbacks: if the model is down, the app degrades to retrieval lookup and says so.

## What needs Ash

- The runner registration token for the deploy repo (translate.harar.dev).
- A go/no-go on applying the lexicon migration to corpus.harar.dev.
- Time for the gold sample + script review queue (both pages are ready).
