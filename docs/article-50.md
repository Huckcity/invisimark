# Marking AI output: what Invisimark does and does not cover

This is a plain mapping from the "two machine-readable layers" idea in the EU Code of Practice on Transparency of
AI-Generated Content (Measure 1.1, the layering measure the README cites) to what Invisimark does today. It is not legal advice, and using
Invisimark does not by itself make anyone compliant with Article 50 of the AI Act. Read the Code and the Regulation
for the obligations themselves; we have not checked every date or wording against the Official Journal.

Every number below is a link to a result file in this repository, produced by the scripts next to it in `bench/`.
If a claim has no link, treat it as a description of what the code does, not a measurement.

## What it does

| Layer or need | What Invisimark provides | Where to see it |
|---|---|---|
| Machine-readable signed metadata | `invisimark mark` writes a C2PA manifest, signed with the certificate you supply, with a time stamp | `src/invisimark/ai.py`, `docs/spec.md` |
| Imperceptible watermark | A public mark from a published key, about 43 dB PSNR at the default strength | `bench/results/ai.md` |
| Detection that anyone can run, locally | `invisimark check FILE` runs offline and exits 0 if a mark is found, 1 if not | `docs/spec.md` |
| Signed detection results | `check --report-key` and `verify-report` produce and verify them | `docs/spec.md` |
| Provider recognises its own output | Optional private tile (`--provider-key`) | `bench/results/ai-provider.md` |

## What it does not do

* **Text and audio** are not covered. Images and video only.
* **Real signing identity.** `invisimark dev-cert` makes a throwaway certificate for trying things out. A signature
  is only as trustworthy as the certificate behind it; getting one is your job.
* **Defeating a determined person.** The public key is published, so the public mark can be removed or copied
  (`bench/results/ai-adversarial.md`: subtracting the published tile left 0 of 12 detected; copying the pattern onto
  another image gave a false "marked" on 11 of 12). It helps with accidental loss, such as recompression.
* **Regeneration.** No generative model was run in the benchmarks, so real regeneration may do much better than the
  stand-ins we used.
* **Natural photographs only.** The corpus is not model output.
* **Origin.** The mark says "marked as AI", not who made the file. Only signed metadata shows origin, and many
  platforms strip it.
* **Large tilts and mixed rescaling** are missed (`bench/results/ai.md`: 0 of 12 at a 25 degree tilt).
* **False positives:** none on 768 variants of 24 unmarked images (`bench/results/ai-null.txt`), but the variants
  are not independent, so the bound is optimistic.

## Reproduce it

```
uv sync
uv run python bench/ai.py robust
uv run python bench/ai.py null
uv run python bench/adversarial.py
```

The corpus is the photographs bundled with scikit-image, so no footage is needed. If you find a case where a result here does not
reproduce, please open an issue with the command and output.
