#!/usr/bin/env python3
r"""Materialize the visual inputs referenced by the release annotations,
from officially downloaded upstream data.

This repository ships no media. Download the upstream datasets yourself (see
README.md), then point this script at them:

  python data/prepare_frames.py \
      --egoper-root    /path/to/EgoPER       \  # dir containing {Task}/{task}_videos.zip
      --egoprocel-root /path/to/Egoprocel    \  # dir containing EPIC-Tents/ and pc_assembly/ videos
      --gtea-zip       /path/to/gtea_png.zip

Any subset of the three sources may be given; only records of provided sources
are materialized. Default output layout (override with --output):

  data/images/{source_dataset}/{source_video_id}/{source_frame_id}

Extraction recipe (from resources/video_manifest.csv):
  - egoper / egoprocel videos:  ffmpeg -vf fps=10 -start_number 0 %06d.png
    (10 fps resampled, 6-digit 0-indexed names; note that EgoPER's own
    preprocessing scripts omit -start_number and would be off by one)
  - gtea: frames are copied unmodified from the official gtea_png.zip
    (native 15 fps PNGs, 10-digit 1-indexed names); no re-extraction.

"""

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))  # the dataset/ directory


def load_manifest():
    path = os.path.join(BASE, "resources", "video_manifest.csv")
    with open(path, newline="", encoding="utf-8") as f:
        return {(r["source_dataset"], r["source_video_id"]): r for r in csv.DictReader(f)}


def load_needed_frames():
    needed = defaultdict(set)  # (source_dataset, video_id) -> {frame_id}
    for split in ("train", "test"):
        with open(os.path.join(BASE, f"curated_dataset_{split}.json"), encoding="utf-8") as f:
            for rec in json.load(f).values():
                needed[(rec["source_dataset"], rec["source_video_id"])].add(rec["source_frame_id"])
    return needed


def safe_extract_member(zf, member, dest_path):
    """Extract one zip member to an exact path, refusing traversal."""
    if os.path.isabs(member) or ".." in member.split("/"):
        raise ValueError(f"unsafe zip member path: {member!r}")
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    with zf.open(member) as src, open(dest_path + ".part", "wb") as dst:
        shutil.copyfileobj(src, dst)
    os.replace(dest_path + ".part", dest_path)


def extract_video_frames(video_path, frames, out_dir, keep_all):
    """Run the canonical ffmpeg recipe and keep the requested frames."""
    max_needed = max(int(f.split(".")[0]) for f in frames)
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(out_dir)) as tmp:
        subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", video_path,
             "-vf", "fps=10", "-start_number", "0",
             "-frames:v", str(max_needed + 1),
             os.path.join(tmp, "%06d.png")],
            check=True,
        )
        produced = sorted(os.listdir(tmp))
        wanted = produced if keep_all else sorted(frames)
        missing = sorted(set(wanted) - set(produced))
        for name in wanted:
            if name in produced:
                os.replace(os.path.join(tmp, name), os.path.join(out_dir, name))
    return missing


def resolve_video_file(row, args, cache_dir):
    """Locate (and if necessary unzip) the upstream video for a manifest row."""
    src = row["source_dataset"]
    if src == "egoper":
        archive = os.path.join(args.egoper_root, row["upstream_archive"])
        if os.path.isfile(archive):
            cache = os.path.join(cache_dir, row["archive_member"])
            if not os.path.exists(cache):
                with zipfile.ZipFile(archive) as zf:
                    safe_extract_member(zf, row["archive_member"], cache)
            return cache
        # Also accept an already-extracted layout: {Task}/trim_videos/{id}.mp4
        loose = os.path.join(args.egoper_root, os.path.dirname(row["upstream_archive"]), row["archive_member"])
        if os.path.isfile(loose):
            return loose
        raise FileNotFoundError(f"{archive} (or extracted {loose})")
    subdir = "EPIC-Tents" if row["source_subset"] == "epic_tents" else "pc_assembly"
    for root in (os.path.join(args.egoprocel_root, subdir), args.egoprocel_root):
        candidate = os.path.join(root, row["archive_member"])
        if os.path.isfile(candidate):
            return candidate
    raise FileNotFoundError(os.path.join(args.egoprocel_root, subdir, row["archive_member"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--egoper-root")
    ap.add_argument("--egoprocel-root")
    gtea = ap.add_mutually_exclusive_group()
    gtea.add_argument("--gtea-zip")
    gtea.add_argument("--gtea-png-root", help="alternative to --gtea-zip: extracted png/ directory")
    ap.add_argument("--output", default=os.path.join(BASE, "images"))
    ap.add_argument("--keep-all", action="store_true",
                    help="keep every extracted frame up to the largest referenced index, "
                         "not only the referenced ones (video sources only)")
    ap.add_argument("--only-video", action="append", default=[],
                    help="limit to given source_video_id(s); may repeat")
    args = ap.parse_args()

    if not (args.egoper_root or args.egoprocel_root or args.gtea_zip or args.gtea_png_root):
        ap.error("no upstream location given — pass at least one of "
                 "--egoper-root / --egoprocel-root / --gtea-zip / --gtea-png-root")
    if shutil.which("ffmpeg") is None and (args.egoper_root or args.egoprocel_root):
        ap.error("ffmpeg not found on PATH (required for egoper/egoprocel extraction)")

    manifest = load_manifest()
    needed = load_needed_frames()
    known_videos = {vid for _, vid in needed}
    unknown = [v for v in args.only_video if v not in known_videos]
    if unknown:
        ap.error(f"--only-video value(s) not in the dataset: {unknown}")
    unmapped = sorted(set(needed) - set(manifest))
    if unmapped:
        ap.error(f"data/resources/video_manifest.csv is missing rows for {unmapped} — "
                 "the repository checkout is inconsistent")

    failures = []
    materialized = set()
    done = skipped = already = 0
    cache_dir = tempfile.mkdtemp(prefix="pro2assist_upstream_")
    try:
        for (src, vid), frames in sorted(needed.items()):
            if args.only_video and vid not in args.only_video:
                continue
            row = manifest[(src, vid)]
            out_dir = os.path.join(args.output, src, vid)
            if all(os.path.exists(os.path.join(out_dir, f)) for f in frames):
                already += 1
                materialized.add((src, vid))
                continue

            try:
                if src == "gtea":
                    if not (args.gtea_zip or args.gtea_png_root):
                        skipped += 1
                        continue
                    if args.gtea_zip:
                        with zipfile.ZipFile(args.gtea_zip) as zf:
                            for frame in sorted(frames):
                                safe_extract_member(zf, f"png/{vid}/{frame}", os.path.join(out_dir, frame))
                    else:
                        os.makedirs(out_dir, exist_ok=True)
                        for frame in sorted(frames):
                            shutil.copy2(os.path.join(args.gtea_png_root, vid, frame),
                                         os.path.join(out_dir, frame))
                    print(f"gtea/{vid}: {len(frames)} frames copied")
                else:
                    if (src == "egoper" and not args.egoper_root) or \
                       (src == "egoprocel" and not args.egoprocel_root):
                        skipped += 1
                        continue
                    video = resolve_video_file(row, args, cache_dir)
                    print(f"{src}/{vid}: extracting from {os.path.basename(video)} …", flush=True)
                    missing = extract_video_frames(video, frames, out_dir, args.keep_all)
                    if missing:
                        failures.append(f"{src}/{vid}: ffmpeg produced no {missing}")
                        continue
            except (FileNotFoundError, KeyError, zipfile.BadZipFile,
                    subprocess.CalledProcessError, ValueError) as exc:
                failures.append(f"{src}/{vid}: {exc}")
                continue
            done += 1
            materialized.add((src, vid))
    finally:
        shutil.rmtree(cache_dir, ignore_errors=True)

    print(f"\nvideos processed: {done}, already present: {already}, "
          f"skipped (no upstream root given): {skipped}")
    for msg in failures:
        print(f"FAIL: {msg}")
    if failures:
        return 1
    if not materialized:
        print("FAIL: nothing was materialized — check the provided upstream locations")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
