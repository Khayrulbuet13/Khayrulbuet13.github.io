# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "pillow",
#     "pillow-heif",
#     "pyyaml",
#     "boto3",
#     "truststore",
# ]
# ///
"""Turn a folder of travel photos into web copies, upload them to R2, and add the trip to data/photos.yaml.

Usage:
    uv run scripts/add_photos.py <folder> --year 2026 --place "Yosemite, CA"
"""

from __future__ import annotations

import argparse
import io
import math
import os
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml
from PIL import Image, ImageCms, ImageOps
from pillow_heif import register_heif_opener

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DATA = REPO / "data" / "photos.yaml"
OUT_DIR = REPO / ".scratch" / "photos-out"

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".tif", ".tiff", ".webp"}
WEB_SIZE, WEB_QUALITY = 2048, 82
THUMB_SIZE, THUMB_QUALITY = 600, 75
ENV_KEYS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")

GPS_IFD, EXIF_IFD = 0x8825, 0x8769
TAG_DATETIME_ORIGINAL, TAG_DATETIME = 36867, 306

register_heif_opener()
# These are your own photos; big sensors trip Pillow's decompression-bomb guard.
Image.MAX_IMAGE_PIXELS = None


@dataclass
class Photo:
    file: str
    w: int
    h: int
    web: bytes
    thumb: bytes
    taken: datetime | None
    gps: tuple[float, float] | None


class QuotedStr(str):
    pass


yaml.SafeDumper.add_representer(
    QuotedStr, lambda d, v: d.represent_scalar("tag:yaml.org,2002:str", v, style='"')
)


def fail(msg: str) -> None:
    sys.exit(f"error: {msg}")


def display(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO))
    except ValueError:
        return str(path)


def human(n: int) -> str:
    for unit in ("B", "KB", "MB"):
        if n < 1000:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    return f"{n:.1f} GB"


def slugify(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")


def unique(name: str, taken: set[str]) -> str:
    candidate, n = name, 2
    while candidate in taken:
        candidate, n = f"{name}-{n}", n + 1
    taken.add(candidate)
    return candidate


# ---------- metadata ----------

def dms_to_decimal(dms, ref: str) -> float:
    deg, minutes, seconds = (float(x) for x in dms)
    value = deg + minutes / 60 + seconds / 3600
    return -value if ref.upper() in ("S", "W") else value


def read_gps(exif: Image.Exif) -> tuple[float, float] | None:
    gps = exif.get_ifd(GPS_IFD)
    try:
        lat = dms_to_decimal(gps[2], gps[1])
        lon = dms_to_decimal(gps[4], gps[3])
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    # Phones write 0,0 or 0/0 rationals (NaN) when they have no fix.
    if not (math.isfinite(lat) and math.isfinite(lon)) or (lat == 0 and lon == 0):
        return None
    return lat, lon


def read_taken(exif: Image.Exif) -> datetime | None:
    raw = exif.get_ifd(EXIF_IFD).get(TAG_DATETIME_ORIGINAL) or exif.get(TAG_DATETIME)
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw).strip("\x00 ")[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


# ---------- image processing ----------

def to_rgb(im: Image.Image) -> tuple[Image.Image, bytes | None]:
    icc = im.info.get("icc_profile")
    if im.mode == "CMYK" and icc:
        # A CMYK profile is wrong for RGB output, so convert colors properly to sRGB.
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
            return ImageCms.profileToProfile(im, src, srgb, outputMode="RGB"), srgb.tobytes()
        except (ImageCms.PyCMSError, OSError):
            return im.convert("RGB"), None
    return im.convert("RGB"), icc


def clean_copy(im: Image.Image) -> Image.Image:
    """Rebuild from raw pixels so no EXIF/XMP/GPS can ride along in im.info."""
    return Image.frombytes("RGB", im.size, im.tobytes())


def resized(im: Image.Image, size: int) -> Image.Image:
    out = clean_copy(im)
    out.thumbnail((size, size), Image.Resampling.LANCZOS)
    return out


def encode_webp(im: Image.Image, quality: int, icc: bytes | None) -> bytes:
    buf = io.BytesIO()
    extra = {"icc_profile": icc} if icc else {}
    im.save(buf, format="WEBP", quality=quality, method=6, **extra)
    return buf.getvalue()


def process(path: Path, stem: str) -> Photo:
    with Image.open(path) as im:
        exif = im.getexif()
        gps, taken = read_gps(exif), read_taken(exif)
        rgb, icc = to_rgb(ImageOps.exif_transpose(im))
    web = resized(rgb, WEB_SIZE)
    thumb = resized(web, THUMB_SIZE)
    return Photo(
        file=stem,
        w=web.width,
        h=web.height,
        web=encode_webp(web, WEB_QUALITY, icc),
        thumb=encode_webp(thumb, THUMB_QUALITY, icc),
        taken=taken,
        gps=gps,
    )


def find_images(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS)


def process_all(paths: list[Path]) -> list[Photo]:
    taken_stems: set[str] = set()
    photos = []
    for i, path in enumerate(paths, 1):
        stem = unique(slugify(path.stem) or "photo", taken_stems)
        print(f"[{i}/{len(paths)}] {path.name}")
        photos.append(process(path, stem))
    photos.sort(key=lambda p: (p.taken is None, p.taken or datetime.min, p.file))
    return photos


# ---------- data file ----------

def load_data(path: Path) -> dict:
    if not path.exists():
        return {"trips": []}
    data = yaml.safe_load(path.read_text()) or {}
    data["trips"] = data.get("trips") or []
    return data


def save_data(path: Path, data: dict) -> None:
    for trip in data["trips"]:
        trip["place"] = QuotedStr(trip["place"])
        trip["date"] = QuotedStr(trip["date"])
        for photo in trip.get("photos") or []:
            photo["caption"] = QuotedStr(photo.get("caption") or "")
    data["trips"].sort(key=lambda t: str(t["date"]), reverse=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))


def pick_path(trips: list[dict], prefix: str, year: int, place: str, date: str, replace: bool) -> tuple[str, str, int | None]:
    """Return (slug, path, index of trip to replace)."""
    base = slugify(place) or "trip"
    by_path = {t.get("path"): i for i, t in enumerate(trips)}
    n = 1
    while True:
        slug = base if n == 1 else f"{base}-{n}"
        path = f"{prefix}{year}/{slug}"
        idx = by_path.get(path)
        if idx is None:
            if replace:
                fail(f"--replace given but no trip at '{prefix}{year}/{base}' in {date} to replace")
            return slug, path, None
        # Same place in another month is a second visit; same month is a rerun.
        if trips[idx].get("place") == place and str(trips[idx].get("date")) == date:
            if not replace:
                fail(f"trip '{path}' already exists. Pass --replace to overwrite it.")
            return slug, path, idx
        n += 1


def trip_date(arg: str | None, photos: list[Photo], year: int) -> str:
    if arg:
        return arg
    # Camera clocks can be wrong; only trust capture times that agree with --year.
    times = [p.taken for p in photos if p.taken and p.taken.year == year]
    return min(times).strftime("%Y-%m") if times else str(year)


def trip_location(lat: float | None, lon: float | None, photos: list[Photo]) -> tuple[float, float]:
    if lat is not None:
        return lat, lon
    points = [p.gps for p in photos if p.gps]
    if not points:
        fail("no photo has GPS data. Pass --lat and --lon for this trip.")
    return (
        round(sum(p[0] for p in points) / len(points), 5),
        round(sum(p[1] for p in points) / len(points), 5),
    )


# ---------- upload ----------

def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def r2_client():
    import truststore

    # Networks that inspect HTTPS use a root cert that only the OS trust store knows.
    # Must run before boto3 is imported, or SSLContext recurses.
    truststore.inject_into_ssl()
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
    )


def outputs(photo: Photo) -> list[tuple[str, bytes]]:
    return [(f"{photo.file}.webp", photo.web), (f"{photo.file}_t.webp", photo.thumb)]


def upload(photos: list[Photo], path: str) -> None:
    client, bucket = r2_client(), os.environ["R2_BUCKET"]
    for photo in photos:
        for name, body in outputs(photo):
            client.put_object(
                Bucket=bucket,
                Key=f"{path}/{name}",
                Body=body,
                ContentType="image/webp",
                CacheControl="public, max-age=31536000, immutable",
            )
    print(f"uploaded {len(photos) * 2} objects to bucket '{bucket}'")


def write_local(photos: list[Photo], path: str) -> Path:
    out = OUT_DIR / path
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for photo in photos:
        for name, body in outputs(photo):
            (out / name).write_bytes(body)
    return out


# ---------- main ----------

def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Add a trip of photos to the website.")
    ap.add_argument("folder", type=Path, help="folder with the original photos")
    ap.add_argument("--year", type=int, required=True, help="year of the trip, e.g. 2026")
    ap.add_argument("--place", required=True, help='place name shown on the page, e.g. "Yosemite, CA"')
    ap.add_argument("--date", help="YYYY-MM (default: month of the earliest photo)")
    ap.add_argument("--lat", type=float, help="map pin latitude (default: average of photo GPS)")
    ap.add_argument("--lon", type=float, help="map pin longitude (default: average of photo GPS)")
    ap.add_argument("--no-upload", action="store_true", help=f"save files to {OUT_DIR.relative_to(REPO)}/ instead of R2")
    ap.add_argument("--replace", action="store_true", help="overwrite a trip that already exists at the same path")
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA, help="YAML data file (default: data/photos.yaml)")
    ap.add_argument("--key-prefix", default="", help="prefix for object keys, e.g. test/")
    args = ap.parse_args()

    if (args.lat is None) != (args.lon is None):
        ap.error("pass both --lat and --lon, or neither")
    if args.date and not re.fullmatch(r"\d{4}(-\d{2})?", args.date):
        ap.error("--date must look like YYYY-MM")
    if args.date and not args.date.startswith(str(args.year)):
        ap.error("--date must be in the same year as --year")
    args.key_prefix = args.key_prefix.strip("/") + "/" if args.key_prefix.strip("/") else ""
    return args


def main() -> None:
    args = parse_args()

    if not args.no_upload:
        load_env(REPO / ".env")
        missing = [k for k in ENV_KEYS if not os.environ.get(k)]
        if missing:
            fail(f"missing R2 settings: {', '.join(missing)}. Add them to .env or use --no-upload.")

    if not args.folder.is_dir():
        fail(f"not a folder: {args.folder}")
    images = find_images(args.folder)
    if not images:
        fail(f"no photos found in {args.folder} (looked for {', '.join(sorted(IMAGE_EXTS))})")

    data = load_data(args.data)
    photos = process_all(images)
    date = trip_date(args.date, photos, args.year)
    slug, path, replace_idx = pick_path(data["trips"], args.key_prefix, args.year, args.place, date, args.replace)
    lat, lon = trip_location(args.lat, args.lon, photos)

    if args.no_upload:
        print(f"wrote files to {display(write_local(photos, path))}")
    else:
        upload(photos, path)

    trip = {
        "year": args.year,
        "place": args.place,
        "slug": slug,
        "path": path,
        "date": date,
        "lat": lat,
        "lon": lon,
        "photos": [{"file": p.file, "w": p.w, "h": p.h, "caption": ""} for p in photos],
    }
    if replace_idx is None:
        data["trips"].append(trip)
    else:
        data["trips"][replace_idx] = trip
    save_data(args.data, data)

    web_bytes = sum(len(p.web) for p in photos)
    thumb_bytes = sum(len(p.thumb) for p in photos)
    print(
        f"\ntrip:   {path} ({trip['date']})\n"
        f"photos: {len(photos)}\n"
        f"pin:    {lat}, {lon}\n"
        f"size:   {human(web_bytes)} web copies + {human(thumb_bytes)} thumbs\n"
        f"next:   commit {display(args.data)} and push"
    )


if __name__ == "__main__":
    main()
