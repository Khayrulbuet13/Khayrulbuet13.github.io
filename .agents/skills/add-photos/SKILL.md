---
name: add-photos
description: Add a trip's travel photos to the /travel-diary/ page from a folder of originals. Use when the user wants to add photos / a trip / travel pictures to the website. Confirms trip details, runs scripts/add_photos.py (resize, strip metadata, upload to Cloudflare R2, append to data/photos.yaml), previews with hugo serve -D, and commits only data/photos.yaml.
---

# Add Photos

Add one trip to the Travel Diary page (`/travel-diary/`) from a folder of original photos. Khayrul is new to this tooling: do the work yourself, and explain each result in plain English (what happened, what he should check next).

How it fits together:

- Photo files live on Cloudflare R2, bucket `khayrul-photos`, served from `https://img.khayrul.me/` (`params.photosBaseURL` in `config.yml`). They are never in git.
- Only `data/photos.yaml` is in git. It lists every trip and its photos; the page is built from it.
- Credentials are in `.env` at the repo root (gitignored): `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`. Never print, echo, or commit them.

All scratch files (screenshots, temp lists) go to `/tmp`, never the workspace.

## Phase 1 — Gather inputs

Ask for, or confirm if the user already said:

1. **Folder of originals** (required) — a local folder with the trip's photos.
2. **Year** (required) — e.g. `2026`.
3. **Place name** (required) — format `"Yosemite, CA"` or `"Kyoto, Japan"`. Repeat visits must use the exact same spelling so the map groups them. Check existing names first:
   ```bash
   grep -h '^ *place:' data/photos.yaml | sort | uniq -c
   ```
4. **Month** (optional) — `YYYY-MM`, passed as `--date`.

Then check the folder exists and count images:

```bash
ls "<folder>" | grep -icE '\.(jpe?g|png|heic|heif|webp|tiff?)$'
```

If there are more than ~20, warn and suggest picking 5–15 favorites. Budget: about 50 photos a year for decades; each photo costs ~250 KB (web copy) + ~40 KB (thumbnail), and the R2 free tier is 10 GB. Whole albums add up fast. If he agrees, copy the picks into a folder under `/tmp` and use that.

## Phase 2 — Captions (optional)

Ask if he wants captions. Captions are not set by the script; they are edited afterwards in `data/photos.yaml` (the `caption:` field of each photo). If yes, collect them now and fill them in after Phase 3. See `references/photos-yaml.md` for the entry shape.

## Phase 3 — Run the script

```bash
uv run scripts/add_photos.py "<folder>" --year YYYY --place "Name" [--date YYYY-MM]
```

Other flags, only when needed:

| Flag | Use |
|---|---|
| `--lat X --lon Y` | Map dot position, when photos have no GPS |
| `--replace` | Redo a trip that already exists (same path) |
| `--no-upload` | Process and write YAML but skip R2 (dry run / offline) |
| `--data PATH` | Write to a different YAML file (testing) |
| `--key-prefix PREFIX` | Put files under a different R2 folder (testing) |

What the script does, so you can explain it:

- Fixes photo orientation (sideways phone photos).
- Makes a 2048px web copy (`<file>.webp`) and a 600px thumbnail (`<file>_t.webp`).
- Strips all hidden metadata (GPS, camera info) from the public files, but keeps the color profile so colors look right.
- Uploads both to R2 with a 1-year cache header (files never change once uploaded).
- Appends the trip to `data/photos.yaml` with `year`, `place`, `slug`, `path`, `date`, `lat`, `lon`, and `photos` (`file`, `w`, `h`, `caption`).

The map dot uses the exact average GPS of the trip's photos. This is intended: only the public image files are stripped, the trip location is meant to be shown.

If it fails:

- **No GPS in any photo** → ask the user for the place's coordinates, or look them up with a web search (e.g. "Yosemite Valley coordinates"), then rerun with `--lat X --lon Y`.
- **Trip already exists** (same place and same month) → ask if he wants to redo it; if yes, rerun with `--replace`. The same place in a different month is a new visit and needs no flag.
- Anything else → see *Troubleshooting*.

Afterwards, add any captions from Phase 2 to the new entry in `data/photos.yaml`.

## Phase 4 — Preview

1. If something already answers on port 1313 (`curl -s http://localhost:1313 >/dev/null`), reuse it if it is this site's hugo server; otherwise kill the stale process (`lsof -ti :1313 | xargs kill`) first.
2. Start in background: `hugo serve -D`
3. Open `http://localhost:1313/travel-diary/` in the browser tool and check:
   - The new trip's dot is on the map at the right place.
   - The trip shows on the timeline under the right year, with thumbnails loading (no broken images).
   - Clicking a thumbnail opens the lightbox with the full photo.
4. Take a screenshot and show it to the user. If the browser tool is not available, fall back to headless Chrome (no lightbox check):
   ```bash
   "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless --disable-gpu \
     --screenshot=/tmp/qa-photos.png --window-size=1440,2400 http://localhost:1313/travel-diary/
   ```
5. Anything wrong → fix → re-check. When clean, stop the server (`lsof -ti :1313 | xargs kill`).

## Phase 5 — Commit

1. Show `git diff data/photos.yaml` and explain it in a sentence ("one new trip, 8 photos, Kyoto, Japan, 2026").
2. Commit only that file:
   ```bash
   git add data/photos.yaml
   git commit -m "Add photos: <place> <year>"
   ```
3. Ask before pushing. Pushing triggers the GitHub Pages deploy and makes the trip public.

## Fixes later

- **Wrong place name or caption** → edit `data/photos.yaml`, preview, commit.
- **Redo a trip** (different picks, new edits) → rerun the script with the same year/place and `--replace`.
- **Remove a trip** → delete its entry from `data/photos.yaml` and commit. The files can stay in R2 (harmless, small), or delete each one:
  ```bash
  wrangler r2 object delete khayrul-photos/<path>/<file>.webp --remote
  wrangler r2 object delete khayrul-photos/<path>/<file>_t.webp --remote
  ```
  `<path>` and `<file>` come from the trip's YAML entry. Ask before deleting.

## Troubleshooting

- **Missing credentials** → `.env` is missing or a key is empty. Ask Khayrul to fill it in (Cloudflare dashboard → R2 → Manage API tokens). Check which keys are set without showing values: `grep -oE '^R2_[A-Z_]+=' .env`. To test the rest of the flow meanwhile, use `--no-upload`.
- **HEIC files** (iPhone) → supported, no need to convert.
- **Huge folder** → slow and over budget. Pick favorites into a `/tmp` folder (Phase 1).
- **Photos not showing** on the page → check `params.photosBaseURL` in `config.yml` is `https://img.khayrul.me/`, then open one object URL directly, e.g. `https://img.khayrul.me/<path>/<file>_t.webp`. If that fails, the upload did not happen (was `--no-upload` used?) or the path is wrong; rerun with `--replace`.

## Report

Finish with a short plain-English summary:

- Trip added: place, year, number of photos
- Where the map dot landed (from photo GPS or from `--lat/--lon`)
- The preview screenshot
- Commit made (or not), and whether it was pushed
- Anything to double-check (e.g. captions still empty, coordinates looked up by hand)
