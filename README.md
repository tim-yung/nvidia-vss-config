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

## Current tags

- `v3.3.0-alerts` — alerts profile against NVIDIA VSS tag `v3.3.0` (commit `44c5574c6`). Patch: `overlays/v3.3.0-alerts.patch`.
  - `media/pine-busy.mp4` — 180 seconds of 4th & Pine.
  - `media/mediamtx.yml` — MediaMTX config used with that clip.
  - `media/pine-box.jpg` — saved overlay frame.
  - MediaMTX **v1.11.3** is not in git (the executable is about 30 MB). Official Linux amd64 archive: <https://github.com/bluenviron/mediamtx/releases/download/v1.11.3/mediamtx_v1.11.3_linux_amd64.tar.gz>
