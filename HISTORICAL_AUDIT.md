# Historical FEL replay

Run **Historical FEL replay** manually from Actions on main. The workflow uses a
pinned snapshot of the 344 historical reports, parser and audit script. It runs
the snapshot's mocked recovery test first. The 150 eligible reports enter Opus
in groups of ten. Only survivors proceed through Astra, Fable and final Astra.
The run logs report indices and votes. No catalog or list updates are made.

The live step maps the existing ANTHROPIC_API_KEY and OPENAI_API_KEY
repository secrets to the pinned script’s AUDIT_ environment variables.
No additional secrets are needed. The daily scraper shares this budget.
Check available quota and avoid overlapping audits or daily scrapes.
Batching and checkpoints reduce repeated work but cannot reserve quota.

After a provider error, restore capacity and dispatch again on main. Completed
batches are reused while the snapshot's Actions cache survives. Eviction or an
abrupt runner loss can require repeating work. A successful rerun also reuses
votes. Delete only the historical snapshot's caches for a fresh evaluation.
Keep the pinned commit reachable and review code, inputs and tests together
before changing the pin.
