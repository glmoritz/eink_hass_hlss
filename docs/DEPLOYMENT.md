# Deployment

Same model as eink_lichess_hlss: build on `pfsensehost` from a git checkout under
`/mnt/nvmepool/docker`, run with `deploy/compose.yml`.

## Current deployment (2026-12-06)

- Host checkout: `/mnt/nvmepool/docker/eink/hass_hlss` (next to `eink/llss` and `eink/hlss`),
  copied with rsync from the workstation until the repo has a remote
- Container `eink-hlss-hass`, port 8000, API base `/api`, health `/health`, `/preview.png`
- Network: external `internal_containers`, fixed IP `172.30.0.58`
- Config: `deploy/.env` (git-ignored): `HLSS_SHARED_KEY` (same as LLSS), `HA_TOKEN`,
  `LLSS_BASE_URL=http://eink-llss.tutu.lan`
- Home Assistant: `http://homeassistant.tutu.lan:8123` (172.30.0.22, same network)
- State: named volume `hlss-hass-data` at `/data` (`instances.json`); no database
- LLSS: HLSS type `homeassistant`, base_url `http://172.30.0.58:8000/api` (no DNS name yet;
  once `eink-hlss-hass.tutu.lan` exists, PATCH `/api/admin/hlss-types/homeassistant`),
  instance `inst_36d5cbf87aa2` "Casa - Luzes", assigned to device `dev_7380c1e5ca58` (the real
  screen, hw 9c139eb13dd8) as its active instance, next to the chess instance `inst_5ec17a8d48fb`

## Why LLSS_BASE_URL

LLSS builds the callback URLs it sends to `/instances/init` from the URL its admin API was
called on (`LLSS_BASE_URL` is not set in LLSS), so they can be `http://localhost:80/...`.
With `LLSS_BASE_URL` set, this service ignores the callback host and posts to
`$LLSS_BASE_URL/api/instances/<id>/frames`, like the chess HLSS does.

## Build and (re)deploy

Compose v5 on the host always builds through bake, which refuses `network: host` without an
entitlement flag. Build with plain `docker build` and let compose only run the container:

```bash
# from the workstation
rsync -a --exclude .venv --exclude out --exclude __pycache__ --exclude .pytest_cache \
      --exclude .ruff_cache ./ pfsense:/mnt/nvmepool/docker/eink/hass_hlss/
ssh pfsense
cd /mnt/nvmepool/docker/eink/hass_hlss
docker build --network host -f deploy/Dockerfile -t eink-hlss-hass:latest .
docker compose -f deploy/compose.yml up -d --no-build
docker logs --tail 20 eink-hlss-hass
```

Once the repo has a remote, replace the rsync with `git pull --ff-only` in the host checkout.

## One-time setup (done)

1. **HA token**: long-lived token in `HA_TOKEN`. A rejected token is retried only every
   5 minutes, so HA's ip_ban can't lock the host out.
2. **`deploy/.env`** from `.env.example`.
3. **LLSS**: register the type and create an instance (the admin API has no auth; the instance
   create calls our `/api/instances/init`, which pushes the first frame):

```bash
docker exec eink-llss python3 - <<'PY'
import json, urllib.request as u
def post(p, body):
    r = u.Request("http://localhost:80/api" + p, json.dumps(body).encode(),
                  {"Content-Type": "application/json"}, method="POST")
    return json.loads(u.urlopen(r).read())
post("/admin/hlss-types", {"type_id": "homeassistant", "name": "Home Assistant",
     "base_url": "http://172.30.0.58:8000/api", "default_width": 800, "default_height": 480,
     "default_bit_depth": 1})
print(post("/admin/instances", {"name": "Casa - Luzes", "hlss_type_id": "homeassistant"})["instance_id"])
PY
```

4. **Show it on a device**: LLSS admin UI → device → assign instance (and set it active), or
   `POST /api/admin/devices/<device_id>/assign-instance` with body `{"device_id", "instance_id"}`,
   then `POST /api/admin/devices/<device_id>/set-active-instance?instance_id=<id>`. With several instances on a device,
   a long press of ◀/▶ (BTN_12/BTN_13) switches between them.

## Verify

```bash
docker exec eink-llss python3 -c "import urllib.request as u; print(u.urlopen('http://172.30.0.58:8000/health').read())"
# {"status":"ok","version":"0.1.0","home_assistant":"connected","instances":1}
docker logs --tail 20 eink-hlss-hass     # 'frame frame_... -> inst_...' every minute
```

`home_assistant: disconnected` -> check `HA_TOKEN` and the logs. `instances: 0` -> LLSS has not
created/initialized an instance of this type yet.
