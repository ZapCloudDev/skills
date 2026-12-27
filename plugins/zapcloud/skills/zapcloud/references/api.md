# ZapCloud API guide

Everything a project needs to use ZapCloud programmatically: how to
authenticate, which APIs exist, how they behave, and step-by-step recipes for
the common jobs (run a VM, run containers on Managed Kubernetes, store files
in S3, use Managed OpenSearch, PostgreSQL, Redis and Kafka, send transactional
email). It is the reference of the `zapcloud` skill and the only ZapCloud
document you need. The newest copy is always at
https://git.zapride.ca/zap-cloud/skills.

> Source of truth: ZapCloud's OpenAPI contract. This guide describes API
> version `v1`.

**Contents:** [1 Configuration](#1-configuration) ·
[2 Conventions and errors](#2-conventions-read-once-applies-everywhere) ·
[3 First calls](#3-first-calls-sanity-check) ·
[4 API reference](#4-api-reference) (4.1 identity · 4.2 catalog · 4.3 SSH keys ·
4.4 servers · 4.5 volumes · 4.6 networking · 4.7 buckets · 4.8 Kubernetes ·
4.9 managed data services · 4.10 email · 4.11 container registry · 4.12 billing · 4.13 metrics) ·
[5 Recipes](#5-recipes) · [6 Secrets](#6-handling-secrets) ·
[7 Automate vs. by hand](#7-what-to-automate-vs-do-by-hand) ·
[8 Limits](#8-limits-and-not-yet-supported-v1) · [9 Quick reference](#9-quick-reference)

---

## 1. Configuration

Put these in your project's `.env` (never commit real values):

```dotenv
# Base URL of ZapCloud: no trailing slash, no /api/v1.
#   local dev (from the host):         http://localhost
#   local dev (from a Docker container): http://host.docker.internal:8080
#   production:                        https://zapcloud.dev
ZAPCLOUD_URL=http://localhost

# API key created in the ZapCloud console (Account → API keys). Starts with "zc_".
ZAPCLOUD_API_KEY=zc_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# Optional. If empty, discover it with GET /api/v1/projects (a project-scoped
# key sees exactly one project).
ZAPCLOUD_PROJECT_ID=

# Optional. Region slug (or id) to create resources in. If empty, use the
# first item of GET /api/v1/regions.
ZAPCLOUD_REGION=
```

**Local development is simulated.** The ZapCloud dev stack at
`http://localhost` uses mock drivers. Every API call works and every status
transition happens, but no real machine exists behind it:
- IPs are fake (`203.0.113.x`).
- The kubeconfig contains a mock token, so `kubectl` cannot connect.
- Managed OpenSearch, PostgreSQL, Redis and Kafka endpoints do not answer (their
  credentials and connection URIs are real-looking but point nowhere).

Use the dev stack to build and test your integration logic. Test real
deployments against production.

---

## 2. Conventions (read once, applies everywhere)

| Topic | Rule |
|---|---|
| Base path | `${ZAPCLOUD_URL}/api/v1` |
| Auth | Header `Authorization: Bearer ${ZAPCLOUD_API_KEY}` on every request. No cookies, no CSRF token, no `Origin` header needed. |
| Format | JSON in, JSON out. Send `Content-Type: application/json` on POST/PATCH. Requests are validated against the OpenAPI schema (`400` names the bad field); unknown fields are ignored. |
| Field names | `snake_case`. Timestamps are RFC 3339 UTC strings. IDs are opaque strings (UUIDs): never parse them. |
| Lists | Always `{"items": [...]}`. No pagination. Deleted resources disappear from lists. |
| Region | Every resource lives in exactly one Region, chosen at creation with `region_id`. `region_id` accepts the Region **id or slug** (e.g. `fsn1-de`). Responses always return the id. Nothing moves between Regions. |
| Async | Creating/deleting infrastructure returns `202 Accepted` with the resource in a transitional status (`building`, `creating`, `pending`, `deleting`). **Poll** `GET` on the resource until it reaches a final status. Suggested: every 5 s; VMs take ~1–2 min, Kubernetes ~1–3 min, managed services ~3–10 min. |
| Names | Most names are DNS labels: lowercase letters, digits, `-`, starting and ending alphanumeric. A bad server, network, cluster or managed-service name → `400 invalid_argument` whose message says exactly what's wrong (e.g. `name can't contain "_": use only lowercase letters, digits and hyphens`); a network can't be called `default`. Names are unique per project (per Region for servers, networks and buckets). A duplicate name → `409 already_exists`. Use this for idempotency: *list → find by name → create if missing*. |
| Secrets in responses | API key secrets, bucket secret keys: shown **once** at creation. Kubeconfigs and managed-service credentials: re-fetchable at any time. |
| Rate limits | 1,200 API requests per minute per API key (a console session: per user). Past it: `429` with `code: rate_limited` and a `Retry-After` header (seconds): wait that long, then retry. Requests with a wrong API key: 60 per minute per client address, then the same `429`. Poll at most once per resource every few seconds. |

### Errors

Every error has the same body:

```json
{ "code": "already_exists", "error": "a server with that name already exists in this project and region", "request_id": "zc-7f3k9q2m4x" }
```

`request_id` (also the `X-Request-Id` header on every response) is the
request's reference: log it, and quote it to ZapCloud support. A 4xx message
says exactly what to fix. A 5xx message only says something failed on
ZapCloud's side and names the reference; the details stay in ZapCloud's logs.

| HTTP | `code` | Meaning / what to do |
|---|---|---|
| 400 | `invalid_request` | Body/params don't match the schema (message says which field). Fix the request. |
| 400 | `invalid_argument` | Valid shape, invalid value (unknown size/image, bad CIDR, …). |
| 401 | `unauthenticated` | Missing, wrong, expired or revoked API key. |
| 403 | `permission_denied` | The key's user lacks the role, or the key is restricted to another project. |
| 404 | `not_found` | No such resource in this project. |
| 409 | `already_exists` | Name taken: find the existing one instead. |
| 409 | `failed_precondition` | Wrong state for the operation (e.g. kubeconfig before the cluster is `ready`, deleting an attached volume). Wait or fix order. |
| 429 | `resource_exhausted` | Quota/capacity exhausted (e.g. no public IPv4 address free in the Region: a new database, Kubernetes cluster, load balancer or floating IP is then refused at once, nothing is created or charged). Don't retry in a loop: try later or use another Region. |
| 503 | `unavailable` | Temporary backend problem; also when a valid key or session could not be checked just now (only `401` means the key is wrong). Retry with backoff (idempotent calls only). |

**Retry policy:** retry `GET`s and `503`s with exponential backoff. Do **not**
blindly retry a `POST` that timed out. Look up the resource by name first,
because the first attempt may have succeeded.

### API keys and permissions

- A key acts **as the user who created it**, with that user's role on the
  project. Roles:
  - `viewer`: read only;
  - `editor`: create and delete resources, read kubeconfigs and credentials;
  - `admin`: also manages members;
  - `owner`: also deletes the project.
- A **project-scoped key** (recommended) can only touch its own project. It can
  also read the Region catalog and list projects, where it sees just its own.
  It cannot create projects or API keys.
- A **send-email-only key** (`"scope": "email_send"`, needs `project_id`)
  can only send email from that project (`POST …/email/messages`), read
  message status and the daily limit (`GET …/email/messages…`,
  `GET …/email/quota`), and see its own project (`GET /projects`, `/me`).
  Everything else is `403`: no Regions, servers, clusters, databases,
  credentials, kubeconfigs, domains, suppressions or members. **When a task
  only sends email, this is the only key to ask for**: in the console,
  Project → API keys → "Send email only". The key's user must be an editor of
  the project, and the from domain must already be verified for the account.
- Keys can have an expiry date. Revoke them in the console; revocation takes
  effect within about a minute.

---

## 3. First calls (sanity check)

```bash
H="Authorization: Bearer $ZAPCLOUD_API_KEY"
API="$ZAPCLOUD_URL/api/v1"

curl -sH "$H" "$API/me"          # → {"auth_method":"api_key","email":"…",…}
curl -sH "$H" "$API/projects"    # → {"items":[{"id":"<PROJECT_ID>","name":"…","role":"owner",…}]}
curl -sH "$H" "$API/regions"     # → {"items":[{"id":"…","slug":"fsn1-de","display_name":"…","status":"ACTIVE"}]}
```

`GET /regions` lists only Regions accepting new resources (`status: ACTIVE`).

---

## 4. API reference

All project resources live under `/api/v1/projects/{projectId}/…` (below
shortened to `…/`). Every list accepts an optional `?region_id=` filter unless
noted.

### 4.1 Identity and project

| Method | Path | Notes |
|---|---|---|
| GET | `/me` | Who the key belongs to. |
| GET | `/projects` | Projects visible to the key. |
| GET | `/projects/{projectId}` | `{id, organization_id, name, role, member_count, created_at}` |
| GET | `/projects/{projectId}/activity?limit=100` | Audit log (who did what), newest first. Max 500. |
| GET | `/projects/{projectId}/limits` | `{vcpus, ram_mb, disk_gb, bucket_gb}` the project may hold and `…_used` now (every VM counts, also Kubernetes and managed database nodes; disk = root disks + volumes; bucket storage = the buckets' tier quotas). A create or rescale over a limit is `409` naming it; ZapCloud support raises limits |
| GET | `/projects/{projectId}/usage?resource_id=` | the usage ledger (nothing is charged yet): `[{resource_type, resource_id, resource_name, sku, quantity, unit_monthly_cents, unit_monthly_micros?, currency, started_at, ended_at?}]`; a rescale ends one period and starts the next when the new size takes effect, a delete ends it. A bucket's `object-storage-gb` period is its GB stored (measured each minute, a new period at most hourly), priced in `unit_monthly_micros` (7500 = $0.0075 a GB) |

Account management. Rows marked **user** need a user: a console session or a
key created without `project_id`; a project-scoped key gets `403` ("this
operation requires a user principal"). People usually do these by hand in
the console (section 7).

| Method | Path | Notes |
|---|---|---|
| GET | `/organizations` | **user**; the user's organizations (a personal one comes with the account) |
| POST | `/projects` | **user**; `{"name": "zapride", "organization_id"?: "…"}` (2–64 characters; default the personal organization; its owners and admins only) → `201`, you are its owner |
| PATCH | `/projects/{projectId}` | **user**, admin; `{"name": "…"}` |
| DELETE | `/projects/{projectId}` | **user**, owner → `204`; `409` naming what is left while it still has servers, volumes, buckets, clusters, managed services, public IPv4 addresses or registries (the organization's email domains stay) |
| GET | `/projects/{projectId}/members` | `{items: [{user_id, email, display_name, role, via, created_at}]}`; `via` is `user` or `team:<name>` |
| POST | `/projects/{projectId}/members` | **user**, admin; `{"email": "…", "role": "owner" \| "admin" \| "editor" \| "viewer"}` → `201`. The person must have signed in once (`404` otherwise) with a confirmed email address (`409` otherwise: they confirm it with a password reset and sign in again); only owners grant `owner` |
| DELETE | `/projects/{projectId}/members/{userId}` | **user**, admin → `204`; their open consoles close within about 25 s |
| GET | `/api-keys` | **user**; the user's keys (prefix, name, project, `scope`, expiry; never the secret) |
| POST | `/api-keys` | **user**; `{"name": "ci", "project_id"?: "…", "scope"?: "full" \| "email_send", "expires_at"?: "…"}` → `201` with `secret` (`zc_…`), **shown once**. With `project_id` the key reaches that project only (recommended); `email_send` (needs `project_id`) can only send email (§2) |
| DELETE | `/api-keys/{keyId}` | **user**; revoke → `204`, effective within seconds (open consoles close within about 25 s) |

### 4.2 Catalog (what you can create)

| Method | Path | Returns |
|---|---|---|
| GET | `/regions` | `Region{id, slug, display_name, status}` |
| GET | `/regions/{regionIdOrSlug}/sizes` | `Size{id, name, vcpus, ram_mb, disk_gb, price_monthly_cents, currency, family, available, list_price_monthly_cents?, max_per_org?}`: shared-vCPU families `eco-cpu` (1 GB RAM per vCPU), `eco-standard` (2 GB) and `eco-ram` (4 GB), named `<family>-<vCPU>c<RAM>g` (e.g. `eco-cpu-4c4g` = 4 shared vCPU / 4 GB / 20 GB disk; 1 to 8 vCPU: **at most 8 shared vCPU per VM**), and, in some Regions (bhs1-ca), **dedicated CPU** `ded-cpu-N` (N = 2, 4, 8; 4 GB RAM per vCPU): each vCPU is a host thread of its own, whole cores, never shared with another VM (steady CPU-bound work); a dedicated vCPU is priced as `dedicated_vcpu_weight` shared ones (the Region's rates; 4 today, so `ded-cpu-2` costs what it did). The old names (`eco-cpu-2`, `eco-standard-4`, ...) were retired on 2026-12-04 and are refused with their replacement in the message: same RAM and disk, twice the vCPU. `/public/catalog`'s `families[].cpu` is `shared` or `dedicated`. Prices are monthly in **USD**, computed from the Region's unit rates (a vCPU, a GB of RAM, 10 GB of SSD; see `/public/catalog`), billed by the started hour: each hour (counted from the resource's start; 10 minutes is a full hour) costs the monthly price / 720 in microdollars, rounded down, and a resource never costs more than its monthly price in a month. A public IPv4 (every floating IP, including a VM's own) is billed on top. `list_price_monthly_cents` is there when a size sells for less than its unit rates come to: you pay `price_monthly_cents`. **`max_per_org`** (today `eco-cpu-1c1g`: 3) is the most VMs of that size your organization may have, all projects and Regions together, stopped ones too; one more, or a resize to it, is refused (`409`), and it can't be a Kubernetes node. `available: false` = sold out in that Region right now (creating one returns 409). Sizes differ per Region; always list them. A size no longer sold is refused (400) with the size to use instead in the message; there is no alias, so update the name. |
| GET | `/public/catalog` | **No sign-in.** `{currency: "USD", families, regions: [{id, slug, display_name, rates: {vcpu_cents, ram_gb_cents, ssd_10gb_cents, ipv4_cents, object_storage_gb_micros, dedicated_vcpu_weight, managed_multiplier_pct}, sizes: [Size]}], email: {free_per_month, cents_per_1000}}`: every Region's sizes and prices. A size costs vCPUs × `vcpu_cents` (a dedicated vCPU counts as `dedicated_vcpu_weight` vCPUs) + RAM GB × `ram_gb_cents` + disk GB × `ssd_10gb_cents` / 10 (to the cent); a managed node the same for its size and storage × the engine's percent (150 = 1.5x). Object storage is `object_storage_gb_micros` per GB stored a month (7500 = $0.0075), with no transfer or request fees; email is `free_per_month` recipients free per organization, then `cents_per_1000`. Prices can change (from a stated time, for running resources too): read them, don't hard-code |
| GET | `/public/uptime` | **No sign-in.** `{services: [{service, region, region_name, state, days: [{day, measured_minutes, down_minutes}]}]}`: the measured uptime behind zapcloud.dev/status, at most 90 UTC days, checked every minute. `service` is `website`, `api`, `signin` or `email` (no `region`), or per Region `servers`, `network`, `object_storage`, `registry` or `control` (creating and changing resources). `state` now: `operational`, `degraded`, `down` or `not_measured`. Uptime = 1 - down / measured |
| GET | `/public/openapi.json` | **No sign-in.** This API's OpenAPI 3 document as JSON, tenant endpoints only (no admin, browser sign-in or investor-form paths): generate a client from it, or let an agent read it. It is also listed in `https://zapcloud.dev/.well-known/api-catalog` |
| GET | `/regions/{regionIdOrSlug}/bucket-tiers` | `[{id, name, max_bytes, max_objects, available, price_monthly_cents, currency}]`: a bucket's size caps (`small` 50 GB, `standard` 250 GB, `large` 1 TB, `large-2tb` 2 TB, `xlarge` 5 TB). `available`: the Region has room for one now. `price_monthly_cents` is 0: storage is billed per GB stored, not by the cap |
| GET | `/regions/{regionIdOrSlug}/images` | `Image{id, name, os_family, min_disk_gb, default_user}` (`default_user` is the SSH login, e.g. `ubuntu`). fsn1-de and bhs1-ca both offer `ubuntu-26.04` (Ubuntu 26.04 LTS), `ubuntu-24.04` (Ubuntu 24.04 LTS), `debian-13` (Debian 13), `rocky-9` (Rocky Linux 9) and `alpine-3.24` (Alpine Linux 3.24). A Region offers its own subset, and it changes: always list them |
| GET | `/managed-services/flavors?engine=opensearch\|postgresql\|redis\|kafka&region_id=…` | both required. `{items: [ManagedServiceFlavor{id, engine, name, node_size_id, vcpus, ram_mb, usable_ram_mb, storage_gb_per_node, storage, node_price_monthly_cents, currency, available, unavailable_reason?}], node_counts: [{count, name, description}], node_count_rescalable, cluster_mode?}`. Redis also has `cluster_mode: {shard_counts: [3,5,7,9], replicas_per_shard: [0,1], description, shards_rescalable}` (4.9). A managed instance is `node_count` nodes of one flavor, chosen independently, and costs `node_price_monthly_cents` × `node_count`. Flavors: `eco-cpu-4c4g`, `eco-cpu-8c8g`, `eco-standard-8c16g`, `eco-ram-8c32g` (local NVMe, the size's disk) and, for PostgreSQL and OpenSearch, `eco-cpu-8-ceph`, `eco-cpu-16-ceph` (replicated Ceph, only where the Region has it). `usable_ram_mb`: Redis's maxmemory (70%), OpenSearch's heap (50%), PostgreSQL's RAM less ~1 GB for the node's own services. Node counts: 1 or 3 (odd: failover needs a majority). Only flavors sold in that Region are listed; `available` says whether it can run one now (the size in stock, Ceph). A flavor no longer sold is refused naming the one to use instead |

The example IDs above are illustrative: always read the lists; they differ
per Region.

### 4.3 SSH keys

| Method | Path | Body |
|---|---|---|
| GET | `…/ssh-keys` | |
| POST | `…/ssh-keys` | Import: `{"name": "deploy", "public_key": "ssh-ed25519 AAAA… comment"}` → `201`. Or generate a key pair (like AWS): `{"name": "deploy", "generate": true}` → `201` with `private_key` (OpenSSH PEM). **Save it from that response**: ZapCloud keeps only the public key and never returns the private key again. |
| DELETE | `…/ssh-keys/{sshKeyId}` | `204` |

Keys are injected into servers **at creation only**. Changing keys later does
not affect running servers.

### 4.4 Servers (VMs)

| Method | Path | Body / notes |
|---|---|---|
| GET | `…/servers` | |
| POST | `…/servers` | see below → `202`, status `building` |
| GET | `…/servers/{serverId}` | poll until `active` |
| POST | `…/servers/{serverId}/actions` | `{"action": "start" \| "stop" \| "reboot" \| "hard_reboot"}` → `202` |
| POST | `…/servers/{serverId}/resize` | `{"size_id": "eco-cpu-8c8g"}` → `202`, `status: resizing` (with `resize_to_size_id`), the VM reboots once and keeps its disk, IPs and data, then `active` (or `stopped`). A size with a smaller disk is refused (disks never shrink), as is one over the project's limits, over the size's `max_per_org`, or without room in the Region (`409` says which). Not for nodes of a managed database or Kubernetes cluster: rescale those |
| DELETE | `…/servers/{serverId}` | `202`; disappears from lists when gone |
| GET | `…/servers/{serverId}/metrics?range=1h` | CPU, memory, disk, network from the hypervisor (see 4.13) |
| POST | `…/servers/{serverId}/password` | sets a new random password for the image's login user, for the **console only** → `{username, password}`, shown once (ZapCloud keeps no copy; call again for a new one). SSH stays key-only. `409` while stopped, and for VMs created before 2026-11-13 or whose guest agent isn't answering yet (it installs on first boot; use `sudo passwd` over SSH there) |
| POST | `…/servers/{serverId}/console` | browser console ticket → `{websocket_path, expires_at, protocol: "vnc"}`; open `wss://<host>` + `websocket_path` within a minute, in the same session (RFB for noVNC). Console-only: for automation use SSH. The server closes the WebSocket within about 25 s once the access that opened it ends (session signed out, API key revoked, permission removed) |
| GET | `…/servers/{serverId}/console/ws?ticket=…` | the WebSocket itself (subprotocol `binary`, RFB 3.8), with the same credentials as the ticket's request; `409` for a stopped VM |
| POST | `…/servers/{serverId}/snapshots` | `{"name": "before-upgrade"}` (optional; default `<server>-<UTC date and time>`) → `202` a `Snapshot`, `status: creating` for a few minutes, then `available`. An image of the VM's whole disk, taken while it runs (filesystems frozen for a moment through the guest agent) or stopped. One at a time per VM (`409`); 50 per project. Kept until you delete it, also after the VM is deleted; billed per GB stored (`snapshot-gb` on the price list) |
| POST | `…/servers/{serverId}/restore` | `{"snapshot_id": "<id>"}` → `202`, `status: building`, then as it was (`active`, or `stopped`): the VM's disk is **replaced** by the snapshot's (everything since is lost); its name, size, addresses and firewall stay. The snapshot must be in the VM's project and Region, and its `min_disk_gb` fit the VM's disk |
| PUT | `…/servers/{serverId}/backups` | `{"enabled": true}` → `200` the `Server` (`backups: true`): a backup every day (outside 03:00-04:30 and 07:45-11:30 UTC), the last 7 kept, for 20% of the size's price. `{"enabled": false}`, or deleting the VM: its backups are kept 7 more days (`expires_at`), billed per GB, then deleted |
| GET | `…/snapshots?server_id=…&region_id=…` | the project's snapshots and backups (filters optional), newest first; also those of VMs since deleted |
| GET | `…/snapshots/{snapshotId}` | one `Snapshot`; poll until `available` |
| DELETE | `…/snapshots/{snapshotId}` | `204`; deleted for good. `409` while it is still `creating` |

A server with `used_by` set (e.g. `"managed postgresql orders"`, `"Kubernetes cluster web"`) is a node of one of your resources that Zap Cloud runs; it goes when that resource is deleted. Change it through that resource: deleting, starting, stopping or resizing it, attaching or detaching volumes, and putting a floating IP on it answer `409`. A Kubernetes cluster's node may still be rebooted, and its console and password reset used (for debugging); a managed database's node refuses those too.

Create body:

```json
{
  "name": "web-1",                    // required, DNS label, ≤ 63 chars, unique per project+Region
  "region_id": "fsn1-de",             // required
  "size_id": "eco-cpu-2c2g",           // required, from /sizes
  "image_id": "ubuntu-26.04",         // required unless snapshot_id, from /images
  "snapshot_id": "<snapshotId>",      // instead of image_id: the VM starts from this snapshot or backup (same Region;
                                      //   the size's disk_gb must be at least its min_disk_gb); new name, addresses, SSH host keys
  "backups": true,                    // optional, default false: daily backups, +20% of the size's price
  "ssh_key_ids": ["<sshKeyId>"],      // optional
  "network_id": "<networkId>",        // optional; default = the project's "default" network (10.0.0.0/24), created on first use
  "assign_public_ip": true,           // optional, default true
  "user_data": "#cloud-config\n…"     // optional cloud-init: "#cloud-config…" or a "#!/bin/bash" script
}
```

A server's disk is its size's `disk_gb`. For more, pick a size that has it: some
come with more disk for the same vCPUs and RAM. (`root_disk_gb` is still
accepted; more than the size's disk is a `409` naming a size that has it.)

`Server` fields:
- `id`, `name`, `region_id`, `size_id`, `image_id`;
- `status`: `building | active | stopped | rebooting | error | deleting`;
- `status_message`;
- `private_ip`, `public_ip`, `network_id`;
- `ipv6`: the server's free public IPv6 address (one per server, the same
  through a resize). Empty in a Region without IPv6 and for servers made
  before their network had it. IPv6 is live and on by default in fsn1-de and
  bhs1-ca: every new server there gets one, by DHCPv6, on every image.
  Inbound IPv6 is closed until a firewall rule with an IPv6 `remote_cidr`
  (e.g. `::/0`) allows it; outbound works except mail (port 25);
- `vcpus`, `ram_mb`, `root_disk_gb`;
- `labels`;
- `backups`: daily backups are on (absent = off);
- `created_at`.

`Snapshot` fields: `id`, `name`, `kind` (`snapshot`: yours, kept until
deleted; `backup`: daily, rotated), `server_id`, `server_name` (the VM it was
taken of; it may since be deleted), `region_id`, `image_id` (the catalog image
that VM came from), `min_disk_gb`, `size_bytes` (as stored), `status`
(`creating | available | error`), `status_message`, `created_at`, `expires_at`
(when a kept backup goes). Snapshots stay in their Region. In `fsn1-de` (one
server) they are kept on that server; in `bhs1-ca` on a storage server apart
from the VMs. They are not the managed databases' backups (4.9): those have
their own endpoints and price. A stopped VM is billed in full; to stop paying
for one you keep, snapshot it and delete it, and make it again from the
snapshot later.

- SSH login user = the image's default user: `ubuntu` on Ubuntu, `debian` on
  Debian, `rocky` on Rocky Linux, `alpine` on Alpine. The hostname is set to
  the server name.
- Alpine has `doas`, not `sudo`: `doas apk add curl`. It also has no curl or
  bash until you add them (`apk add`), and runs OpenRC (`doas rc-service <name>
  restart`), not systemd.
- Your `user_data` runs *after* ZapCloud's own cloud-config (which sets the
  hostname and SSH keys, and turns SSH password login off: `ssh_pwauth: false`,
  which your own cloud-config can override). After both, ZapCloud's first-boot
  script installs `qemu-guest-agent` (for Reset password); it needs the
  distro's package mirror.
- Servers whose `labels` contain `zapcloud_k8s_cluster` or
  `zapcloud_managed_instance` belong to a Kubernetes cluster / managed
  service. **Never delete or reboot them directly**; manage the parent
  resource instead. ZapCloud sets labels; you can't.

In the web console (a VM's **Console** tab): a browser console on the VM's
screen (VNC, like Hetzner's or a recovery console). It names the login user;
log in with a password from **Reset password** (the dialog can type it into
the console). VNC has no clipboard, so **Paste text** types text as key
presses on a US keyboard layout (characters such a keyboard can't type are
refused). The page closes the console after 15 minutes without input, and the
VM stays logged in: log out when you're done. SSH stays key-only. Text on the
screen can't be copied; a text (serial) console is planned.

### 4.5 Volumes (block storage)

| Method | Path | Body / notes |
|---|---|---|
| GET | `…/volumes` | |
| POST | `…/volumes` | `{"name": "data", "region_id": "fsn1-de", "size_gb": 100}` (1–16384) → `202`, `creating` → `available` |
| POST | `…/volumes/{volumeId}/attach` | `{"server_id": "<serverId>"}` (same Region) → `attaching` → `in_use`; `device` e.g. `/dev/vdb` |
| POST | `…/volumes/{volumeId}/detach` | → `detaching` → `available` |
| POST | `…/volumes/{volumeId}/extend` | `{"size_gb": 200}` → the volume, bigger (online when attached; grow the filesystem in the VM afterwards: `growpart`, `resize2fs` / `xfs_growfs`). Never smaller |
| DELETE | `…/volumes/{volumeId}` | only when not attached (`409 failed_precondition` otherwise) |

A volume exists independently of servers (like EBS). Format and mount it
yourself inside the VM (e.g. in `user_data`). Volumes need Ceph in the
Region: where there is none (`fsn1-de` today), `POST …/volumes` answers
`409` "not available in this Region". Use a size with a bigger disk instead.

### 4.6 Networking

**Private networks**

| Method | Path | Body |
|---|---|---|
| GET | `…/networks` | |
| POST | `…/networks` | `{"name": "backend", "region_id": "fsn1-de", "cidr": "10.20.0.0/24"}` (`cidr` optional) |
| DELETE | `…/networks/{networkId}` | `409` while servers use it |

**Floating IPs** (public IPs you can move between servers)

| Method | Path | Body |
|---|---|---|
| GET | `…/floating-ips` | |
| POST | `…/floating-ips` | `{"region_id": "fsn1-de"}` → `{address, …}` |
| POST | `…/floating-ips/{floatingIpId}/associate` | `{"server_id": "<id>"}`; `{}` to disassociate |
| DELETE | `…/floating-ips/{floatingIpId}` | release |

A floating IP with `used_by` set (e.g. `"managed postgresql orders"`, `"Kubernetes cluster web"`) is the address of one of your resources that Zap Cloud runs. Associating or releasing it answers `409`; it is released when that resource is deleted. Leave those alone: they are your database's or cluster's endpoint.

Networks and firewall rules with `used_by` set are that resource's too: deleting them answers `409`, and creating a server on a managed database's network answers `409` (use a network of your own; a Kubernetes cluster's network takes your servers). You can still add firewall rules of your own beside them, for the same ports.

**Firewall rules.** A rule is either the Region's (every server of the project in that Region) or one server's (`server_id`).

| Method | Path | Body |
|---|---|---|
| GET | `…/firewall-rules` | |
| POST | `…/firewall-rules` | `{"region_id": "fsn1-de", "direction": "ingress", "protocol": "tcp", "port_from": 443, "port_to": 443, "remote_cidr": "0.0.0.0/0", "description": "HTTPS"}` |
| DELETE | `…/firewall-rules/{ruleId}` | |
| POST | `…/firewall-rules` (one server) | add `"server_id": "<id>"`: e.g. SSH from one address on that server only |
| GET | `…/servers/{serverId}/firewall` | → `{"rules": [its own], "region_rules": [{"rule": {...}, "effect": "applies" \| "partly" \| "replaced", "replaced_by": [ids]}]}` |

- `protocol` is one of `tcp`, `udp`, `icmp` or `any`. Omit the ports for
  `icmp` and `any`.
- `remote_cidr` is IPv4 or IPv6, and a rule covers that family only: to let
  anyone in, add the rule twice, with `0.0.0.0/0` and with `::/0`.
- **A Region rule (no `server_id`) applies to every server of the project
  in that Region**, Kubernetes and managed-service nodes included.
- **A database's or cluster's own rules reach its own nodes only**
  (`"applies_to": "nodes"`, with `used_by`): its ports are not opened on your
  other servers. They also apply to servers you put on that cluster's
  network. **A load balancer's rules reach the servers behind it only**, in
  the same way: they follow its members. `applies_to` on every rule says who it is for: `region`, `server`
  or `nodes`.
- **A server's own rules replace the Region rules for the same direction,
  protocol and ports on that server**, over IPv4 and IPv6 alike; the Region
  rules they don't touch still apply. A server rule for TCP 22 from
  `203.0.113.7/32` leaves SSH open to that address only, on that server
  only (the Region's `0.0.0.0/0` and `::/0` SSH rules no longer apply
  there). A Region `any` rule is replaced only by a server `any` rule, and
  rules with `used_by` are never replaced. Only your own servers take rules
  of their own (a database's or cluster's node answers `409`). Deleting a
  server deletes its rules.
- Inbound traffic is denied unless a rule allows it. The defaults allow
  SSH (22) and ICMP over IPv4; IPv6 has no default rules. Kubernetes and managed services add the rules they
  need themselves.
- Outbound traffic is allowed.

**Load balancers.** TCP load balancers in front of your servers: one public
IPv4 for the lot, so the members need none.

| Method | Path | Body / notes |
|---|---|---|
| GET | `…/load-balancers` | yours, and those a managed database or cluster uses (`used_by`; changed through that only) |
| POST | `…/load-balancers` | `{"name": "web", "region_id": "bhs1-ca", "ports": [80, 443], "member_server_ids": ["<id>", "<id>"]}` → `202`, `status: creating`. Optional: `network_id` (default: the default network), `public_ip` (default `true`), `allowed_cidr` (default `0.0.0.0/0`) |
| GET | `…/load-balancers/{loadBalancerId}` | poll until `status: active` and `public_ip` is set (the address goes on once every member is set up, usually within a minute); `members`: each member on each port, `online` / `offline` / `pending` |
| PATCH | `…/load-balancers/{loadBalancerId}` | `{"member_server_ids": [...]}` and/or `{"ports": [...]}` (each the new full list); the address and public IPv4 stay |
| DELETE | `…/load-balancers/{loadBalancerId}` | `202`; its public IPv4 and firewall rules go with it, the member servers stay |

- TCP only: each port goes to the **same port** on every member. No TLS
  termination: terminate TLS on your servers (e.g. Caddy or nginx there).
- Health check: a TCP connect to each member's port every 5 s; a member is
  taken out after 2 misses and put back when it answers. `status: degraded`
  while a member is out on some port.
- It opens its ports in the project's firewall to `allowed_cidr` and to its
  network (the health checks come from there). Those rules show
  `used_by: "load balancer <name>"`; they, and its public IPv4, can't be
  deleted on their own (`409`): they go with it. As every rule, they apply to
  every server of the project in the Region.
- Members are servers of yours on its network; a deleted server leaves its
  members by itself. Billed per month (`load-balancer` on the price list)
  plus its public IPv4.

### 4.7 Buckets (S3-compatible object storage)

| Method | Path | Body / notes |
|---|---|---|
| GET | `…/buckets` | |
| POST | `…/buckets` | `{"name": "zapride-uploads", "region_id": "fsn1-de"}` (3–42 chars, `[a-z0-9-]`) → `201` |
| POST | `…/buckets/{bucketId}/credentials` | → `{endpoint_url, access_key_id, secret_access_key}`: **secret shown once**; call again to mint another pair |
| GET | `…/buckets/{bucketId}` | one bucket, with `tier_id`, `max_bytes`, `max_objects` (its tier's quota: writes beyond it fail) |
| POST | `…/buckets/{bucketId}/tier` | `{"tier_id": "large"}` → the bucket, at once. `409` below what it already stores, over the project's bucket storage limit, or when the Region has no room for it (the error names the largest that fits). `POST …/buckets` takes `tier_id` too (default: `standard`, or the largest the Region has room for) |
| GET | `…/buckets/{bucketId}/objects?prefix=docs/&continuation_token=&limit=200` | one "folder": `{prefix, folders: ["docs/a/"], objects: [{key, size_bytes, last_modified, etag}], next_continuation_token?}` |
| GET | `…/buckets/{bucketId}/object?key=docs/a.txt` | details: `{key, size_bytes, content_type, etag, last_modified, metadata}` |
| DELETE | `…/buckets/{bucketId}/objects?key=…` or `?prefix=docs/` | one object, or a folder 1000 per call → `{deleted, truncated}` (call again while `truncated`) |
| POST | `…/buckets/{bucketId}/presigned-urls` | `{"key": "docs/a.txt", "method": "GET" \| "PUT", "download_name"?: "a.txt"}` → `{url, method, expires_at}` (15 min, that object only). PUT the file as the body (≤ 5 GiB); an empty object whose key ends in `/` is a folder |
| GET | `…/buckets/{bucketId}/metrics?range=1h` | size, objects, requests (see 4.13) |
| DELETE | `…/buckets/{bucketId}` | `409` if not empty |

S3 client settings:
- **Bucket name:** use the bucket's `backend_name` field (e.g.
  `zc-59d284c0-zapride-uploads`), **not** `name`.
- **Endpoint:** `endpoint_url`.
- **Region:** `us-east-1`.
- **Addressing:** path-style (`forcePathStyle: true` / `ForcePathStyle = true`).
- **Scope:** the credentials only work for that one bucket.
- **Transport:** `https://s3.<region>.zapcloud.dev` (e.g.
  `https://s3.fsn1-de.zapcloud.dev`, a public certificate) in Regions that have
  it; older buckets elsewhere may still show `http://<ip>:3900`. Always use
  the bucket's `endpoint_url`.
- **Browser uploads:** presigned URLs from `…/presigned-urls` go straight
  to S3. The first use puts a CORS rule `zapcloud-console` (the console's
  origin, GET/PUT/HEAD) on the bucket next to your own rules; keep it if you
  manage CORS yourself, or the console's file browser stops working.
- **Not supported yet** (the backend is Garage): object versioning, lifecycle
  rules, bucket policies/ACLs. Multipart uploads, presigned URLs and range
  reads work.
- **The console's file browser** (a bucket's **Files** tab) is built on the
  `objects`, `object` and `presigned-urls` calls above: folders, upload with
  progress (one PUT, so at most 5 GiB per file; use an S3 client's multipart
  upload for bigger ones), new folder, details, download, delete. No rename
  or move.

### 4.8 Managed Kubernetes

| Method | Path | Body / notes |
|---|---|---|
| GET | `…/kubernetes-clusters` | no `region_id` filter |
| POST | `…/kubernetes-clusters` | see below → `202`, `pending` |
| GET | `…/kubernetes-clusters/{clusterId}` | poll until `ready` (or `failed`, see `status_message`) |
| GET | `…/kubernetes-clusters/{clusterId}/kubeconfig` | `{"kubeconfig": "<YAML>"}`; `409` until `ready` |
| POST | `…/kubernetes-clusters/{clusterId}/scale` | `{"node_count"?: 5, "node_size_id"?: "eco-standard-8c16g", "delete_volumes"?: false}` → `202`, `status: updating` until `ready` again (the cluster keeps running; progress in `status_message` and each node's `status`/`size_id`). New nodes come at the new size; existing nodes are resized one at a time (cordoned, drained honoring PodDisruptionBudgets, resized in place, uncordoned; workers first, the server node last, whose API pauses for its reboot); removed nodes are the newest, drained first. `409` over the project's limits or the Region's room, for a smaller-disk size, or when a node to remove holds a PersistentVolume (node-local) unless `delete_volumes: true` |
| GET | `…/kubernetes-clusters/{clusterId}/metrics?range=1h` | nodes by readiness, pods by phase, and each node VM's CPU, memory, disk and network (see 4.13) |
| DELETE | `…/kubernetes-clusters/{clusterId}` | `202` → `deleting`; removes its VMs, IP, firewall rules, network. `409` while a database allows it (`allowed_network_id`): change that first |

Create body:

```json
{
  "name": "apps",             // required, DNS label ≤ 32 chars, unique per project
  "region_id": "fsn1-de",     // required
  "node_count": 3,            // required, 1–50 (node 0 = control plane + worker)
  "node_size_id": "eco-cpu-8c8g",// required, from /sizes: at least 2 GB of RAM and no max_per_org, else 400
  "version": "v1.33",         // optional k3s channel ("stable" if omitted)
  "public_http": true         // optional, default false: TCP 80 and 443 open from anywhere on this cluster's nodes only
}                             //   (fixed later), instead of a firewall rule for every server of the project
```

`KubernetesCluster` fields:
- `id`, `name`, `region_id`;
- `node_count`, `node_size_id`, `version`;
- `status`: `pending | provisioning | ready | failed | deleting`;
- `status_message`, `provisioning_step`;
- `api_endpoint` (`https://<public-ip>:6443`);
- `nodes[] {server_id, name, role, private_ip, status}`;
- `created_at`.

What you get:
- **Distribution:** [k3s](https://k3s.io) on VMs running the newest Ubuntu
  image the Region offers, in a private network. Only node 0 has a public IP; it is the host part of
  `api_endpoint`.
- **Credentials:** the kubeconfig is **cluster-admin**. Treat it like a root
  password (see §6).
- **Certificates are renewed automatically.** k3s's certificates last a
  year (its CAs 10 years). About 85 days before they expire, ZapCloud
  restarts k3s on each node, one at a time, server first, between 04:00 and
  06:00 UTC. While the server restarts, the API at `api_endpoint` doesn't
  answer for about 10 seconds; your pods, Services and Ingress traffic keep
  running (k3s restarts without stopping containers). Retry API calls that
  fail with a connection error.
- **A kubeconfig stops working after its certificate's lifetime.** Its
  client certificate (`client-certificate-data`) is valid for a year from
  when the cluster issued it. After a renewal, `GET …/kubeconfig` returns a
  renewed one; a copy downloaded earlier keeps working until its own expiry
  date and is then refused (`401 Unauthorized`). Fetch the kubeconfig again
  instead of keeping a copy (§6).
- **Built in:** k3s's defaults.
  - **Traefik** ingress controller and **ServiceLB**: a `LoadBalancer`
    Service is exposed on the nodes' IPs, so publicly on node 0's IP.
  - **local-path** StorageClass: PersistentVolumes live on one node's
    disk. They are not replicated and are lost if that node is replaced.
- **Images:** nodes pull from the project's ZapCloud container registry in
  the cluster's Region with no image pull secret (§4.11). Other registries
  (GHCR, Docker Hub) need an `imagePullSecret` for private images.
- **Not included:**
  - a cloud LoadBalancer or network-attached PersistentVolumes;
  - autoscaling, upgrades, or resizing after creation.

**Apps.** What the `zap` CLI put on a cluster (recipe 5.2;
https://zapcloud.dev/docs/apps), also in the console under Apps.
New versions come from `zap deploy`
only: this API has no code to build.

| Method | Path | Body / notes |
|---|---|---|
| GET | `…/apps` | `{"items": [App], "unreachable": ["<cluster>"]}`: every cluster's apps, without copies, releases, jobs and secrets. `unreachable`: ready clusters that didn't answer |
| GET | `…/kubernetes-clusters/{clusterId}/apps/{appName}` | `App{name, cluster_id, cluster_name, region_id, version, releasing, address, domains: [{name, ready}], processes: [{name, command, count, max_count, memory_mb, files, web, running}], copies: [{name, process, state, restarts, started_at, cpu_millis, memory_mb}], releases: [{version, kind, note, by, created_at, status, reason, image}], jobs: [{name, schedule, command, last_status, last_at}], secrets: ["NAME"]}`. While `releasing`, poll every few seconds; the first release then says how it went |
| GET | `…/kubernetes-clusters/{clusterId}/apps/{appName}/logs?process=web&lines=200` | `{"items": [{at, copy, text}]}`, oldest first; `lines` (1-1000) of each copy |
| PATCH | `…/kubernetes-clusters/{clusterId}/apps/{appName}/secrets` | `{"set": {"NAME": "value"}, "unset": ["OLD"]}` → `202`. The app restarts with them; if it doesn't come up, both go back. Values can't be read back |
| POST | `…/kubernetes-clusters/{clusterId}/apps/{appName}/domains` | `{"domain": "shop.example.com"}`. `ready: false` until its A record leads to `address`: change the DNS, then call it again. HTTPS follows within a minute |
| DELETE | `…/kubernetes-clusters/{clusterId}/apps/{appName}/domains/{domain}` | the first address stays (`409`) |
| POST | `…/kubernetes-clusters/{clusterId}/apps/{appName}/scale` | `{"process": "web", "count": 2, "max_count": 6, "memory": "512mb"}` → `202`. `max_count` (missing = none): more copies while they use over 0.7 of a vCPU each. The app's `zap.toml` isn't changed: the next deploy sets it back |
| POST | `…/kubernetes-clusters/{clusterId}/apps/{appName}/rollback` | `{"version": 12}`, or `{}` for the version before → `202`: its image, settings and secrets |
| DELETE | `…/kubernetes-clusters/{clusterId}/apps/{appName}` | `204`; its versions, secrets and lasting files too. The cluster and databases stay, and are billed |

`409 failed_precondition` also means: another release runs, or the cluster
doesn't answer. `429 rate_limited`: over 8 calls about a project's apps at once.

### 4.9 Managed data services: OpenSearch, PostgreSQL, Redis, Kafka

One API for all three; `engine` picks which.

| Method | Path | Body / notes |
|---|---|---|
| GET | `/managed-services/flavors?engine=…&region_id=…` | node flavors (with the Region's node price) and node counts per engine (4.2, table below) |
| GET | `…/managed-services?engine=…&include_deleted=true` | both optional; `include_deleted` adds deleted PostgreSQL databases whose backups are still kept (`status: deleted`, `backups_expire_at`) |
| POST | `…/managed-services` | see below → `202`, `pending` |
| GET | `…/managed-services/{instanceId}` | poll until `ready` |
| PATCH | `…/managed-services/{instanceId}` | `{"replication_durability": "async" \| "preferred" \| "required"}`, PostgreSQL with standbys, `ready` only → `200`, `replication_state: applying` until applied (about a minute; no restart). PostgreSQL: `{"maintenance_window": {"day_of_week": 0-6, "start_hour": 0-23}}` (UTC, 0 = Sunday) or `{"maintenance_window": {"reset": true}}`. Who may reach it, any engine, `ready` only: `{"allowed_cidr": "203.0.113.0/24", "allowed_network_id": "<network id>"}` (either or both; `""` clears one, one must stay set; `409` during a rescale). Takes effect within seconds: the new rules are added before the old ones go |
| POST | `…/managed-services/{instanceId}/upgrade` | PostgreSQL: `{"targets": {"pgbouncer": "1.26.1"}}` (versions from `components[].available`) schedules an upgrade for the maintenance window; `{"now": true}` starts the scheduled one now → `202`; `409` while one runs or when not `ready` |
| POST | `…/managed-services/{instanceId}/rescale` | `{"flavor_id"?: "eco-cpu-8c8g", "node_count"?: 3, "shards"?: 5, "accept_no_backup"?: false}` (each omitted = unchanged; `shards` only for Redis Cluster Mode, whose `node_count` follows) → `202`; watch `rescale.state` (`running` → `done` / `failed`, with `detail`, `steps`, `switchovers`, `from_`/`to_flavor_id`, `from_`/`to_node_count`); `flavor_id` and `node_count` change when done. Nodes are resized in place one at a time: PostgreSQL after a fresh base backup, standbys first, a switchover, the old primary (a few seconds of failed writes; reconnect and retry); Redis primary last (a Sentinel failover); OpenSearch one node at a time. Memory and connection settings follow the new size. Only PostgreSQL changes its node count (1 ↔ 3, `node_count_rescalable`); Redis Cluster Mode changes `shards` instead (new shards' nodes join and hash slots move to them; fewer: the last shards' slots move away first, then their nodes go; no key is lost; `from_`/`to_shards` in `rescale`); both with a flavor at once is fine. `400`: an unknown flavor or a node count the engine doesn't run. `409`: less storage per node (disks never shrink), another storage type, another node count for Redis/OpenSearch, over limits or the Region's room, an upgrade pending, or Redis/OpenSearch without `accept_no_backup` (they have no backups) |
| GET | `…/managed-services/{instanceId}/credentials` | `{endpoint, username, password, ca_certificate, database?, uri, read_only_uri?, pooler_uri?}`; `409` until `ready` |
| PUT | `…/managed-services/{instanceId}/snapshot-credentials` | OpenSearch: `{"access_key_id": "GK…", "secret_access_key": "…"}` (a key of your bucket in the same Region, `POST …/buckets/{bucketId}/credentials`) → `202` `SnapshotCredentials{configured, access_key_id, endpoint_url, region, client, status, nodes_applied, nodes_total, message?, updated_at}`. Every node's keystore gets them as the repository-s3 client `default`, already pointed at `endpoint_url` (path-style); each node applies them within about a minute, no restart: `status` `pending` → `applied` (`failed` with `message`). Setting again replaces them. `409`: not OpenSearch, being deleted, or the Region has no object storage. Clusters created before 2026-11-29 have no agent for this: `pending` stays, with a `message` (create a new one). Snapshots: 5.4 |
| GET | `…/managed-services/{instanceId}/snapshot-credentials` | the same, never the secret; `status: none` when not set |
| DELETE | `…/managed-services/{instanceId}/snapshot-credentials` | `202`: every node drops them (`pending` → `none`) |
| GET | `…/managed-services/{instanceId}/metrics?range=1h` | per engine, see 4.13 |
| GET | `…/managed-services/{instanceId}/backups` | PostgreSQL: `{items: [{id, started_at, finished_at, size_bytes}], earliest_restore_time?, latest_restore_time?, retention_days}`; also for a deleted database until its `backups_expire_at`; `409` for other engines |
| DELETE | `…/managed-services/{instanceId}` | `202` → `deleting` |

Create body:

```json
{
  "engine": "postgresql",          // required: opensearch | postgresql | redis | kafka
  "name": "orders",                // required, DNS label ≤ 32 chars, unique per project and engine
  "region_id": "fsn1-de",          // required
  "flavor_id": "eco-cpu-8c8g",     // required, one of the engine's flavors (GET /managed-services/flavors)
  "node_count": 3,                 // 1 (standalone) or 3 (high availability); omit with Redis "mode": "cluster"
  "mode": "replication",           // Redis only: replication (default) or cluster (sharded: shards x replicas below)
  "shards": 3,                     // Redis Cluster Mode: 3, 5, 7 or 9 primaries
  "replicas_per_shard": 1,         // Redis Cluster Mode: 0 or 1 (default 1)
  "version": "18",                 // optional, engine default when omitted (below)
  "allowed_cidr": "203.0.113.0/24", // optional, public addresses that may reach the client port; default 0.0.0.0/0 (none with allowed_network_id): narrow it!
  "allowed_network_id": "…",        // optional, one of your networks in the Region (GET …/networks): its VMs may reach it, also those without a public IPv4; or a Kubernetes cluster's
  "replication_durability": "preferred", // optional, PostgreSQL with 3 nodes only (400 with 1); default preferred
  "restore_from": {                 // optional, PostgreSQL: start from another database's backups (5.5)
    "instance_id": "…",             //   same project, Region and major version; may be deleted (until backups_expire_at)
    "target_time": "2026-11-11T09:30:00Z" // optional; absent = the latest point. Inside the window from GET …/backups
  }
}
```

| | OpenSearch | PostgreSQL | Redis |
|---|---|---|---|
| Flavors | `eco-cpu-4c4g`, `eco-cpu-8c8g`, `eco-standard-8c16g`, `eco-ram-8c32g` (Ceph flavors only where the Region has Ceph) | same | `eco-cpu-4c4g`, `eco-cpu-8c8g`, `eco-standard-8c16g`, `eco-ram-8c32g` |
| 1 node | single node, no redundancy | standalone, no standby (backups still work) | standalone, no replica |
| 3 nodes | 3 data + cluster-manager nodes, replicas on other nodes | primary + 2 standbys (streaming, automatic failover, read-only endpoint) | primary + 2 replicas: **replication, not sharding**: each node holds a full copy, Sentinel fails over; memory for data is one node's |
| Cluster Mode | - | - | `mode: cluster`: **sharded** Redis Cluster, `shards` × (1 + `replicas_per_shard`) nodes; memory for data = every primary's together (below) |
| Node count later | fixed (create a new instance) | 1 ↔ 3 by rescale | replication: fixed (create a new instance); Cluster Mode: `shards` by rescale |
| Storage | local NVMe (the size's disk); `-ceph` flavors: replicated Ceph volumes, only where the Region has Ceph | same | local |
| `version` | `3.x` (default), `2.x`, or exact like `2.19.3` | major `14`–`18` (default `18`) | `8` (default, latest 8.x), `8.N`, or `7.2` |
| `endpoint` | `https://<ip>:9200` | `postgresql://<ip>:5432` (primary); also `read_only_endpoint` `:5433` (standbys, with 3 nodes) and `pooler_endpoint` `:6432` (PgBouncer) | `rediss://<ip>:6379` (Cluster Mode: a seed; nodes at `<ip>:7000+n`) |
| `username` | `admin` (full access) | `zcadmin`: owns `defaultdb`, may create databases and roles; not a superuser | `default`: every command except the admin ones (`CONFIG`, `REPLICAOF`, `SHUTDOWN`, `CLUSTER RESET`, …) |
| `database` | - | `defaultdb` | - |
| TLS | HTTPS only | TLS only (plaintext is refused) | TLS only (`rediss://`) |
| Failover | cluster-internal | automatic (CloudNativePG); the endpoint follows the primary | automatic (Sentinel); the endpoint follows the primary. Cluster Mode: a shard's replica takes over its primary's slots |
| Self-healing | - | - | a node VM down or unresponsive for 5 min is replaced (below) |

**Who may reach it** (every engine). A database runs in a network of its own;
its nodes' `private_ip` are on it and nothing outside reaches them. Clients
use the endpoint, and the firewall checks the address they come from:
- A VM with a public IPv4 comes from that address: put it in `allowed_cidr`.
- A VM without one comes from its network's router address: allow the network
  with `allowed_network_id`. The traffic stays inside the Region.
- A Kubernetes cluster: allow its network the same way (`used_by`
  `"Kubernetes cluster <name>"`). All its nodes and pods get in, node 0 with
  its public IPv4 too. Another database's network is refused.
- A private range (10/8, 172.16/12, 192.168/16, 100.64/10) in `allowed_cidr`
  is refused (`400`): the first three never match, and 100.64/10 holds every
  network's router, other customers' too.
- A network or cluster a database allows can't be deleted (`409`) until it
  doesn't. A database takes one network.

**Kafka** (Apache Kafka 4, no ZooKeeper):

| | Kafka |
|---|---|
| Flavors | `eco-cpu-4c4g`, `eco-cpu-8c8g`, `eco-standard-8c16g`, `eco-ram-8c32g`, local NVMe. Sold in `bhs1-ca` (Canada) only today: offered where `managed-services/flavors?engine=kafka` lists any |
| `node_count` | 1 (one broker, one copy: development) or 3 (3 copies of every partition, a write waits for 2: works with one broker down). Fixed later: create a new instance |
| `version` | `4.3` (default) or `4.4` |
| `endpoint` | `<ip>:9092`: the bootstrap server, no scheme. Clients are then sent to each broker on its own port of the same address, `<ip>:9192`, `:9193`, `:9194` (`topology[].address`), so allow those outbound too |
| Security | `SASL_SSL`, `SCRAM-SHA-512`, user `app`, `ca_certificate`. No `uri` |
| The user may | create, change, read, write and delete topics; use consumer groups and transactions. Not: broker configuration, users, ACLs |
| Topics | made by the first write (3 partitions) or by your tools; kept 7 days unless you set `retention.ms` / `retention.bytes` on the topic |

- **Clients:** any that speaks SCRAM. Those built on librdkafka (Python
  `confluent-kafka`, .NET, `kcat`) need version 2.6.1 or later (older ones
  are refused as if the password were wrong).
- **Produce with `acks=all` and retries** (most clients' defaults): then a
  broker restart or loss refuses no write. A write can wait meanwhile (32 s at
  most in our resize test), so keep delivery timeouts at 60 s or more.
- **Watch the disk** (metrics panel `disk_used`): from 85% used, writes are
  refused until it is below 75%, as a full disk would stop the broker. The
  error is `TopicAuthorizationException` ("Not authorized to access topics",
  `TOPIC_AUTHORIZATION_FAILED`) on every topic at once; reads go on. Shorten
  retention, delete topics or rescale to a bigger flavor: new writes then
  work again, with no restart (tested with the Java client). **Handle the send
  error:** client libraries don't retry this one, so a refused message is lost
  unless your code sends it again.
- A rescale does one broker at a time, every copy in sync between them. No
  backups, and a lost broker is not replaced by itself yet.

- **Always verify TLS** with `ca_certificate` (a PEM string, the instance's
  own CA; the endpoint IP is in the certificate). Don't disable verification.
  - OpenSearch: pass it as the CA bundle (`curl --cacert`).
  - PostgreSQL: `uri` already has `sslmode=verify-full`; point
    `sslrootcert` / `PGSSLROOTCERT` (or your driver's root-CA option) at it.
  - Redis: pass it as the CA (`redis-cli --tls --cacert`, `ssl_ca_certs`,
    `tls: { ca }`, …).
- **`uri`** is the endpoint with the username and password (and, for
  PostgreSQL, the database and `sslmode=verify-full`) filled in. Treat it as
  a secret.
- **Endpoint availability:** the endpoint IP sits on a health-checked load
  balancer in front of every node, so losing any one VM, node 0 included,
  keeps the endpoint up. PostgreSQL and Redis fail over automatically: the
  endpoint reaches the new primary within ~10–30 s after its pod or process
  dies, and ~75 s after its VM stops. Reconnect and retry on errors.
- **PostgreSQL read-only endpoint and PgBouncer** (same address, same CA,
  user and password; `read_only_uri` / `pooler_uri` are ready to use):
  - `:5433` reaches only the standbys. Use it for reads that can lag the
    primary by a moment. It refuses connections while no standby is up, so
    fall back to the primary URI if you must read then. Writes there fail
    (`read-only transaction`).
  - `:6432` is PgBouncer in **transaction** mode in front of the primary.
    Use it for many short-lived connections (serverless, many app
    instances). Protocol-level prepared statements work. Session state
    does not survive between transactions: `SET` (use `SET LOCAL`),
    `LISTEN`/`NOTIFY`, session advisory locks, temp tables across
    transactions. Use `uri` (direct) for migrations and anything that needs
    a session.
  - Databases created before these existed have neither (no `*_endpoint`
    fields).
- **PostgreSQL replication durability** (`replication_durability`, 3
  nodes, with standbys):
  - `async`: commits don't wait for a standby. Fastest, but a failover can
    lose the last few acknowledged writes.
  - `preferred` (default): each commit waits for one standby, but if none is
    up, writes go on without that guarantee.
  - `required`: every commit waits for a standby, so an acknowledged write
    is on two nodes; writes pause while no standby is up.

  A database that grows from 1 to 3 nodes gets `preferred`; back on 1 node it
  has none.

  Change it on a running database with PATCH: no restart. `replication_state`
  says what the database is doing now: `synchronous`, `async`,
  `async_fallback` (`preferred` with no standby up), `writes_waiting`
  (commits are waiting for a standby), or `applying`. `replication_detail`
  is one human line about it.
- **PostgreSQL backups:** automatic for every database. The transaction log
  is archived continuously and a full backup is taken weekly, kept 7 days.
  You can restore to any moment from `earliest_restore_time` to
  `latest_restore_time` (about 6 minutes behind now), or to the latest point.
  A restore always creates a **new** database (own endpoint, CA and password;
  same databases, roles and data as of that moment); the source is never
  changed. A deleted database's backups are kept 7 days, so it can still be
  restored. The backup store is ZapCloud's, not one of your buckets.
- **PostgreSQL extensions.** `zcadmin` (or a database's owner) turns these on
  with `CREATE EXTENSION`, on every version: PostGIS 3.7 (`postgis`, and
  `postgis_raster`, `postgis_topology`, `postgis_sfcgal`,
  `address_standardizer`, `address_standardizer_data_us`, `pgrouting`; from
  PostgreSQL 16 on also `postgis_tiger_geocoder`), pgvector (`CREATE EXTENSION
  vector`), `btree_gin`, `btree_gist`, `citext`, `cube`, `dict_int`, `fuzzystrmatch`, `hstore`, `intarray`,
  `isn`, `lo`, `ltree`, `pg_trgm`, `pgcrypto`,
  `seg`, `tablefunc`, `tcn`, `tsm_system_rows`, `tsm_system_time`, `unaccent` and `uuid-ossp`.
  Others are refused (`permission denied to create extension`). A dump that
  uses them restores as `zcadmin` with `pg_restore --no-owner --no-acl`.
  pgvector and PostGIS: databases created or restored since 2026-12-21; for an
  older one, restore it into a new database, or ask support. PostGIS's GDAL
  drivers are off: no `ST_AsTIFF`, `ST_AsPNG` or `ST_FromGDALRaster`.
- **Redis Cluster Mode** (`"mode": "cluster"`): for large caches. The 16,384
  hash slots are spread over `shards` primaries; `usable_ram_mb` on the
  instance is all of them together. Use a **cluster-aware client** (redis-py
  `RedisCluster`, ioredis `Cluster`, go-redis `ClusterClient`, Lettuce,
  `redis-cli -c`) with TLS and the instance CA, seeded with `endpoint`
  (`:6379`): it is redirected (MOVED/ASK) to `<ip>:7000` … `<ip>:7000+n-1`,
  one port per node on the same address. Multi-key commands need their keys in
  one slot (hash tags `{user42}:a`, `{user42}:b`); `SELECT` other than 0 does
  not exist. With 1 replica per shard, a replica takes over its shard
  within seconds when its primary fails (writes to that shard fail
  meanwhile; retry). With 0 replicas, a lost node's shard comes back
  **empty** when its replacement joins. `topology` on the instance lists
  every node's role, shard, hash slots and address (read about every 30 s);
  replication mode's `topology` lists the primary and its replicas.
- **Redis self-healing** (both modes, standalone too): a node whose VM is
  stopped, in error or gone, or (while other nodes answer) whose Redis does
  not serve, for 5 minutes, gets a replacement VM that joins (a replica of
  the current primary; in Cluster Mode the shard's replica, or the shard's
  slots back, empty, when it had none) and is swapped into the load
  balancer; the old VM is deleted and that deletion is retried until the
  Region confirms it gone. `replacements` on the instance (newest first):
  `{node, old_server_id, new_server_id, reason, state: replacing | cleaning |
  done, delete_attempts, last_error, started_at, joined_at, old_deleted_at}`.
  A standalone Redis's replacement starts empty.
- **Not included yet:** managed backups for OpenSearch (take your own
  snapshots to your bucket: 5.4) and Redis, major version
  upgrades (restore into a new instance of the
  new major), a pooled read-only endpoint, read-only endpoints for Redis
  replicas, OpenSearch Dashboards; switching a Redis between replication and
  Cluster Mode (create a new instance), or changing its replicas per shard.

- **`components`** on a managed service: what runs, as last reported
  (`[{name: "cloudnative-pg", version: "1.30.1"}, …]`; PostgreSQL also
  `postgresql`, `k3s`, `barman-cloud-plugin`, `cert-manager`, `pgbouncer`,
  `zc-pg-agent`). PostgreSQL adds `available` (newer releases ZapCloud has
  pinned and allows with the rest, newest last) and, while one is pending or
  running, `upgrading_to`.
- **PostgreSQL upgrades** (minor versions and the components around it):
  - **When:** in the database's weekly **`maintenance_window`** (2 hours,
    UTC; `is_default: true` until you set one), unless you start it with
    `{"now": true}`. ZapCloud rolls fleet-wide upgrades out the same way (a
    canary first); a security fix may be applied outside your window
    (`upgrade.forced`).
  - **What happens:** a fresh base backup first; then, with 3 nodes,
    the standbys restart first, the primary moves by **switchover** (writes
    fail for a few seconds: retry them), then the old primary. A PgBouncer
    upgrade restarts the pooler's pods one at a time (open connections to a
    restarting pod drop). PostgreSQL's major never changes in place.
  - **Watch** `upgrade`: `state` (`scheduled`, `running`, `done`,
    `failed`), `detail`, `targets` (`[{component, from, to}]`),
    `next_window_at`, `steps` and `switchovers` (`[{from, to, seconds}]`).
  - **Your app:** connect through `pooler_endpoint` or retry failed
    transactions, and expect one short write gap per switchover.
- **Certificate renewals (PostgreSQL):** the k3s inside your database
  renews its certificates once a year, automatically. About 100 days before
  they expire, ZapCloud schedules an upgrade with the target
  `{"component": "k3s-restart", "to": "certificates"}` for your
  maintenance window: no version changes, k3s restarts on each node. With 1
  node the database keeps running and no write fails; with 3 nodes the
  standbys restart first, then one switchover (writes fail for about 20
  seconds: retry them), then the old primary. Start it earlier with
  `{"now": true}`. Your endpoints, password and `ca_certificate` (valid
  10 years) don't change.

### 4.10 Email (transactional, SES-style)

Send mail from your own domain (e.g. `no-reply@zapride.ca`, receipts,
password resets). ZapCloud DKIM-signs it, aligns SPF and DMARC, retries
deferrals, and handles bounces and spam complaints for you.

**Domains and the daily limit belong to the account (organization), not to
one project.** Verify a domain once, through any project of the
organization, and every project of it can send from it. Only the
organization's owners and admins add or delete domains (`403` otherwise; a
project editor can still send and re-check DNS). Suppressions and message
history stay per project.

| Method | Path | Body / notes |
|---|---|---|
| GET | `…/email/domains` | the organization's sending domains (`organization_id`; `project_id` is where it was added) |
| POST | `…/email/domains` | **organization owner/admin**; `{"domain":"example.com"}` → `201` with the DNS `records` to publish, `status: pending`; `409` if the organization already has it |
| GET | `…/email/domains/{domainId}` | poll until `status` is `verified` |
| POST | `…/email/domains/{domainId}/verify` | re-check DNS now (also restarts a `failed` domain) |
| DELETE | `…/email/domains/{domainId}` | **organization owner/admin**; `204`; sending from it stops in every project of the organization |
| POST | `…/email/messages` | send, see below → `202` with per-recipient status |
| GET | `…/email/messages?limit=50` | recent messages, newest first |
| GET | `…/email/messages/{messageId}` | per-recipient delivery status |
| GET | `…/email/suppressions` | addresses that hard-bounced or complained |
| DELETE | `…/email/suppressions/{email}` | allow an address again |
| GET | `…/email/quota` | `{organization_id, daily_limit, is_default, sent_last_24h}`: the organization's daily limit (recipients per rolling 24 h, shared by its projects) and its use |

**Domain setup (once, by hand).** Publish the four records from the
`records` array at your DNS provider. On Cloudflare set each one to **DNS
only**.

| purpose | type | name | value | needed for |
|---|---|---|---|---|
| `dkim` | TXT | `zcYYYYMM._domainkey.<domain>` | `v=DKIM1; k=rsa; p=…` | **required**: proves ownership; the domain verifies when this is visible |
| `mail_from_mx` | MX | `bounce.<domain>` | `10 mta.zapcloud.dev` | bounces come back to ZapCloud |
| `mail_from_spf` | TXT | `bounce.<domain>` | `v=spf1 include:_spf.zapcloud.dev -all` | SPF aligned with your domain |
| `dmarc` | TXT | `_dmarc.<domain>` | `v=DMARC1; p=none; adkim=r; aspf=r` | Gmail/Yahoo require a DMARC record; keep yours if you have one |

- Verification runs every minute for 72 hours (then `failed`; fix DNS and
  call `…/verify`). You can send as soon as DKIM verifies.
- Until the bounce MX + SPF verify, the envelope sender is ZapCloud's bounce
  domain. Mail still passes DMARC through DKIM alignment.
- A domain can be verified in only one account at a time.

Send body:

```json
{
  "from": "no-reply@zapride.ca",          // required, at a verified domain of the organization
  "from_name": "Zap Ride",                // optional display name
  "to": ["rider@example.com"],            // required, 1–50 addresses in to+cc+bcc
  "cc": [], "bcc": [],                    // optional
  "reply_to": "support@zapride.ca",       // optional
  "subject": "Your receipt",              // required
  "text": "Thanks for riding…",           // text and/or html is required
  "html": "<p>Thanks for riding…</p>"
}
```

Response (`202`):

```json
{"id":"…","from":"no-reply@zapride.ca","subject":"Your receipt","created_at":"…",
 "recipients":[{"email":"rider@example.com","status":"queued"}]}
```

- **Recipient status:** `queued` → `delivered`, or `deferred` (retrying,
  up to 14 h), `bounced`, `complained`, `failed` (gave up), or
  `suppressed` (skipped). `detail` holds the last SMTP response.
- **Suppressions:** a hard bounce (unknown mailbox or domain) or a spam
  complaint adds the address to the project's suppression list, and later
  sends to it are skipped. That protects your domain's reputation. Remove an
  entry once the address is fixed.
- **Daily limit:** recipients (not suppressed) per rolling 24 hours, counted
  across all projects of the organization: 5,000 by default, 100 until the
  organization has made a payment. At 90% the
  organization's owners and admins get an email; ask ZapCloud support to
  raise it. Check it with `GET …/email/quota`.
- **Errors:** `409` means the from domain isn't a verified domain of the
  organization, or the organization is suspended (unpaid balance, failed or
  disputed payment); `429` means the organization's daily limit is reached (retry
  once older messages pass 24 hours, or ask support for more); `400` means
  validation failed.
- **Content** is sent as-is. There's no templating: `{{ }}` is literal text.
  Keep messages under 10 MB.
- **Permissions:** sending needs **editor**; reading needs **viewer**.

### 4.11 Container registry

Private Docker/OCI images, one registry host per Region:
`cr.<region>.zapcloud.dev` (e.g. `cr.fsn1-de.zapcloud.dev`). A **registry** is a
namespace on it, and images are `<host>/<registry>/<image>:<tag>`.

| Method | Path | Body / notes |
|---|---|---|
| GET | `…/registries` | |
| POST | `…/registries` | `{"name": "shop", "region_id": "fsn1-de"}` → `201` `{id, name, host, endpoint: "<host>/shop", used_bytes, …}` (`used_bytes`: what its images hold, each layer once, counted every 5 minutes). Names: 3–32 chars `[a-z0-9-]`, **unique in the Region across all projects** (`409` if taken) |
| GET | `…/registries/{registryId}` | |
| GET | `…/registries/{registryId}/images` | `{"items": [{"name": "api", "image": "<host>/shop/api", "tags": [{"name": "v1", "digest": "sha256:…", "size_bytes": …}]}]}`, read from the registry itself |
| DELETE | `…/registries/{registryId}/images?repository=api&tag=v1` | deletes the image that tag points to (other tags of the same digest go with it) |
| DELETE | `…/registries/{registryId}` | only when it has no images (`409` otherwise) |
| GET | `…/registry-credentials` | robot logins, never with passwords |
| POST | `…/registry-credentials` | `{"name": "ci", "region_id": "fsn1-de", "access": "pull" \| "push"}` → `201` `{username: "zcr-…", password, host}`. **Password shown once.** Valid for every registry of the project in that Region |
| DELETE | `…/registry-credentials/{credentialId}` | revoke |

A project's images may take 5 GB in all until its organization's first payment
and 100 GB after it. Over that, a push is refused with the reason (`docker`
prints it after `denied:`); pulls always work. Delete images you don't need, or
ask support for more.

Logging in (`docker`, `podman`, `buildah`, `crane`, containerd all work):
- **With an API key:** any username, the key as the password:
  `echo "$ZAPCLOUD_API_KEY" | docker login cr.fsn1-de.zapcloud.dev -u zapcloud --password-stdin`.
  Pull needs the key's user to be a **viewer** of the project, push an **editor**.
- **With a registry credential** (for machines): its `username` and
  `password`. `pull` credentials can only pull; `push` ones pull and push.
- **Kubernetes:** clusters of the same project and Region pull without any
  secret (their nodes have a pull credential of their own, revoked with the
  cluster).

Not yet: garbage collection (deleting an image doesn't free its storage yet),
public images, vulnerability scanning, replication between Regions.

---

### 4.12 Billing (an organization's wallet, USD)

Billing belongs to an **organization** (every user has a personal one; `GET
/organizations`), not a project: all its projects draw from one wallet.
Owners and admins change it; members read it. Project-bound API keys can't
use these endpoints.

| Method | Path | Notes |
|---|---|---|
| GET | `/organizations/{orgId}/billing` | `BillingAccount{mode: prepaid\|autopay, status: active\|payment_retry\|grace\|suspended, status_reason?, grace_until?, balance_cents, held_cents, available_cents, unlimited, alert_threshold_cents, month_to_date_cents, month_to_date_gross_cents, burn_monthly_cents, burn_monthly_gross_cents, autopay_threshold_cents, min_balance_days, payment_methods: [{id, brand, last4, exp_month, exp_year, is_default}], discounts: [{code, percent, until}], promotions: [{rule_id, name, description, min_payment_cents, bonus_cents, match_percent}], role}`. `unlimited`: Auto-Pay with a working card. The `_gross_` amounts are before discounts |
| PATCH | `/organizations/{orgId}/billing` | `{alert_threshold_cents?, mode?: "prepaid"\|"autopay"}` (Auto-Pay needs a saved card: 409 otherwise). An email goes to owners and admins when the available balance falls below the threshold (default $10.00) |
| POST | `/organizations/{orgId}/billing/top-ups` | `{amount_cents: 500..1000000, return_url?: "/billing"}` → 201 `{url, session_id}`: send the user's browser to `url` (Stripe Checkout). Tax is added on top; the wallet gets `amount_cents` once Stripe confirms (a webhook, seconds later), plus any promotion |
| POST | `/organizations/{orgId}/billing/payment-methods/setup` | `{return_url?}` → 201 `{url, session_id}`: Stripe Checkout that saves a card (the first becomes the default). ZapCloud never sees card numbers |
| POST | `/organizations/{orgId}/billing/payment-methods/{id}/default` | the card Auto-Pay charges (an account whose card had failed is charged at once) |
| DELETE | `/organizations/{orgId}/billing/payment-methods/{id}` | 409 if it's Auto-Pay's only card |
| POST | `/organizations/{orgId}/billing/promo-codes` | `{code}` (case-insensitive) → the account. A credit voucher adds to the wallet; a discount takes `percent` off usage until its date. Once per organization; 409 with why (expired, used up, already redeemed), 404 unknown |
| GET | `/organizations/{orgId}/billing/transactions?limit=` | `{items: [{kind: topup\|autopay_charge\|bonus\|promo_credit\|usage\|adjustment, amount_cents (+ credit, - spent), tax_cents?, description, reference, created_at, updated_at}]}`, newest first; a month's `usage` row grows until the month ends |
| GET | `/organizations/{orgId}/billing/usage?month=YYYY-MM` | `{lines: [{project_id, resource_type, resource_id, resource_name, sku, quantity, hours, gross_cents, discount_cents, net_cents, unit_monthly_cents, unit_monthly_micros}], gross_cents, discount_cents, net_cents, computed_at}` (default this month, to date). `hours`: started hours billed; an `email` line (`quantity` = recipients, `hours` 0) bills those past the free allowance. Amounts are rounded down to the cent |

How usage is billed:
- **By the started hour.** Each hour of a resource, counted from its start,
  costs its monthly price / 720 (in microdollars, rounded down: $8.00 a month
  is $0.011111 an hour); a partial hour is a full one (10 minutes = 1 hour), a
  resize inside an hour is not a second hour, and a resource never costs more
  than its monthly price in a month.
- **Object storage** is billed per GB stored (rounded up, measured hourly) at
  the Region's `object_storage_gb_micros` ($0.0075 a GB a month), with no
  transfer or request fees; the bucket's tier is only its size cap.
- **A deleted PostgreSQL database's backups**, kept 7 days for a restore,
  are billed by what they hold (measured after the deletion, rounded up to
  the GB) at the same object storage rate.
- **Email**: 3,000 recipients a month free per organization, then $0.05 per
  1,000 (`/public/catalog` `email`). Platform mail is free.
- Free: IPv6, private networks, firewall rules, the container registry (4.11 has its size), a
  cluster's control plane, a running database's backups, and traffic.
- Money is integer microdollars inside; balances and amounts are shown
  rounded down to the cent ($9.988889 is $9.98).

How money works:
- **Prepaid** (the default): creating or growing anything (a VM, a volume, an
  IPv4, a managed instance, a cluster, a rescale) needs the
  available balance to cover `min_balance_days` (7) of everything running
  plus the new resource, plus a hold for a managed database's backups kept
  7 days after its deletion. Otherwise **409** `"prepaid balance too low:
  this needs $X USD available …"`: top up, then retry. Discounts lower it.
- **Auto-Pay**: the default card is charged on the 1st for last month, and at
  once when unpaid usage reaches `autopay_threshold_cents` ($1,000); credit
  (top-ups, bonuses) is used first. A refused card is retried after 1, 3 and
  5 days (`status: payment_retry`).
- **Can't pay** (balance below $0, or the card gave up): `status: grace` (creates
  refused, 409), then after 72 h `suspended`: every server of the
  organization's projects (managed and cluster nodes included) is stopped and
  can't be started (409). Nothing is deleted; disks and addresses keep
  accruing. A top-up or a working card makes it `active` and starts what
  the suspension stopped.

### 4.13 Metrics

`GET …/{servers|buckets|managed-services|kubernetes-clusters}/{id}/metrics?range=1h|6h|24h|7d`
→ `{resource_type, resource_id, range, step_seconds, panels: [{id, title,
unit, description, max?, series: [{name, points: [[unix_seconds, value], …]}]}]}`.

- Units: `percent`, `bytes`, `bytes_per_second`, `per_second`, `count`, `seconds`.
  `max` is a fixed limit worth drawing (a VM's memory size).
- Steps: 1 min (1h), 5 min (6h), 15 min (24h), 1 h (7d). Values update
  every minute; a new resource's rates show after about two minutes.
- Panels (by `id`): VM `cpu`, `memory`, `disk_throughput`, `disk_iops`,
  `network`; bucket `size`, `objects`, `requests` (by method); PostgreSQL
  `disk_used` (per node, % of the fixed-size disk: **watch this one**),
  `connections` (open and `max`), `replication_lag` and
  `replication_lag_bytes` (per standby), `wal_archiving` (seconds since the
  last WAL archived), `wal_failures`, `backup_age`, `database_size`; Redis
  `memory`, `clients`, `commands`, `hit_ratio`, `replica_lag`; OpenSearch
  `disk_used`, `health` (0 green, 1 yellow, 2 red), `heap`, `docs`,
  `operations`; Kafka `disk_used`, `messages`, `consumer_lag` (per group),
  `partitions` (missing a copy, without a leader), `topics`; Kubernetes `nodes` (by readiness), `pods` (by phase). Managed
  databases and clusters add `node_cpu`, `node_memory`, `node_disk_io`,
  `node_network` (one series per node VM).
- Read permission on the resource is enough (viewer). A series with no
  points yet is "no data", not zero.

### 4.14 Support (contact ZapCloud's support team)

A ticket belongs to a **project** (`project_id`: any member of it, viewers
included, may open, read, reply, close and reopen) or to an **organization**
itself (`organization_id`, no project: billing and account matters, for the
organization's owners and admins). The same requests show in the console
(project → Support, Account → Support). Replies are also emailed to whoever
opened the ticket. Send-email-only keys can't use these endpoints.

| Method | Path | Notes |
|---|---|---|
| GET | `/support/tickets?project_id=\|organization_id=&status=` | `{items: [SupportTicket]}` of one project, or the organization's own (no project); newest activity first. `status`: `open` (waiting on support), `waiting_customer` (support replied), `closed` |
| POST | `/support/tickets` | `{project_id \| organization_id, category: technical\|billing\|account\|limit, product?: vm\|kubernetes\|postgresql\|redis\|opensearch\|kafka\|bucket\|network\|email\|registry\|other, resource_type?, resource_id?, resource_name?, impact: question\|impaired\|down, subject (3-200), body (≤ 20,000), attachment_ids? (≤ 5), limit_name?, limit_value?}` → 201 `SupportTicket{id, number, status, priority, …}`. `limit` needs `limit_name` and `limit_value` (the value you need). `impact: down` means production is down: use it only then |
| GET | `/support/tickets/{ticketId}` | the ticket and `messages: [{author_kind: customer\|staff\|system, author_name, body, created_at, attachments: [{id, filename, content_type, size_bytes}]}]`, oldest first |
| POST | `/support/tickets/{ticketId}/messages` | `{body, attachment_ids?}`: a reply (waiting on support again; reopens a closed ticket) |
| POST | `/support/tickets/{ticketId}/close` | closes it (`closed_by: customer`); support can close it too, and a ticket waiting on you for 7 days closes itself (a reminder comes on day 5) |
| POST | `/support/tickets/{ticketId}/reopen` | back to `open` |
| POST | `/support/uploads?filename=&content_type=` | the file is the raw body (`Content-Type: application/octet-stream`, at most **10 MB**) → 201 `{id, filename, content_type, size_bytes}`. Put the id in `attachment_ids` of the ticket or reply within a day; one message uses a file once |
| GET | `/support/tickets/{ticketId}/attachments/{attachmentId}` | the file, as a download (`Content-Disposition: attachment`) |

When to open one: a platform-side failure you can't fix (a create that ends
`failed` with a message that isn't about your input, a Region-wide outage),
a limit you need raised, billing questions. Put the `request_id` (`zc-…`) of
a failed call in the body. Don't open tickets for errors your request
caused (4xx with a clear message): fix the request.

### 4.15 Investor memo request (zapride.ca/investors)

The form on zapride.ca/investors. **No sign-in**, and called from the
browser: CORS answers only `https://zapride.ca` and `https://www.zapride.ca`
(echoed in `Access-Control-Allow-Origin` with `Vary: Origin`; methods
`POST, OPTIONS`, headers `Content-Type, Accept`, max age 600, no
credentials); any other origin gets no CORS headers.

| Method | Path | Notes |
|---|---|---|
| POST | `/public/investor-inquiries` | `{full_name (2-120, trimmed), work_email (≤ 254), profile_url (https://, ≤ 300: LinkedIn or the fund's site), investor_type: angel\|venture_capital\|strategic_partner, ticket_size: 10k_25k\|25k_100k\|100k_plus, accredited_investor: true, website: "" (honeypot), source: "zapride.ca/investors"}` with `Content-Type: application/json` → **202** `{id: "inq_…", status: "received"}` once stored. Unknown fields or a body over 8 KB → 400. A 400 is `{code: "invalid_request", error, request_id}` where `error` is a sentence for the person (show it as-is, e.g. "Enter a valid work email."). 429 `rate_limited`: more than 5 requests an IP an hour or 3 an email a day. 5xx: show a generic "try again". A non-empty `website` gets the same 202 and nothing happens. The same `work_email` again within 30 days returns the same `id` and resends the same mail and code |
| GET | `/public/investor-docs/{token}/{document}` | The links in the mail (`document`: `memo` or `deck`), valid 14 days: a 302 to a 5-minute signed URL of the PDF; 404 once expired |

After the 202, from a queue with retries (the call never waits on mail):
the investor gets the Investor Memo and Pitch Deck links and a one-time
**$50 USD sandbox credit code** (`INV-…`, 90 days, one organization, not
convertible to cash), redeemed under Billing → Promo codes
(`POST /organizations/{orgId}/billing/promo-codes`). While an organization
on that credit has no payment method, creates and rescales are refused
(409) beyond **4 nodes** (VMs, Kubernetes and database nodes together) or
**4 GB RAM per node**; adding a payment method lifts it. The founder gets
every submitted field. At most a set number of codes go out a day; past it
the memo still goes out, without a code. While the documents are being
updated, the mail has no links and says they will follow.

## 5. Recipes

Shell snippets use `curl` and `jq`. Port them to your language as needed.
Common setup:

```bash
set -euo pipefail
H=(-H "Authorization: Bearer $ZAPCLOUD_API_KEY" -H "Content-Type: application/json")
API="$ZAPCLOUD_URL/api/v1"
P="${ZAPCLOUD_PROJECT_ID:-$(curl -sf "${H[@]}" "$API/projects" | jq -r '.items[0].id')}"
REGION="${ZAPCLOUD_REGION:-$(curl -sf "${H[@]}" "$API/regions" | jq -r '.items[0].slug')}"

# wait_for <url> <status>: poll until .status == wanted (fails on "failed"/"error")
wait_for() {
  for _ in $(seq 1 360); do
    s=$(curl -sf "${H[@]}" "$1" | jq -r .status)
    [[ $s == "$2" ]] && return 0
    [[ $s == failed || $s == error ]] && { curl -sf "${H[@]}" "$1" | jq -r .status_message >&2; return 1; }
    sleep 5
  done
  echo "timeout waiting for $1" >&2; return 1
}
```

### 5.1 Run a container on a plain VM

```bash
# 1. SSH key (idempotent by name)
SK=$(curl -sf "${H[@]}" "$API/projects/$P/ssh-keys" | jq -r '.items[] | select(.name=="deploy") | .id')
[[ -n $SK ]] || SK=$(curl -sf "${H[@]}" "$API/projects/$P/ssh-keys" \
  -d "$(jq -n --arg k "$(cat ~/.ssh/id_ed25519.pub)" '{name:"deploy", public_key:$k}')" | jq -r .id)

# 2. Server with Docker + your container started by cloud-init, on the newest Ubuntu the Region offers
IMG=$(curl -sf "${H[@]}" "$API/regions/$REGION/images" | jq -r '[.items[] | select(.os_family=="ubuntu") | .id] | max')
USER_DATA=$(cat <<'EOF'
#cloud-config
package_update: true
packages: [docker.io]
runcmd:
  - systemctl enable --now docker
  - docker run -d --restart unless-stopped -p 80:8080 --name app ghcr.io/zapride/api:latest
EOF
)
S=$(curl -sf "${H[@]}" "$API/projects/$P/servers" -d "$(jq -n --arg r "$REGION" --arg sk "$SK" --arg ud "$USER_DATA" \
  --arg img "$IMG" '{name:"api-1", region_id:$r, size_id:"eco-cpu-2c2g", image_id:$img, ssh_key_ids:[$sk], user_data:$ud}')" | jq -r .id)
wait_for "$API/projects/$P/servers/$S" active

# 3. Open port 80 (applies to all project servers in the Region; create once)
curl -sf "${H[@]}" "$API/projects/$P/firewall-rules" \
  -d "{\"region_id\":\"$REGION\",\"direction\":\"ingress\",\"protocol\":\"tcp\",\"port_from\":80,\"port_to\":80,\"remote_cidr\":\"0.0.0.0/0\",\"description\":\"HTTP\"}"

curl -sf "${H[@]}" "$API/projects/$P/servers/$S" | jq -r .public_ip
```

To update the app later, SSH in (`ssh ubuntu@<public_ip>`) and restart the
container, or replace the server. ZapCloud has no "update the container" API
for VMs.

### 5.2 Deploy containers to Managed Kubernetes

**For an app with a Dockerfile, use the `zap` CLI first**: it does all of this
section by itself (cluster, registry, build without local Docker, HTTPS,
release command, health check, switching with no failed requests, rollback)
and reads a `fly.toml`. Guide: https://zapcloud.dev/docs/apps

```bash
curl -fsSL https://zapcloud.dev/install.sh | sh     # Windows: irm https://zapcloud.dev/install.ps1 | iex
export ZAPCLOUD_API_KEY=zc_...                      # a project key, as everywhere
zap launch --yes --name shop --pg                   # once; creates a cluster and a database, which cost money: ask first
zap deploy                                          # every new version; --image REF releases a ready image
zap status; zap logs -n 50; zap rollback
printf %s "$VALUE" | zap secrets set NAME           # a value from stdin, not from the command line
zap pg attach shop-db; zap redis create             # DATABASE_URL, REDIS_URL; one PostgreSQL server can serve several apps
SOURCE_DATABASE_URL=postgres://... zap pg import --yes   # REPLACES the app's tables with another database's: ask first
```

By hand:

Flow: **ensure cluster → get kubeconfig → keep it secret → `kubectl apply`**.

```bash
# 1. Ensure the cluster exists (find by name, create if missing)
C=$(curl -sf "${H[@]}" "$API/projects/$P/kubernetes-clusters" | jq -r '.items[] | select(.name=="apps") | .id')
[[ -n $C ]] || C=$(curl -sf "${H[@]}" "$API/projects/$P/kubernetes-clusters" \
  -d "{\"name\":\"apps\",\"region_id\":\"$REGION\",\"node_count\":3,\"node_size_id\":\"eco-cpu-8c8g\"}" | jq -r .id)
wait_for "$API/projects/$P/kubernetes-clusters/$C" ready     # 1–3 min on first creation

# 2. Fetch the kubeconfig into a private temp file, use it, delete it
KCFG=$(mktemp); chmod 600 "$KCFG"; trap 'rm -f "$KCFG"' EXIT
curl -sf "${H[@]}" "$API/projects/$P/kubernetes-clusters/$C/kubeconfig" | jq -r .kubeconfig > "$KCFG"

# 3. Deploy
kubectl --kubeconfig "$KCFG" apply -f k8s/
kubectl --kubeconfig "$KCFG" rollout status deploy/api
```

**Exposing HTTP(S) apps.** Do this once:
1. Create the cluster with `"public_http": true`. For one made without it,
   add firewall rules for TCP 80 and 443 in its Region (see 5.1, step 3).
2. Point your DNS (e.g. `api.zapride.ca`) at the host part of the cluster's
   `api_endpoint`.
3. Create a standard `Ingress`. k3s's Traefik serves it on ports 80 and 443.
4. For TLS, install cert-manager in the cluster, or proxy through Cloudflare.

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: { name: api }
spec:
  rules:
    - host: api.zapride.ca
      http:
        paths:
          - path: /
            pathType: Prefix
            backend: { service: { name: api, port: { number: 80 } } }
```

**Private images.** Images in the project's ZapCloud registry (same Region)
need nothing: the nodes are logged in already (recipe 5.8). For another
registry, create a pull secret once:

```bash
kubectl --kubeconfig "$KCFG" create secret docker-registry ghcr \
  --docker-server=ghcr.io --docker-username=<user> --docker-password=<token>
```

Then reference it with `imagePullSecrets: [{name: ghcr}]`.

**State.** Keep state out of the cluster where you can:
- files go to a ZapCloud bucket (5.3);
- search goes to Managed OpenSearch (5.4);
- relational data goes to Managed PostgreSQL (5.5);
- caches, sessions and queues go to Managed Redis (5.6).

In-cluster PersistentVolumes live on a single node's disk (local-path), so
they are not replicated.

### 5.3 Use a bucket from your app

```bash
B=$(curl -sf "${H[@]}" "$API/projects/$P/buckets" -d "{\"name\":\"zapride-uploads\",\"region_id\":\"$REGION\"}")
BID=$(jq -r .id <<<"$B"); S3_BUCKET=$(jq -r .backend_name <<<"$B")
curl -sf "${H[@]}" -X POST "$API/projects/$P/buckets/$BID/credentials"
# → {"bucket_id":"…","endpoint_url":"https://s3.fsn1-de.zapcloud.dev","access_key_id":"GK…","secret_access_key":"…"}  (store the secret now: shown once; sign with region us-east-1)
```

App config (AWS SDK style):

```text
endpoint = <endpoint_url>
region = us-east-1
force_path_style = true
bucket = <backend_name>
credentials = the access key id and secret key above
```

### 5.4 Use Managed OpenSearch

```bash
O=$(curl -sf "${H[@]}" "$API/projects/$P/managed-services" \
  -d "{\"engine\":\"opensearch\",\"name\":\"search\",\"region_id\":\"$REGION\",\"flavor_id\":\"eco-cpu-8c8g\",\"node_count\":1,\"allowed_cidr\":\"<your app's public IP>/32\"}" | jq -r .id)
wait_for "$API/projects/$P/managed-services/$O" ready
CR=$(curl -sf "${H[@]}" "$API/projects/$P/managed-services/$O/credentials")
jq -r .ca_certificate <<<"$CR" > opensearch-ca.pem
curl --cacert opensearch-ca.pem -u "admin:$(jq -r .password <<<"$CR")" "$(jq -r .endpoint <<<"$CR")/_cluster/health"
```

If your app runs in a ZapCloud Kubernetes cluster in the same Region, allow
the cluster: `allowed_network_id` = the id of the network whose `used_by` is
`"Kubernetes cluster <name>"` (`GET …/networks`). It covers the pods on every
node. Allowing only the cluster's public IP covers node 0 alone: pods on the
other nodes come from another address.

**Snapshots to your own bucket.** The nodes have `repository-s3`, pointed at
the Region's object storage; give them a key of a bucket in the same Region,
then snapshot and restore with OpenSearch's own API:

```bash
B=$(curl -sf "${H[@]}" "$API/projects/$P/buckets" -d "{\"name\":\"search-snapshots\",\"region_id\":\"$REGION\"}")
K=$(curl -sf "${H[@]}" -X POST "$API/projects/$P/buckets/$(jq -r .id <<<"$B")/credentials")   # the secret is shown once
curl -sf "${H[@]}" -X PUT "$API/projects/$P/managed-services/$O/snapshot-credentials" \
  -d "$(jq -c '{access_key_id, secret_access_key}' <<<"$K")"
wait_for "$API/projects/$P/managed-services/$O/snapshot-credentials" applied   # failed: see .message
OS() { curl -sf --cacert opensearch-ca.pem -u "admin:$(jq -r .password <<<"$CR")" -H 'Content-Type: application/json' "$@"; }
E=$(jq -r .endpoint <<<"$CR")
# settings.bucket is the bucket's backend_name (from the bucket), not its short name
OS -X PUT "$E/_snapshot/backups" -d "{\"type\":\"s3\",\"settings\":{\"bucket\":\"$(jq -r .backend_name <<<"$B")\",\"base_path\":\"search\"}}"
OS -X PUT "$E/_snapshot/backups/nightly-1?wait_for_completion=true"
OS -X POST "$E/_snapshot/backups/nightly-1/_restore" -d '{"indices":"products","rename_pattern":"(.+)","rename_replacement":"restored-$1"}'
```

Snapshots are billed as object storage in your bucket. To rotate the key, mint
a new pair and `PUT` again; `DELETE …/snapshot-credentials` removes it from
every node. Clusters created before 2026-11-29 can't take keys this way.

### 5.5 Use Managed PostgreSQL

```bash
D=$(curl -sf "${H[@]}" "$API/projects/$P/managed-services" \
  -d "{\"engine\":\"postgresql\",\"name\":\"orders\",\"region_id\":\"$REGION\",\"flavor_id\":\"eco-standard-8c16g\",\"node_count\":3,\"version\":\"18\",\"allowed_cidr\":\"<your app's public IP>/32\"}" | jq -r .id)
wait_for "$API/projects/$P/managed-services/$D" ready
CR=$(curl -sf "${H[@]}" "$API/projects/$P/managed-services/$D/credentials")
jq -r .ca_certificate <<<"$CR" > orders-ca.pem
psql "$(jq -r .uri <<<"$CR")&sslrootcert=orders-ca.pem" -c 'select version()'
```

The CA path goes inside the URI (`&sslrootcert=`), so the same command works
in bash, zsh and PowerShell. No `psql` installed? Use Docker:
`docker run --rm -v "$PWD:/w" -w /w postgres:18-alpine psql '<uri>&sslrootcert=orders-ca.pem' -c 'select 1'`
(`${PWD}` in PowerShell).

App config: `DATABASE_URL=<uri>` plus the CA file, e.g.
`<uri>&sslrootcert=/run/secrets/orders-ca.pem` for libpq-based drivers,
`ssl: { ca }` for node-postgres, `Root Certificate=…;SSL Mode=VerifyFull`
for Npgsql. Create more databases and roles with `zcadmin`
(`CREATE DATABASE …`, `CREATE ROLE … LOGIN PASSWORD …`).

Restore to a moment (e.g. before a bad migration) into a new database, then
point the app at it once you've checked it:

```bash
curl -sf "${H[@]}" "$API/projects/$P/managed-services/$D/backups" | jq '{earliest_restore_time, latest_restore_time}'
R=$(curl -sf "${H[@]}" "$API/projects/$P/managed-services" \
  -d "{\"engine\":\"postgresql\",\"name\":\"orders-restored\",\"region_id\":\"$REGION\",\"flavor_id\":\"eco-standard-8c16g\",\"node_count\":3,\"restore_from\":{\"instance_id\":\"$D\",\"target_time\":\"2026-11-11T09:30:00Z\"}}" | jq -r .id)
wait_for "$API/projects/$P/managed-services/$R" ready   # minutes; longer for big databases
```

A target outside the window is refused with `400` and the window in the
message. The restored database has its own credentials (`…/$R/credentials`).

### 5.6 Use Managed Redis

```bash
R=$(curl -sf "${H[@]}" "$API/projects/$P/managed-services" \
  -d "{\"engine\":\"redis\",\"name\":\"cache\",\"region_id\":\"$REGION\",\"flavor_id\":\"eco-cpu-8c8g\",\"node_count\":3,\"allowed_cidr\":\"<your app's public IP>/32\"}" | jq -r .id)
wait_for "$API/projects/$P/managed-services/$R" ready
CR=$(curl -sf "${H[@]}" "$API/projects/$P/managed-services/$R/credentials")
jq -r .ca_certificate <<<"$CR" > cache-ca.pem
redis-cli --tls --cacert cache-ca.pem -u "$(jq -r .uri <<<"$CR")" PING
```

App config: `REDIS_URL=<uri>` (`rediss://`, so TLS is on) plus the CA
file. Data is persisted (AOF, fsync every second) and memory is capped at
~70% of the node's RAM with `noeviction`: writes fail with an OOM error
when full rather than silently dropping keys, so set TTLs on cache entries.
After a failover, reconnect and retry; most clients do this automatically.

### 5.6b Use Managed Kafka

```bash
K=$(curl -sf "${H[@]}" "$API/projects/$P/managed-services" \
  -d "{\"engine\":\"kafka\",\"name\":\"events\",\"region_id\":\"$REGION\",\"flavor_id\":\"eco-cpu-8c8g\",\"node_count\":3,\"allowed_cidr\":\"<your app's public IP>/32\"}" | jq -r .id)
wait_for "$API/projects/$P/managed-services/$K" ready
CR=$(curl -sf "${H[@]}" "$API/projects/$P/managed-services/$K/credentials")
jq -r .ca_certificate <<<"$CR" > events-ca.pem
kcat -L -b "$(jq -r .endpoint <<<"$CR")" -X security.protocol=SASL_SSL -X sasl.mechanisms=SCRAM-SHA-512 \
  -X sasl.username="$(jq -r .username <<<"$CR")" -X sasl.password="$(jq -r .password <<<"$CR")" -X ssl.ca.location=events-ca.pem
```

Python (`confluent-kafka`): `{"bootstrap.servers": endpoint,
"security.protocol": "SASL_SSL", "sasl.mechanisms": "SCRAM-SHA-512",
"sasl.username": "app", "sasl.password": ..., "ssl.ca.location":
"events-ca.pem"}`. Java: `ssl.truststore.type=PEM`,
`ssl.truststore.location=events-ca.pem` and
`sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule
required username="app" password="...";`.

### 5.7 Send transactional email

```bash
# One-time, by an organization owner or admin (a person in the console, or
# their full key): add the domain and publish the records it returns. Every
# project of the account can then send from it.
D=$(curl -sf "${H[@]}" "$API/projects/$P/email/domains" -d '{"domain":"zapride.ca"}')
jq -r '.records[] | "\(.type)\t\(.name)\t\(if .priority then "\(.priority) " else "" end)\(.value)"' <<<"$D"
# … add them at the DNS provider, then wait for verified:
wait_for "$API/projects/$P/email/domains/$(jq -r .id <<<"$D")" verified

# Every send: the app needs only a send-email-only key (scope email_send).
M=$(curl -sf "${H[@]}" "$API/projects/$P/email/messages" -d '{
  "from":"no-reply@zapride.ca","from_name":"Zap Ride","to":["rider@example.com"],
  "subject":"Your receipt","text":"Thanks for riding.","html":"<p>Thanks for riding.</p>"}')
curl -sf "${H[@]}" "$API/projects/$P/email/messages/$(jq -r .id <<<"$M")" | jq '.recipients'
```

Treat a send as fire-and-forget. Check status later only if you need it, for
example to flag an account whose address bounced.

### 5.8 Build in CI, push to the registry, run on Kubernetes

```bash
# One-time: the registry and a push login for CI (store the password as a CI secret).
REG=$(curl -sf "${H[@]}" "$API/projects/$P/registries" | jq -c '.items[] | select(.name=="shop")')
[[ -n $REG ]] || REG=$(curl -sf "${H[@]}" "$API/projects/$P/registries" -d "{\"name\":\"shop\",\"region_id\":\"$REGION\"}")
ENDPOINT=$(jq -r .endpoint <<<"$REG"); HOST=$(jq -r .host <<<"$REG")
curl -sf "${H[@]}" "$API/projects/$P/registry-credentials" -d "{\"name\":\"ci\",\"region_id\":\"$REGION\",\"access\":\"push\"}"
# -> {"username":"zcr-…","password":"zcrp_…",…}   (shown once)

# Every CI run:
echo "$REGISTRY_PASSWORD" | docker login "$HOST" -u "$REGISTRY_USERNAME" --password-stdin
docker build -t "$ENDPOINT/api:$GIT_SHA" .
docker push "$ENDPOINT/api:$GIT_SHA"
kubectl --kubeconfig "$KCFG" set image deploy/api api="$ENDPOINT/api:$GIT_SHA"   # no imagePullSecret needed
kubectl --kubeconfig "$KCFG" rollout status deploy/api
```

Tag images with the commit SHA rather than reusing `latest`: rollbacks are
then `set image` to an older tag, and `kubectl` sees every deploy as a change.

---

## 6. Handling secrets

| Secret | Where it lives | Guidance |
|---|---|---|
| `ZAPCLOUD_API_KEY` | `.env` / your secret store | The root secret. Everything else can be re-fetched with it. Use a project-scoped key from a user with the **editor** role, so it can't delete the project. A service that only sends mail gets its own `email_send` key instead. Rotate by creating a new key, deploying it, then revoking the old one. |
| Kubeconfig | **Don't persist it** (preferred) | Fetch it at deploy time (`GET …/kubeconfig`), keep it in memory or a `0600` temp file, delete it afterwards. It's always re-fetchable, so a cached copy only adds risk. |
| Kubeconfig (if you must cache) | Encrypted at rest | On Windows use DPAPI. On Linux/containers use your platform's secret store or ASP.NET Data Protection; DPAPI doesn't exist there. If the cached copy stops authenticating, fetch it again. |
| Bucket secret key | Your secret store | Shown once. If lost, mint a new pair (`POST …/credentials`). |
| Managed-service password, `uri` + CA (OpenSearch, PostgreSQL, Redis, Kafka) | Your secret store, or fetch at startup | Re-fetchable at any time with the API key. |

DPAPI example (.NET, Windows only):

```csharp
using System.Security.Cryptography;
using System.Text;

static readonly byte[] Entropy = Encoding.UTF8.GetBytes("zapcloud-kubeconfig-v1");

// store
byte[] blob = ProtectedData.Protect(Encoding.UTF8.GetBytes(kubeconfigYaml), Entropy,
                                    DataProtectionScope.CurrentUser); // LocalMachine for a service account shared by processes
File.WriteAllBytes(path, blob);

// load
string yaml = Encoding.UTF8.GetString(
    ProtectedData.Unprotect(File.ReadAllBytes(path), Entropy, DataProtectionScope.CurrentUser));
```

PowerShell equivalent:

```powershell
Add-Type -AssemblyName System.Security
[Security.Cryptography.ProtectedData]::Protect($bytes, $null, 'CurrentUser')
```

---

## 7. What to automate vs. do by hand

| Task | Recommendation |
|---|---|
| Create project, invite people, create the API key | **By hand** in the console (one-time; the key is shown once). |
| Create long-lived infrastructure (Kubernetes cluster, managed OpenSearch/PostgreSQL/Redis/Kafka, buckets, floating IPs) | **By hand, or a one-off "provision" script a human runs.** It costs money and takes minutes. Don't create it on app startup or on every CI run. If you script it, use *find by name, create if missing* so re-runs are safe. |
| Deploy/update containers (`kubectl apply`) | **Automate** (CI/CD), fetching the kubeconfig on each run. |
| Create/delete short-lived VMs (jobs, test environments) | **Automate** freely. Always delete what you create, e.g. in a `finally` block. |
| Firewall rules, DNS records, TLS setup (cert-manager / Cloudflare) | **By hand**, once per environment. A rule without `server_id` affects every server in the Region. |
| Email sending domain + its DNS records | **By hand**, once per domain. |
| Sending email | **Automate** (it's an API call per message). |
| Delete clusters, managed services, buckets | **By hand only.** Deletion is irreversible and has no undo or snapshot. |
| Rotate the API key | By hand, on a schedule. |

---

## 8. Limits and not-yet-supported (v1)

- Load balancers are TCP only (no TLS termination or HTTP routing; use
  Traefik on Kubernetes for that), and there is no autoscaling.
- Container registry: no garbage collection (deleted images keep their
  storage), public images, scanning or replication yet.
- Kubernetes: no version upgrades after creation (node count and size
  change by rescale). Storage is node-local only.
- OpenSearch: no automatic backups (take your own snapshots: 5.4) or
  Dashboards; its node count is fixed (its flavor can change).
- PostgreSQL / Redis: no major version upgrades in place; Redis keeps its
  node count (its flavor can change). Redis has
  no backups yet. PostgreSQL backups are kept 7 days in the same Region (not
  off-site yet). No pooled read-only endpoint.
- Managed databases: metrics only, no alerts to you yet. Databases created
  before a feature existed don't get it: before 2026-11-12 no load-balanced
  endpoint, backups, 5433 or 6432; before 2026-11-13 no disk usage or
  versions in their metrics and Settings.
- A server's own rules don't replace those of a load balancer it is behind.
- Object storage: HTTPS where the Region has a TLS name
  (`https://s3.fsn1-de.zapcloud.dev`, path-style), else plain HTTP; use the
  bucket's `endpoint_url`. Presigned uploads are one PUT (5 GiB at most).
- No quotas API. One public IPv4 per server, and few per Region (`fsn1-de`
  has 4 in all): a full pool answers `429`. Snapshots are whole-disk images
  (not incremental), 50 per project; no snapshots of volumes.
- VM console: VNC only (no text console yet), a US keyboard layout for Paste
  text; VMs created before 2026-11-13 can't use Reset password.
- No webhooks or events: poll for status (email delivery status included).
- Email: no inbound mail, templates, attachments API, open/click tracking,
  dedicated IPs or per-message webhooks yet. The daily limit is per
  organization (default 5,000 recipients per 24 hours, 100 before its first
  payment; support raises it).
- Resources never move between Regions.

---

## 9. Quick reference

```text
GET    /api/v1/me
GET    /api/v1/projects       POST (user)        GET /api/v1/projects/{p}   PATCH|DELETE (user)
GET    /api/v1/projects/{p}/activity?limit=
GET    /api/v1/projects/{p}/members              POST, DELETE …/{userId} (user)
GET    /api/v1/api-keys       POST, DELETE …/{id} (user)
GET    /api/v1/organizations  (user)
GET    /api/v1/public/catalog  GET /api/v1/public/uptime  GET /api/v1/public/openapi.json  (no sign-in)
POST   /api/v1/public/investor-inquiries   GET /api/v1/public/investor-docs/{token}/{memo|deck}  (no sign-in; zapride.ca/investors)
GET|PATCH /api/v1/organizations/{o}/billing   POST …/top-ups   POST …/payment-methods/setup   POST …/payment-methods/{id}/default   DELETE …/payment-methods/{id}   POST …/promo-codes   GET …/transactions   GET …/usage?month=   (user)
GET    /api/v1/regions
GET    /api/v1/regions/{r}/sizes
GET    /api/v1/regions/{r}/images
GET    /api/v1/managed-services/flavors?engine=opensearch|postgresql|redis|kafka&region_id={r}

GET|POST          /api/v1/projects/{p}/ssh-keys                 DELETE …/{id}
GET|POST          /api/v1/projects/{p}/servers                  GET|DELETE …/{id}   POST …/{id}/actions   POST …/{id}/password   POST …/{id}/console (+ GET …/console/ws)   GET …/{id}/firewall
GET|POST          /api/v1/projects/{p}/volumes                  DELETE …/{id}       POST …/{id}/attach  POST …/{id}/detach
GET|POST          /api/v1/projects/{p}/networks                 DELETE …/{id}
GET|POST          /api/v1/projects/{p}/floating-ips             DELETE …/{id}       POST …/{id}/associate
GET|POST          /api/v1/projects/{p}/firewall-rules           DELETE …/{id}
GET|POST          /api/v1/projects/{p}/buckets                  GET|DELETE …/{id}   POST …/{id}/credentials   GET|DELETE …/{id}/objects   GET …/{id}/object   POST …/{id}/presigned-urls
GET|POST          /api/v1/projects/{p}/kubernetes-clusters      GET|DELETE …/{id}   GET  …/{id}/kubeconfig
GET|POST          /api/v1/projects/{p}/managed-services         GET|PATCH|DELETE …/{id}   GET  …/{id}/credentials   GET …/{id}/backups
GET|POST          /api/v1/projects/{p}/email/domains            GET|DELETE …/{id}   POST …/{id}/verify
GET|POST          /api/v1/projects/{p}/email/messages           GET  …/{id}
GET               /api/v1/projects/{p}/email/suppressions       DELETE …/{email}
GET               /api/v1/projects/{p}/email/quota
GET|POST          /api/v1/projects/{p}/registries               GET|DELETE …/{id}   GET|DELETE …/{id}/images
GET|POST          /api/v1/projects/{p}/registry-credentials     DELETE …/{id}
GET               /api/v1/projects/{p}/{servers|buckets|managed-services|kubernetes-clusters}/{id}/metrics?range=1h|6h|24h|7d
GET|POST          /api/v1/support/tickets?project_id=|organization_id=   GET …/{id}   POST …/{id}/messages|close|reopen
POST              /api/v1/support/uploads?filename=             GET  /api/v1/support/tickets/{id}/attachments/{aid}
```

`Authorization: Bearer $ZAPCLOUD_API_KEY` on all of them. Async creates return
`202`; poll the resource's `status`.
