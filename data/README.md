# Curated Dataset

1,089 frame-level annotations for proactive assistance during procedural activities, indexed against three existing public research datasets: **EgoPER**, **EgoProceL**, and **GTEA Gaze+**.

Download the upstream datasets under their own terms, then use the provided script to extract frames.


## Layout

```text
data/
  curated_dataset.json, curated_dataset_train.json, curated_dataset_test.json
  prepare_frames.py  official downloads → referenced frames
  resources/
    video_manifest.csv           31 upstream videos: archive, member, fps, recipe
  images/            created by prepare_frames.py
```


## Getting the visual inputs

### 1. Download the upstream data (under their own terms)

| Source | What you need | Where |
|---|---|---|
| EgoPER | per-task `{coffee,oatmeal,pinwheels,quesadilla,tea}_videos.zip` | [EgoPER Official](https://github.com/robert80203/EgoPER_official) |
| EgoProceL (EPIC-Tent + PC assembly) | `01/02/07.tent.*.gopro.MP4` and `Head_{5,7,9}-*.mp4` | [EgoProceL Dataset](https://sid2697.github.io/egoprocel/#download) |
| GTEA Gaze+ | `gtea_png.zip` (official pre-extracted frames) | [GTEA Gaze+ website](https://ai.stanford.edu/~alireza/GTEA_Gaze_Website/) |

`resources/video_manifest.csv` lists, for each of the 31 referenced videos: the exact archive name, member path, native fps, and the extraction recipe.

### 2. Extract the referenced frames

```bash
python data/prepare_frames.py \
    --egoper-root    /path/to/EgoPER \
    --egoprocel-root /path/to/Egoprocel \
    --gtea-zip       /path/to/gtea_png.zip
```

Frames land in `data/images/{source_dataset}/{source_video_id}/{source_frame_id}`.

The recipe (also recorded per-video in the manifest): EgoPER and EgoProceL frames are extracted with `ffmpeg -vf fps=10 -start_number 0 %06d.png`; GTEA frames are copied unmodified from the official PNG archive.

### Requirements

Python ≥ 3.9 and `ffmpeg` on PATH (only for EgoPER/EgoProceL).
