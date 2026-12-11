# data/photos.yaml entry shape

The script appends one entry per trip. Edit by hand only `place` and `caption`
(and `date` if wrong). Leave `slug`, `path`, `file`, `w`, `h` alone; they must
match the files in R2.

```yaml
- year: {{YYYY}}
  place: "{{PLACE, e.g. Kyoto, Japan}}"
  slug: {{SET_BY_SCRIPT}}
  path: {{SET_BY_SCRIPT}}          # R2 folder; files are <path>/<file>.webp and <path>/<file>_t.webp
  date: {{YYYY-MM}}
  lat: {{AVERAGE_PHOTO_GPS_OR_--lat}}
  lon: {{AVERAGE_PHOTO_GPS_OR_--lon}}
  photos:
    - file: {{SET_BY_SCRIPT}}
      w: {{WIDTH_PX}}
      h: {{HEIGHT_PX}}
      caption: "{{OPTIONAL_SHORT_CAPTION}}"
```

Conventions:

- `place`: same spelling for repeat visits, so the map groups them into one dot.
- `caption`: short, plain, one line. Empty is fine.
- Removing a trip = deleting its whole `- year:` block.
