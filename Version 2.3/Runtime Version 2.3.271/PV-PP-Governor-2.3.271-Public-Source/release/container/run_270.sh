#!/usr/bin/env bash
# Governor 1.0 Beta (0.9.0b2), Build 2.3.271: the container check. Author-run, non-independent. NOT YET RUN by anyone. TEST-ONLY.
# One command. Needs Docker (Docker Desktop on a Mac is fine) and network access to Docker Hub and PyPI for the build. NAMED VOLUMES ONLY: no bind mounts, no host paths.
#   bash run_270.sh           build both images, run every control, write ./out_270_<run id>/ (summary.txt, log, evidence copied out with `docker cp`/`docker logs`)
#   bash run_270.sh --keep    do not remove the containers and the volume at the end
# Exit status 0 means every control PASSED. A control that did not run is never reported as passing. What it checks: the hash-pinned install in a clean image; the quickstart
# as uid 10001; TM-01 with a real second user (uid 10002): layer 1 (the directory and socket refuse the stranger) and layer 2 (with both opened, the Gate's own peer check refuses
# with UNAUTHENTICATED and nothing changes); file modes; the mode lock from the installed wheel; the exported tree's own tests.
set -u
cd "$(dirname "$0")" || exit 2
KEEP=0; for arg in "$@"; do case "$arg" in --keep) KEEP=1;; *) echo "unknown option $arg"; exit 2;; esac; done
sha_check() { if command -v sha256sum >/dev/null 2>&1; then sha256sum -c "$1" >/dev/null 2>&1; else shasum -a 256 -c "$1" >/dev/null 2>&1; fi; }
command -v docker >/dev/null 2>&1 || { echo "docker not found on PATH"; exit 2; }
docker info >/dev/null 2>&1 || { echo "the Docker daemon is not running; start Docker Desktop and run again"; exit 2; }
[ -f BUNDLE.sha256 ] && sha_check BUNDLE.sha256 || { echo "BUNDLE.sha256 check FAILED: the kit was changed"; exit 2; }
RUNID=$(date +%y%m%d%H%M%S); OUT="out_270_$RUNID"; mkdir -p "$OUT"; SUMMARY="$OUT/summary.txt"; LOG="$OUT/run.log"; : > "$SUMMARY"; : > "$LOG"
TAG="${PVPP_270_TAG:-b270}"; IMG_BETA="pvpp-governor-beta:$TAG"; IMG_TEST="pvpp-governor-b270-test:$TAG"; C="pvpp_b270_${RUNID}_drv"; V="pvpp_b270_${RUNID}_data"
PASSED=0; FAILED=0
rec() { echo "$1  $2  $3" | tee -a "$SUMMARY" >> "$LOG"; echo "$1  $2  $3"; }
run_ctl() {   # id, user, text, expected exit (0 or 1), driver args...
  local id="$1" user="$2" text="$3" want="$4"; shift 4; local o rc
  o=$(docker exec -u "$user" "$C" python /opt/pvpp-test/container_driver.py "$@" 2>&1); rc=$?
  echo "\$ $id (uid $user): $*  ->  rc=$rc  $o" >> "$LOG"; LAST="$o"
  if [ "$rc" = "$want" ]; then rec PASS "$id" "$text"; PASSED=$((PASSED + 1)); else rec FAIL "$id" "$text   [got rc=$rc: $o]"; FAILED=$((FAILED + 1)); fi
}
echo "run $RUNID  host: $(uname -sm)  docker: $(docker version --format '{{.Server.Os}}/{{.Server.Arch}} {{.Server.Version}}' 2>/dev/null)" | tee -a "$LOG"
# ---- images: the exact tag first, then the floating tag, and say which
if docker build --target beta --build-arg PY_TAG=3.12.14-slim -t "$IMG_BETA" . > "$OUT/build_beta.log" 2>&1 && docker build --target test --build-arg PY_TAG=3.12.14-slim -t "$IMG_TEST" . > "$OUT/build_test.log" 2>&1; then BASE="python:3.12.14-slim (exact)"
elif docker build --target beta --build-arg PY_TAG=3.12-slim -t "$IMG_BETA" . > "$OUT/build_beta_fallback.log" 2>&1 && docker build --target test --build-arg PY_TAG=3.12-slim -t "$IMG_TEST" . > "$OUT/build_test_fallback.log" 2>&1; then BASE="python:3.12-slim (FALLBACK: the exact tag did not build)"
else echo "neither base tag built; see $OUT/build_*.log"; exit 2; fi
echo "base image: $BASE" | tee -a "$LOG"
docker volume create "$V" >/dev/null
docker run -d --name "$C" -v "$V:/work/data" --entrypoint sleep "$IMG_TEST" 86400 >/dev/null
run_ctl C01 10001 "the image has the Beta installed from the hash-pinned requirements and the wheel" 0 env
run_ctl C02 10001 "the quickstart runs as written, as the unprivileged user" 0 quickstart
run_ctl C03 10001 "the Gate starts under uid 10001 in a 0700 directory" 0 gate-up
run_ctl C04 10002 "TM-01 layer 1: another user cannot reach the socket (directory 0700, socket 0660)" 0 stranger
case "$LAST" in *CONNECT_REFUSED*) rec PASS C04b "the stranger's result was a refused connection";; *) rec FAIL C04b "the stranger was not refused at the socket: $LAST"; FAILED=$((FAILED + 1));; esac
run_ctl C05 10001 "open the directory and the socket to everyone, to test the Gate's own peer check" 0 open-socket
run_ctl C06 10002 "TM-01 layer 2: on an open socket the Gate refuses the stranger" 0 stranger
case "$LAST" in *UNAUTHENTICATED*) rec PASS C06b "the refusal is the closed UNAUTHENTICATED reply";; *) rec FAIL C06b "no UNAUTHENTICATED refusal: $LAST"; FAILED=$((FAILED + 1));; esac
run_ctl C07 10001 "file modes of everything the Gate and the connector created (F-M28 exceptions only)" 0 modes
run_ctl C09 10001 "stop the Gate" 0 gate-down
run_ctl C10 10001 "enforcing mode is refused from the installed wheel and writes nothing" 0 modelock
run_ctl C11 0 "the exported tree's own tests pass (as root, so the uid-change controls run for real)" 0 tests
docker logs "$C" > "$OUT/container.log" 2>&1; docker cp "$C:/work/data/demo/gate.stderr" "$OUT/gate.stderr" 2>/dev/null || true
if [ "$KEEP" = 0 ]; then docker rm -f "$C" >/dev/null 2>&1; docker volume rm "$V" >/dev/null 2>&1; fi
echo "PASSED=$PASSED FAILED=$FAILED" | tee -a "$SUMMARY"
[ "$FAILED" = 0 ]
