# Container check for the Governor 1.0 Beta (Build 2.3.271)

**Author-run, non-independent. Not yet run by anyone.** The author's build machine has no Docker, so this kit has been checked only statically (the Dockerfile's shape, `bash -n`, the
bundle hashes). Treat its first run as a test of the kit as well as of the Beta.

## Run it (Mac with Docker Desktop, or any Linux with Docker)

```
unzip PV-PP_Governor_Build_2.3.271_container_kit.zip && cd container_kit
bash run_270.sh
```

It builds two images (`--target beta`, `--target test`), starts one container with one **named volume**, runs eleven controls (C01 to C11) with `docker exec` as uid 10001, 10002
and root, and writes `out_270_<run id>/summary.txt`. Exit status 0 means every control passed. No bind mounts and no host paths are used. It needs network access to Docker Hub
and PyPI for the build. On an Apple-silicon Mac the image is aarch64 Linux, which nothing else in this build has run on: if a hash-pinned wheel is missing for aarch64, the build
fails at the pinned install, which is itself a finding.

## What it checks

C01 the pinned install and the wheel in a clean image. C02 the quickstart as written, as uid 10001. C03 to C06 TM-01 with a real second user: the stranger (uid 10002) cannot reach the
socket (layer 1), and with the directory and socket opened the Gate refuses it with the closed `UNAUTHENTICATED` reply (layer 2). C07 file modes (the two F-M28 exceptions only). C09 the
Gate stops. C10 enforcing mode is refused from the installed wheel and writes nothing. C11 the exported public tree's own tests pass, as root, so the uid-change controls run for real.
Build 2.3.271 note: marker M8 (the recovery scenario, `reobserve`) is not a control of this kit. It runs through the tester package's `launch/run_in_docker.sh`. C11 runs the tree's tests, which include the new re-observation controls (`test_reobs_271.py`).

## If a control fails

Send `out_270_<run id>/` (summary, run.log, build logs, container.log). Do not edit the kit to make it pass: `BUNDLE.sha256` is checked first and the run refuses a changed kit.
