---
name: zapcloud
description: Work with ZapCloud (zapcloud.dev), a public cloud with VMs, Managed Kubernetes (k3s), managed PostgreSQL, Redis, OpenSearch and Kafka, S3-compatible buckets, a private container registry, floating IPs, firewalls and transactional email, through its REST API. Use this skill whenever a task touches ZapCloud - creating, listing, connecting to or deleting any of those resources; writing code that provisions on ZapCloud, pushes images to its registry (cr.<region>.zapcloud.dev), or connects to its databases, buckets, clusters or email API; logging in to something running there; or making sense of a ZapCloud API error or request_id - even when the user only says "our cloud", "zapcloud", "zapcloud.dev", or has a zc_ API key.
---

# ZapCloud

ZapCloud is a public cloud priced in US dollars. Everything lives in a
**Region** (today `bhs1-ca`, Beauharnois, Canada, and `fsn1-de`, Falkenstein,
Germany) and never moves between Regions. You
drive it with one REST API, `https://zapcloud.dev/api/v1`, and an API key.
People use the console at the same address.

The full API, with every field and status, is in
`references/api.md`. Read the section for the resource you are about to touch
before writing code against it. This file covers how to work with the API
safely.

## Before the first call

You need an API key. It starts with `zc_`, and it goes only to
`https://zapcloud.dev`.

A person creates the key in the console. Ask for the least the task needs:

- **Only sending email** (a mail relay, an app's mailer, password-reset or
  receipt mail): ask for a **send-email-only** key and nothing more. The
  person creates it in the project: Project → API keys → Create key →
  "Send email only" (scope `email_send`). It can send, read message status
  and the daily limit, and see its own project; everything else is `403`.
  The sending domain must already be verified for the account: an owner or
  admin of the organization adds it once in the console (Project → Email →
  Add domain), since this key can't. Never ask for a full key just to send
  mail.
- **Anything else** (VMs, clusters, databases, buckets, registry, adding
  email domains): a **project-scoped** key (Account → API keys, pick the
  project), from a user with the **editor** role.

Ask the user for the key. Don't search their files for it, and never guess or
create one yourself.

Keep the key out of anything that lasts: no commits, logs or chat
replies. Never show it or save it with a request.

Check the key works before doing anything else: `GET /me` says who it belongs
to, `GET /projects` lists its projects (a project-scoped key sees exactly one),
and `GET /regions` the Regions accepting new resources (`403` for a
send-email-only key: expected).

With a send-email-only key, also check `GET projects/<project>/email/quota`
(the account's daily limit). It can't list domains (`403`): to check the from
domain, send one test message to yourself.

## Calling the API

Every call is an HTTPS request to `https://zapcloud.dev/api/v1` with the header
`Authorization: Bearer YOUR_API_KEY`. Bodies are JSON, with the header
`Content-Type: application/json`. For a server in the project `<p>`:

| To | Request |
|---|---|
| list, then find by name | `GET /projects/<p>/servers` |
| create | `POST /projects/<p>/servers` |
| follow it until `active` | `GET /projects/<p>/servers/<id>` |
| delete, then follow it until `404` | `DELETE /projects/<p>/servers/<id>` |

The body of the create call, for example:

```json
{
  "name": "web-1",
  "region_id": "fsn1-de",
  "size_id": "eco-cpu-2c2g",
  "image_id": "ubuntu-26.04",
  "ssh_key_ids": ["<key-id>"],
  "assign_public_ip": false
}
```

## Rules that keep you out of trouble

1. **Look things up instead of assuming them.** Sizes, images and managed-service
   flavors (and their prices) differ per Region and change over time. A size like `eco-cpu-2c2g`
   exists in one Region and may not in another. An image like `ubuntu-24.04`
   may not be offered at all. List
   `regions/<r>/sizes`, `regions/<r>/images` and
   `managed-services/flavors?engine=...&region_id=...` before you create anything, and use
   the ids they return. `region_id` takes the slug (`fsn1-de`) or the id.

2. **Find by name, then create.** Names are unique per project. Servers,
   networks and buckets are unique per project and Region. A duplicate gets
   `409 already_exists`. So the idempotent pattern is: list, find by name,
   create only if it's missing. Never blindly retry a POST that timed out:
   the first one may have worked. Look it up by name first.

3. **Creating is asynchronous.** Creating or deleting infrastructure returns
   `202` with a transitional status (`building`, `pending`, `creating`,
   `deleting`). Poll the resource every
   5 seconds or so, until its status is final or a delete answers `404`. Typical times:
   - VMs: 1–2 minutes.
   - Kubernetes clusters: 1–3 minutes.
   - Managed databases: 3–10 minutes.

   If the status becomes `failed` or `error`, `status_message` says why.
   Report it rather than retrying in a loop.

4. **Ask before you spend money or destroy something.** Clusters, managed
   databases, volumes, floating IPs, load balancers, snapshots and daily
   backups cost money every hour, and capacity is limited (public IPv4 above
   all). Deleting is permanent unless there is a copy: a VM's snapshots stay
   until you delete them and its daily backups for 7 days (both make a new
   VM), and a deleted PostgreSQL database can be restored for 7 days
   (`include_deleted=true`, `restore_from`) into a new database. Redis, Kafka,
   buckets, volumes and clusters have no copy; OpenSearch only the snapshots
   you took to a bucket. Unless the user asked for that exact resource or
   deletion, confirm first, and say what it costs; sizes show
   `price_monthly_cents` in USD, and a managed instance costs its flavor's
   `node_price_monthly_cents` × its `node_count`. Billing is by the started
   hour (monthly / 720; 10 minutes is a full hour), so even a VM you delete
   at once costs an hour. Buckets cost per GB stored ($0.0075 a month), email
   past 3,000 a month $0.05 per 1,000. Delete short-lived test VMs you create
   yourself as soon as you're done. A **409 "prepaid balance too low"** means the
   organization must top up (Billing, API guide 4.12): tell the user; never top up,
   save cards or redeem codes for them unasked, and don't retry in a loop.

5. **Leave a cluster's or service's own servers alone.** Servers whose
   `labels` contain `zapcloud_k8s_cluster` or `zapcloud_managed_instance`
   belong to a Kubernetes cluster or a managed database. Delete, resize or
   reboot the parent resource, never those servers directly.

6. **Some secrets are shown only once.** Save them the moment you receive
   them, where the user keeps their secrets, and tell the user where they are. They are:
   - a generated SSH private key: `POST ssh-keys` with `"generate": true`
     returns `private_key`;
   - a bucket's secret key;
   - an API key.

   The logins of clusters and managed databases can be fetched again at any
   time. Fetch them when you need them, and don't leave copies lying around.

7. **Read errors properly.** Every error looks like
   `{"code", "error", "request_id"}`.
   - **4xx:** the message says what to fix, for example
     `invalid_argument: name can't contain "_"`. Fix the request.
   - **5xx:** something failed on ZapCloud's side. Retry an idempotent call
     later with backoff. Otherwise give the user the `request_id`; ZapCloud
     support can look it up. If it persists, or a create ends `failed` for a
     reason that isn't your input, offer to open a support ticket
     (`POST /support/tickets`, references/api.md §4.14) with the `request_id`
     in the body. Ask the user first: it reaches people. `impact: down` only
     when their production really is down.
   - **`429 resource_exhausted`:** usually means the Region has no free public
     IPv4 address left. Create the server with `"assign_public_ip": false`, or
     release floating IPs nobody uses.

## Connecting to what you created

- **Logging in to a VM.** Over SSH, with the user's own key, as the image's
  `default_user` (`ubuntu`, `debian`, `rocky`, `alpine`), which
  `regions/<r>/images` returns, at the server's `public_ip`.
  - Every VM also gets a free public IPv6 address (the server's `ipv6`; on by
    default). Inbound IPv6 is closed until a firewall rule allows it: add TCP 22
    from `::/0`, also for a VM without a public IPv4.
  - Without either, a VM is reachable only from its private network: go through
    a VM of that network that has a public IP.
  - When a floating IP moves to another VM, SSH warns that the host
    identification changed. That's expected.
  - A server holds one floating IP at a time.
- **The VM's console** (the console's Console tab, a browser VNC screen) is
  for people, e.g. when SSH is broken: `POST servers/<id>/password` sets a
  password for the image's login user that works there only; SSH stays
  key-only. Automate over SSH, never through the console.
- **Firewall.** A rule without `server_id` applies to every server of the
  project in its Region, Kubernetes and database nodes included; a rule with
  `server_id` applies to that server only and replaces the Region rules for
  the same direction, protocol and ports there. Inbound traffic is denied
  except SSH (22) and ICMP, so add a rule for each port you serve. Outbound
  traffic is open.
- **Kubernetes.** The cluster's access call (§4.8) gives cluster-admin rights. Treat it like a root password and don't keep a copy: it can be fetched
  again.
  - Ingress is k3s's Traefik on node 0's public IP, which is the host in
    `api_endpoint`.
  - Storage is `local-path`, a single node's disk, so keep important state in
    a managed database or a bucket instead.
- **Managed PostgreSQL, Redis, OpenSearch and Kafka.** The endpoint, username,
  password, `uri` and `ca_certificate` come from the instance's own call (§4.9).
  - Always verify TLS against that CA. For PostgreSQL, add `sslrootcert` with
    the CA file to the `uri`.
  - Any PostgreSQL client works.
  - Set `allowed_cidr` to the callers' public IP addresses rather than
    `0.0.0.0/0`. For VMs without a public IPv4, allow their network with
    `allowed_network_id` (a private range in `allowed_cidr` never matches);
    for pods in a Kubernetes cluster, the cluster's network, not its public IP
    (that covers node 0 only).
  - PostgreSQL with standbys has three ports on one address: `5432` the
    primary (`uri`), `5433` the standbys, read-only (`read_only_uri`),
    `6432` PgBouncer in transaction mode (`pooler_uri`: no session state
    between transactions; use `uri` for migrations). `replication_durability`
    (`async`, `preferred`, `required`) decides whether a failover can lose
    the last commits. Backups and point-in-time restore are automatic
    (7 days): §4.9.
- **Buckets.** In the S3 client:
  - use the bucket's `backend_name`, not its `name`;
  - path-style addressing, region `us-east-1`;
  - the endpoint is `endpoint_url` (`https://s3.<region>.zapcloud.dev` where
    the Region has it, e.g. `fsn1-de`; older buckets elsewhere may show
    plain HTTP).
- **Container registry.** Create a registry (a namespace, unique in the
  Region), then log in to its `host` with any username and an API key, or
  with a registry credential (`zcr-...`, pull or push). Images are
  `<host>/<registry>/<image>:<tag>`. Kubernetes clusters of the same project
  and Region pull from it with no image pull secret.
- **Email.** Domains and the daily limit belong to the account
  (organization): verify a domain once and every project of it can send from
  it. An organization owner or admin adds the domain and publishes the four
  DNS records it returns; once it is `verified`, `POST email/messages`
  (with a send-email-only key, if that's all the code does). Hard bounces and
  spam complaints are suppressed automatically. The daily limit is 100
  recipients per 24 h until the organization's first payment, then 5,000, and
  support can raise it (`GET email/quota`).

## Where to look in `references/api.md`

| Task | Section |
|---|---|
| Field names, list format, timestamps, roles, errors | §2 |
| Sizes, images, managed flavors | §4.2 |
| VMs, SSH keys, volumes | §4.3–4.5 |
| Networks, floating IPs, firewall | §4.6 |
| Buckets | §4.7 |
| Kubernetes | §4.8 |
| PostgreSQL / Redis / OpenSearch / Kafka | §4.9 |
| Email | §4.10 |
| Container registry | §4.11 |
| Billing: balance, top-ups, usage (user only) | §4.12 |
| Metrics of a VM, bucket, database or cluster | §4.13 |
| Projects, members, API keys (user only) | §4.1 |
| What isn't supported yet | §8 |
