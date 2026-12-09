# NVIDIA VSS overlays

This repository stores overlays for NVIDIA VSS. It is not a fork of VSS.

Each git tag names one VSS version and one profile, for example `v3.3.0-alerts`. A tag points at a commit that contains `overlays/<tag>.patch` (the patch committed on that tag).

API keys are never stored here. Set them at launch from a private env file.

## Resume from a tag

1. Clone VSS and `git checkout` the matching VSS tag.
2. Clone this repo and `git checkout` the overlay tag.
3. Apply that tag's patch onto the VSS tree:

```bash
git -C <vss-repo> apply <this-repo>/overlays/<overlay-tag>.patch
```

The VSS tag is the version named by the overlay tag. For `v3.3.0-alerts`, check out VSS tag `v3.3.0`, then apply `overlays/v3.3.0-alerts.patch`.

Keys are never in this repo. Set them at launch from a private env file. Docker images are not stored here; pull them fresh at launch.

## Add a new tag

Branch or commit from the previous overlay. Put the new patch at `overlays/<new-tag>.patch`. Commit, then:

```bash
git tag <new-tag>
git push origin <new-tag>
```

Do not rewrite old tags.

## Update an existing line of work

Make a new commit on that line. Add a new tag when the commit is a new checkpoint. Do not force-push tags.

## Never commit

- API keys
- `generated.env`
- Cloud hostnames that belong to one running box
- Docker image archives
- The scratch-disk path

A launch file copied off a running box (`generated.env`, `overrides.env`, or a private env file) stays out of git. An overlay patch may edit the VSS profile template named `overrides.env`. That hunk must not contain a key or a hostname for one box.

## Come back after a reboot

Docker has to be enabled, and the containers have to already exist with a restart policy. The overlay sets Kafka to `unless-stopped`. The other running services already restart with Docker.

The host units in `boot/` start the Pine file, attach it, and serve the scene control:

```bash
sudo boot/install.sh
```

That copies `media/pine-busy.mp4` to `/home/ubuntu/pine-busy.mp4` when it is missing, installs `pine-busy-loop.service`, `pine-busy-attach.service`, and `scene-control.service`, and enables them. On the next boot the loop publishes `/home/ubuntu/uc2/current.mp4` to `rtsp://127.0.0.1:8554/pine-busy`. A scene change is `scene-control.service` on `0.0.0.0:8092`. It retargets `current.mp4` for the next segment and does not restart ffmpeg. `SCENE_CONTROL_TOKEN` is read from `/etc/scene-control.env`, which is not committed. The attach script still runs once at boot: it waits for VIOS, restarts `vss-vios-sensor` if `pine-busy` is still offline, and keeps a single DeepStream source named `pine-busy`.

MediaMTX itself is the container `pine-mediamtx` on the `vss` network, with `--restart unless-stopped`, publishing port 8554 and using `media/mediamtx.yml`. Create that container once. Docker brings it back on later boots.

The sensor source stored in VIOS has to be `rtsp://pine-mediamtx:8554/pine-busy`. A container IP changes after a stop.

## Current tags

- `v3.3.0-alerts` — 20 Nov 2026 checkpoint. Alerts profile against NVIDIA VSS tag `v3.3.0` (commit `44c5574c6`). Patch: `overlays/v3.3.0-alerts.patch`. Person count is 3. Zone and proximity incidents are not turned off in this patch.
- `v3.3.0-alerts-uc2-cone` — Queen Elizabeth Way camera, same VSS tag. Patch: `overlays/v3.3.0-alerts-uc2-cone.patch`.
  - `MODEL_NAME_2D` is `RTDETR`. The cone file is `models/rtdetr-its/traffic_cone.onnx`, input batch 10, and the matching checkpoint is `models/rtdetr-its/rtdetr_cone.pt`. The patch sets `NUM_SENSORS=10`. Copy the ONNX to `data-dir/models/rtdetr-its/traffic_cone.onnx` before the perception container starts. The label file is `background` then `traffic_cone`. `num-detected-classes` is 2 and `network-mode` is 0. The behavior class is `traffic_cone`.
  - The sensor id is `qew-garden-city-skyway`. The MediaMTX path stays `pine-busy`.
  - The three clips are selected by `boot/scene-control.py` on port 8092. A scene change does not restart ffmpeg.
- `v3.3.0-alerts-20261201` — previous checkpoint, same VSS tag. Patch: `overlays/v3.3.0-alerts-20261201.patch`.
  - Person count fires when 7 or more people are visible, which is more than 6, for 2 seconds. The comparison is `count >= threshold`. The verifier asks whether more than six boxed people are visible.
  - Restricted-area, confined-area, and proximity incidents are off.
  - `VLM_NAME` in `overrides.env` is `google/gemini-3.1-flash-lite`. `LLM_NAME` stays `google/gemini-3.8-flash`, because the report path uses tool calling. `google/gemini-2.5-flash` is no longer on OpenRouter.
  - Kafka restarts with Docker.
  - `boot/` brings the file and the DeepStream source back after a reboot.
- `media/pine-busy.mp4` — 180 seconds of 4th & Pine.
- `media/mediamtx.yml` — MediaMTX config used with that clip.
- `media/pine-box.jpg` — saved overlay frame.
- MediaMTX **v1.11.3** is not in git (the executable is about 30 MB). Official Linux amd64 archive: <https://github.com/bluenviron/mediamtx/releases/download/v1.11.3/mediamtx_v1.11.3_linux_amd64.tar.gz>

Apply `v3.3.0-alerts-uc2-cone` for the Queen Elizabeth Way camera. `v3.3.0-alerts-20261201` stays the person-count checkpoint, and `v3.3.0-alerts` stays the November checkpoint. A launch that already has `generated.env` must set `VLM_NAME`, `LLM_NAME`, and `RTVI_VLM_API_KEY` in that file. The key is not in this repo. Copy `models/rtdetr-its/traffic_cone.onnx` into the data directory before starting perception. Delete any engine already built from the previous ONNX, or nvinfer loads the old one.
