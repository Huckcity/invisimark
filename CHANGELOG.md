# Changelog

Notable changes to Invisimark, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
version numbers follow [PEP 440](https://peps.python.org/pep-0440/), so a release candidate is written `0.2.0rc1`
and its git tag `v0.2.0rc1`.

Every release has a dated section here before it is tagged; the release build refuses a tag without one and ships the
section as its release notes. Measured figures are not repeated here: they live in `bench/results/`, and the README's
numbers are generated from those files.

## [Unreleased]

### Changed

- The false-accusation study now runs whole, every week, in one CI run on the pinned open clips (each clip unmarked,
  and marked as the video benchmark marks it) and the sample images, so every run the README counts comes from one
  recorded commit and ffmpeg build. Until now its video runs came from a run on 3 October whose commit and ffmpeg
  build were not recorded. A video run's wrong key no longer depends on where the file is, so a rerun of
  `bench/null_study.py` anywhere uses the same keys, and `bench/readme_numbers.py` checks every figure in the study's
  summary against its rows.

## [0.2.1] - 2026-12-08

Corrects the false-accusation figure that 0.2.0 published in its README, which is also this package's PyPI page: the
study counted every image run twice. The code is unchanged apart from a comment.

### Added

- Released versions are tagged in the public repository, starting with `v0.2.0`. Each tag is on the commit whose files
  match the release's PyPI sdist and wheel byte for byte, and its message lists their sha256.

### Fixed

- The false-accusation study (`bench/null_study.py`) gave both of its key repeats for an image the same wrong key, so
  every image measurement was run and counted twice: the README said 260 runs where 150 were distinct. Each repeat now
  has its own key and label, and `bench/readme_numbers.py` refuses a results file that counts one run twice. The image
  half was rerun in CI with two different keys per image and size: 280 runs, and still no false accusation
  (`bench/results/null_study.txt` says what ran where).

## [0.2.0] - 2026-12-06

First release, and the first published to PyPI (`uv tool install invisimark`, `pipx install invisimark` or
`pip install invisimark`). The code is 0.2.0rc2's, so the changelog's 0.2.0rc1 and 0.2.0rc2 sections list everything
this release contains. Files marked by this release name `https://github.com/Huckcity/invisimark` as the C2PA detector.

### Changed

- The README's install section starts with the PyPI package; installing from a checkout still works.

## [0.2.0rc2] - 2026-12-05

Second release candidate. The C2PA detector URL is now the one the final release will carry, and the release build
rehearses the PyPI upload (`uv publish --dry-run`). Not published.

### Changed

- The C2PA manifest's `app.invisimark.marking` assertion now names `https://github.com/Huckcity/invisimark` as the
  `detector`, instead of `https://invisimark.app`, which has never served a detector. The repository holds the
  specification and the reference detector, and a repository URL cannot lapse and be bought by someone else the way a
  domain can. Files marked with 0.2.0rc1 or an earlier source build keep the old URL; neither was published. The
  package metadata now lists the source, specification and changelog URLs. `invisimark check --json` reports the
  manifest's `detector`.
- The `keygen` / `issue` / `trace` example at the top of the README is now a recorded run on open test footage
  (`bench/results/transcript.md`, re-recorded by `bench/transcript.py` with the weekly video benchmark) instead of
  illustrative numbers.

### Fixed

- Marking video with an ffmpeg that has no libx264 encoder (such as Fedora's default `ffmpeg-free`) now stops
  with a message saying so, instead of a traceback from inside calibration. A missing `ffmpeg` or `ffprobe` is
  reported the same way.

## [0.2.0rc1] - 2026-12-02

Release candidate for the first release. It exists to prove the release build end to end; it is not published to PyPI
or to a container registry.

### Added

- Leak tracing: `keygen`, `issue FILE --to NAME ...` (one individually marked copy per recipient, recorded in a local
  ledger), `trace LEAKED` (names the recipient, or says the mark is present but nobody can be named, or that there is
  no mark) and `inspect`. Works on images and video, entirely locally.
- Courses: `course issue|trace` marks A/B variants of each segment, so a whole course is rendered once per lesson rather
  than once per student.
- Marking AI output: `mark` adds the public `invisimark-public-v1` watermark and, given a certificate and key, a signed
  C2PA manifest; `check` lets anyone look for either. `dev-cert` makes a throwaway certificate for testing.
  `report-key`, `check --report-key` and `verify-report` produce and verify signed detection results. The detection
  format is documented in `docs/spec.md`.
- `serve`: a local web app bound to 127.0.0.1 with a per-launch token.
- `host`: a public, anonymous, capped service (`docs/self-hosting.md`), and a Dockerfile that runs it.
- Benchmarks: the video, image and AI-marking attack matrices, the false-accusation study and the AI false-positive
  study in `bench/`, with results in `bench/results/`. Video footage is fetched from a pinned source and verified by
  checksum; `bench/readme_numbers.py` regenerates the README's figures from the results files.
- `docs/article-50.md`: what the AI marking does and does not cover against Article 50 of the EU AI Act.
