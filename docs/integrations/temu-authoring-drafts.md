# Stage TEMU authoring drafts (no intake)

- An approved employee can save/load only their own draft for the exact current, nonarchived JV KID and authoritative main source EAN. The server revalidates the employee and a separate internal inventory context every time. The snapshot contains no inventory quantity, allocated EAN, provider identity, or publication evidence.
- The draft accepts incomplete bounded form fields and HTTPS photo URLs, never local blob previews, raw credentials, an intake operation, or schema verification. A selected draft category is only an ID. Loading resets the verified schema and triggers normal fresh catalog checks; the existing pending-intake button retains every gate.
- The dedicated persistent SQLite file is **not** the immutable pending/record-only journal or JobStore. Revisions are append-only. Writes compare the expected revision inside `BEGIN IMMEDIATE`; concurrent saves cannot overwrite silently. A new actor, KID, or changed source EAN gets a separate draft. No delete route.
- Browser actions are explicit. Loading asks before replacing current fields; failed/conflicting saves or failed loads leave the current form intact. No localStorage, sessionStorage draft, automatic save or automatic clearing. Uploaded photo URLs are retained; local transient photos require upload before saving.
- The Stage-only route and UI mode are disabled unless `TEMUFLOW_AUTHORING_DRAFT_ENABLED=1` on both frontend and orchestrator, independent of intake/publishing flags; enable only after successful provisioning. Before enabling after separate approval, pre-provision the dedicated parent directory `/app/data/temuflow-authoring` owner = orchestrator runtime UID, mode 0700, no symlink, within the existing persistent orchestrator volume. Run the exact candidate image with that isolated mount and `APP_ENV=stage python -m src.sofort_orchestrator.infra.temuflow_authoring_store --provision` once. It exclusively creates `drafts.sqlite3` mode 0600, refuses existing files and never runs at API startup. Keep all revisions and protect the volume/backups as business data. No actual setup or Stage activation is included in this source change.
- Source-only checks: actual local SQLite concurrency/revision/actor-KID-source isolation and strict raw shape, no network for disabled/missing auth, frontend draft form/state projection and existing publication gates. Live Stage read/save verification requires separate owner approval; never submit to TEMUFLOW merely to test authoring.

Current open unsaved form is not recoverable by deploying this feature. Preserve entered values before refreshing the old page.

## Explicit Stage activation (operator runbook; separate approval required)

Two mandatory phases: first deploy this exact reviewed source via Stage CI while repository variable
`STAGE_TEMU_AUTHORING_DRAFT_ENABLED` is unset/0. Verify both unauthenticated routes
are 503, mode reports false, and services healthy. Do not deploy over an open unsaved
editor. No production configuration is added. The Stage workflow translates only the
literal variable value 1 into two exact Compose environment entries, overriding any
shared env-file value; all other inputs resolve to 0. No secret changes are involved.

After approval, use root on the verified Stage host with the existing deploy lock.
The procedure below is **not** a CI step. It requires the exact already-deployed commit
and image ID from the approved Stage release (replace both placeholders before executing).
The current orchestrator Dockerfile runs as UID/GID 0; unexpected runtime IDs, mounts,
paths, owner/mode, revision, lock contention, or preexisting directory stop the setup.
Do not retry by editing/chmodding an existing path or deleting anything. Provisioning
must take place while both runtime switches are off.

```bash
set -euo pipefail
[ "$(id -u)" = 0 ]
cd /opt/warehub/stage
lock=/opt/warehub/.stage-deploy.lock
[[ -f "$lock" && ! -L "$lock" ]]
[ "$(realpath "$(dirname "$lock")")" = /opt/warehub ]
exec 9<"$lock"
flock -xn 9
expected_sha=REPLACE_WITH_REVIEWED_STAGE_SHA
expected_image=REPLACE_WITH_REVIEWED_ORCHESTRATOR_IMAGE_ID
[[ "$expected_sha" =~ ^[a-f0-9]{40}$ && "$expected_image" =~ ^sha256:[a-f0-9]{64}$ ]]
grep -Fxq "SOURCE_COMMIT_SHA=$expected_sha" .deploy-state.env
o="$(docker ps --filter label=com.docker.compose.project=warehub-stage --filter label=com.docker.compose.service=orchestrator --format '{{.ID}}')"
f="$(docker ps --filter label=com.docker.compose.project=warehub-stage --filter label=com.docker.compose.service=frontend --format '{{.ID}}')"
[[ "$o" =~ ^[a-f0-9]{12}$ && "$f" =~ ^[a-f0-9]{12}$ ]]
[ "$(docker inspect --format '{{.Image}}' "$o")" = "$expected_image" ]
[ "$(docker exec "$o" id -u):$(docker exec "$o" id -g)" = 0:0 ]
docker exec "$o" python -B -c 'import os; assert os.getenv("APP_ENV") == "stage" and os.getenv("TEMUFLOW_AUTHORING_DRAFT_ENABLED") == "0"'
docker exec "$f" node -e 'if(process.env.APP_ENV!=="stage"||process.env.TEMUFLOW_AUTHORING_DRAFT_ENABLED!=="0")process.exit(1)'
volume=warehub-stage_stage_orchestrator_data
[ "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/app/data"}}{{.Type}}:{{.Name}}:{{.RW}}{{end}}{{end}}' "$o")" = "volume:$volume:true" ]
mountpoint="$(docker volume inspect --format '{{.Mountpoint}}' "$volume")"
[ "$(docker volume inspect --format '{{.Driver}}' "$volume")" = local ]
[ "$(docker volume inspect --format '{{index .Labels "com.docker.compose.project"}}' "$volume")" = warehub-stage ]
[ "$(docker volume inspect --format '{{index .Labels "com.docker.compose.volume"}}' "$volume")" = stage_orchestrator_data ]
[ "$mountpoint" = "/var/lib/docker/volumes/$volume/_data" ]
[ "$(realpath "$mountpoint")" = "$mountpoint" ]
[ "$(stat -c '%u:%g' "$mountpoint")" = 0:0 ]
dir="$mountpoint/temuflow-authoring"
# mkdir refuses every existing path; no install -d, chown or chmod on existing data.
umask 077
mkdir -m 0700 -- "$dir"
[ "$(stat -c '%u:%g:%a' "$dir")" = 0:0:700 ]
docker run --name "warehub-stage-authoring-provision-${expected_sha:0:12}" \
  --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --memory 128m --pids-limit 32 --user 0:0 --log-driver none \
  --mount "type=bind,src=$dir,dst=/app/data/temuflow-authoring" \
  -e APP_ENV=stage --entrypoint python "$expected_image" -B \
  -m src.sofort_orchestrator.infra.temuflow_authoring_store --provision
[ "$(stat -c '%u:%g:%a:%h' "$dir/drafts.sqlite3")" = 0:0:600:1 ]
docker exec "$o" python -B -m src.sofort_orchestrator.infra.temuflow_authoring_store --check
```

The one-shot container is retained (no removal), receives no env file, credentials,
network or app-data mount beyond the new directory. On any error stop and preserve
the new path for review. The check reads schema metadata only. Release the lock by
ending the shell. After separate approval, set only the Stage variable to 1 and run
the normal reviewed Stage workflow pinned to that same release. Its pre-promotion
check requires the existing store/schema; runtime checks require both environment
values, mode response, both unauthenticated 401 routes and private store metadata.
The checks do not read draft rows, create EANs, or invoke any provider. If any health
check fails, existing Stage rollback restores previous Compose and env; keep the
draft database and reset the Stage repository variable to 0 before any future deploy. To disable, change the Stage variable to 0 and deploy; never delete
the stored revisions. Authenticated save/load verification is a separate approved
business operation, not part of these deployment probes.
