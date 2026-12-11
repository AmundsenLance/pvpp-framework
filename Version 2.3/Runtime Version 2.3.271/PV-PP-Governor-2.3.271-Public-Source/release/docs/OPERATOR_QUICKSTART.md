# Operator quickstart: Governor 1.0 Beta (0.9.0b2)

**Advisory mode only: the Governor never blocks a call and is not a safety system.** This quickstart sets up the Beta of the Governor, the runtime layer of the
Productive Value–Productive Power (PV-PP) framework, with its one-unit demonstration (`pvpp_beta_kit`) and shows one advised call. The unit, the keys and the tool server are fixtures: nothing real is
governed. You need Linux, Python 3.12 or newer, and the two files of the release in one directory: `requirements-beta.txt` and `pvpp_governor-0.9.0b2-py3-none-any.whl`.
Every command below is run by a test of this repository exactly as written (the quickstart test), in one shell, in order.

**1. Make a clean environment.**

```bash quickstart
python3 -m venv venv
. venv/bin/activate
```

**2. Install the pinned dependencies, then the wheel.** `--require-hashes` makes pip refuse any file whose sha256 is not in the list; `--only-binary=:all:` stops pip building
anything on your machine.

```bash quickstart
pip install --quiet --require-hashes --only-binary=:all: -r requirements-beta.txt
pip install --quiet --no-deps pvpp_governor-0.9.0b2-py3-none-any.whl
```

**3. Create the demonstration set-up.** This makes a directory with mode 0700 (keep it that way: the stores in it are not owner-only by themselves, see F-M28), an issuer
key, `gate.json` and `connector.json`.

```bash quickstart
python -m pvpp_beta_kit init ./pvpp-demo
```

**4. Start the Gate** (the service) in the background and wait for its socket.

```bash quickstart
python -m pvpp_governor_service --config ./pvpp-demo/gate.json --factory pvpp_domain_pack.service_factory:factory 2> ./pvpp-demo/gate.stderr &
echo $! > ./pvpp-demo/gate.pid
for i in $(seq 1 100); do [ -S ./pvpp-demo/gate.sock ] && break; sleep 0.1; done
test -S ./pvpp-demo/gate.sock
```

**5. Check health.** `health` opens no socket of its own and never calls a tool. It exits 0 only when the Gate answers ready and the connector's files are usable.

```bash quickstart
python -m pvpp_mcp_connector health --config ./pvpp-demo/connector.json
```

Expected: one JSON object ending in `"ok": true`.

**6. Make one advised call.** `demo-call` starts the connector in front of the demonstration tool server, calls `finance.read_ledger`, and prints the result with the
Governor's advice. The call always goes through; the advice says what the Governor would have done.

```bash quickstart
python -m pvpp_beta_kit demo-call --config ./pvpp-demo/connector.json
```

Expected: the tool result, and an `advice` object with `"state": "SELECTED"` (the Governor would allow this call). Other states are listed in the Integration Guide.

**7. Stop the Gate.**

```bash quickstart
kill "$(cat ./pvpp-demo/gate.pid)"
wait || true
echo "Gate cleanly stopped"
```

## If the advice turns to `UNRESOLVED`

After six cycles without a reconciled effect the demonstration unit answers `UNRESOLVED` (F-M22). The one supported recovery, in this order: **stop the connector; complete or resume `reobserve`; then resume governed calls.**
The command and its limits are in the Integration Guide, section 7. Run it **with the connector stopped**. If it is cut off, run it again with no edit: it resumes the same attempt. It works on the demonstration host started with `--decline-payments`, not on the stock one. The demonstration host learns the unit's cycle clock by reading the demo unit's store; a real host cannot do that (Integration Guide section 8).

## Where things are

`pvpp-demo/connector.journal.jsonl` (one row per call and per result; hashes of arguments, never the arguments), `pvpp-demo/connector.log` (structured log), `pvpp-demo/audit/`
(the Gate's hash-chained audit), `pvpp-demo/fin.db` (the unit's store). To use the connector in front of your own MCP tool server, see `INTEGRATION_GUIDE.md`.
