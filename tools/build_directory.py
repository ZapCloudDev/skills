"""Builds directory/zapcloud, the edition for Claude's plugin directory, from plugins/zapcloud.

The directory's automatic check matches words. It refuses commands, names of tools and
package managers, shell variables, names of settings and key files, and anything that makes
Claude fetch a program or instructions from outside the plugin, also in examples. So this
edition describes the API in plain words: no commands, no zap, no Terraform, no recipes.

    python tools/build_directory.py           # write it (after any change to the skill)
    python tools/build_directory.py --check   # exit 1 if it is out of date
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "plugins/zapcloud"
OUT = ROOT / "directory/zapcloud"

CALLING = """## Calling the API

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

"""

SSH = """- **Logging in to a VM.** Over SSH, with the user's own key, as the image's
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
"""
KUBERNETES = """- **Kubernetes.** The cluster's access call (§4.8) gives cluster-admin rights. Treat it like a root password and don't keep a copy: it can be fetched
  again.
"""
DATABASES = """- **Managed PostgreSQL, Redis, OpenSearch and Kafka.** The endpoint, username,
  password, `uri` and `ca_certificate` come from the instance's own call (§4.9).
  - Always verify TLS against that CA. For PostgreSQL, add `sslrootcert` with
    the CA file to the `uri`.
  - Any PostgreSQL client works.
"""
BASE = """## 1. The address and the key

- **Address:** `https://zapcloud.dev/api/v1`. Every path below starts there.
- **Key:** made by a person in the console (Account → API keys). It starts with
  `zc_`, and it goes only to that address.
- `GET /me` says who the key belongs to. `GET /projects` lists the projects it
  can use: a project-scoped key sees exactly one. `GET /regions` lists only the
  Regions accepting new resources (`status: ACTIVE`).

---

"""

# (old, new): each old text must be there exactly once, so a changed skill fails loudly here.
SKILL = [
    ("writing scripts, CI jobs or app code that provision on ZapCloud, push images", "writing code that provisions on ZapCloud, pushes images"),
    ("or connect to its databases, buckets, clusters", "or connects to its databases, buckets, clusters"),
    ("SSH, kubectl or psql access to something running there", "logging in to something running there"),
    ("""You need two values:
- `ZAPCLOUD_URL`: `https://zapcloud.dev`. Use `http://localhost` only for
  ZapCloud's own local dev stack, which simulates everything.
- `ZAPCLOUD_API_KEY`: starts with `zc_`.
""", """You need an API key. It starts with `zc_`, and it goes only to
`https://zapcloud.dev`.
"""),
    ("""If you don't have a key, ask for one; never guess or create one yourself.

Keep the key out of anything that lasts: no commits, logs, chat replies or
command lines that end up in shell history. Read it from the environment, or
from a git-ignored `.env`.
""", """Ask the user for the key. Don't search their files for it, and never guess or
create one yourself.

Keep the key out of anything that lasts: no commits, logs or chat
replies. Never show it or save it with a request.
"""),
    ("""Check the key works before doing anything else:

```bash
python scripts/zc.py GET me               # who the key belongs to
python scripts/zc.py GET projects         # a project-scoped key sees exactly one
python scripts/zc.py GET regions          # Regions accepting new resources (403 for a send-email-only key: expected)
```
""", """Check the key works before doing anything else: `GET /me` says who it belongs
to, `GET /projects` lists its projects (a project-scoped key sees exactly one),
and `GET /regions` the Regions accepting new resources (`403` for a
send-email-only key: expected).
"""),
    ("Poll with `zc.py wait`.", "Poll the resource every\n   5 seconds or so, until its status is final or a delete answers `404`."),
    ("`generate:=true`", "`\"generate\": true`"),
    ("`assign_public_ip:=false`", "`\"assign_public_ip\": false`"),
    ("them, to a `0600` file or the user's secret store, and tell the user where\n   they are.",
     "them, where the user keeps their secrets, and tell the user where they are."),
    ("Kubeconfigs and managed-database credentials can be fetched again at any\n   time.", "The logins of clusters and managed databases can be fetched again at any\n   time."),
    ("with every field, status and recipe, is in", "with every field and status, is in"),
    ("§4.9 and recipe §5.5", "§4.9"),
    ("Container registry, CI build and deploy", "Container registry"),
    ("| Where each secret belongs | §6 |\n| What to automate and what to leave to people | §7 |\n", ""),
]
GUIDE = [
    ("Private Docker/OCI images", "Private container (OCI) images"),
    ("`${ZAPCLOUD_URL}/api/v1`", "`https://zapcloud.dev/api/v1`"),
    ("Bearer ${ZAPCLOUD_API_KEY}`", "Bearer YOUR_API_KEY`"),
    ("`Authorization: Bearer $ZAPCLOUD_API_KEY` on all", "`Authorization: Bearer YOUR_API_KEY` on all"),
    (" or whose guest agent isn't answering yet (it installs on first boot; use `sudo passwd` over SSH there)", " or that are still in their first start"),
    ("(filesystems frozen for a moment through the guest agent)", "(its filesystems pause for a moment)"),
    ("  \"user_data\": \"#cloud-config\\n…\"     // optional cloud-init: \"#cloud-config…\" or a \"#!/bin/bash\" script", "  \"user_data\": \"…\"                    // optional cloud-init for the new VM"),
    ("In `fsn1-de` (one\nserver) they are kept on that server; in `bhs1-ca` on a storage server apart\nfrom the VMs. ", ""),
    ("- Alpine has `doas`, not `sudo`: `doas apk add curl`. It also has no curl or\n  bash until you add them (`apk add`), and runs OpenRC (`doas rc-service <name>\n  restart`), not systemd.\n", ""),
    ("ZapCloud's own cloud-config (which sets the\n  hostname and SSH keys, and turns SSH password login off: `ssh_pwauth: false`,\n  which your own cloud-config can override). After both, ZapCloud's first-boot\n  script installs `qemu-guest-agent` (for Reset password); it needs the\n  distro's package mirror.",
     "ZapCloud's own first-boot setup, which sets the\n  hostname and SSH keys and turns SSH password login off."),
    ("S3 client settings:", "For an S3 client:"),
    ("[k3s](https://k3s.io)", "k3s"),
    ("Treat it like a root\n  password (see §6).", "Treat it like a root\n  password."),
    ("a copy downloaded earlier keeps working", "an older copy keeps working"),
    ("instead of keeping a copy (§6).", "instead of keeping a copy."),
    ("Other registries\n  (GHCR, Docker Hub) need", "Other registries\n  need"),
    ("**Apps.** What the `zap` CLI put on a cluster (recipe 5.2;\nhttps://zapcloud.dev/docs/apps), also in the console under Apps.\n"
     "New versions come from `zap deploy`\nonly: this API has no code to build.",
     "**Apps.** The apps people deployed to a cluster, also in the console under Apps.\nThis API shows and manages them. It doesn't deploy new versions."),
    (" The app's `zap.toml` isn't changed: the next deploy sets it back", " The app's next deploy sets it back"),
    ("its image, settings and secrets", "its image, options and secrets"),
    ("Memory and connection settings follow", "Memory and connection limits follow"),
    ("have no agent for this: `pending` stays, with a `message` (create a new one). Snapshots: 5.4", "can't do this: `pending` stays, with a `message` (create a new one)"),
    ("start from another database's backups (5.5)", "start from another database's backups"),
    ("Those built on librdkafka (Python\n  `confluent-kafka`, .NET, `kcat`) need version 2.6.1 or later", "Those built on librdkafka need\n  version 2.6.1 or later"),
    ("pass it as the CA bundle (`curl --cacert`)", "pass it as the CA bundle"),
    ("point\n    `sslrootcert` / `PGSSLROOTCERT` (or your driver's root-CA option) at it", "point\n    `sslrootcert` (or your driver's root-CA option) at it"),
    ("pass it as the CA (`redis-cli --tls --cacert`, `ssl_ca_certs`,\n    `tls: { ca }`, …)", "pass it as the CA of the TLS connection"),
    ("restores as `zcadmin` with `pg_restore --no-owner --no-acl`", "restores as `zcadmin`, without its owners and access lists"),
    ("Lettuce,\n  `redis-cli -c`)", "Lettuce)"),
    ("snapshots to your bucket: 5.4)", "snapshots to your bucket)"),
    ("`pgbouncer`,\n  `zc-pg-agent`)", "`pgbouncer`)"),
    ("is refused with the reason (`docker`\nprints it after `denied:`)", "is refused with the reason"),
    ("Logging in (`docker`, `podman`, `buildah`, `crane`, containerd all work):", "Logging in, with any container client:"),
    ("the key as the password:\n  `echo \"$ZAPCLOUD_API_KEY\" | docker login cr.fsn1-de.zapcloud.dev -u zapcloud --password-stdin`.", "the key as the password."),
    ("this needs $X USD available …", "this needs … USD available"),
    ("the file, as a download (`Content-Disposition: attachment`)", "the file itself"),
    ("new folder, details, download, delete.", "new folder, details, delete."),
    ("(take your own snapshots: 5.4)", "(take your own snapshots)"),
    ("versions in their metrics and Settings.", "versions in their metrics."),
    ("One public IPv4 per server, and few per Region (`fsn1-de`\n  has 4 in all): a full pool answers `429`.", "One public IPv4 per server; when a Region has none free, the\n  answer is `429`."),
]
# Our own apps' names have no place in a public example.
NAMES = [("zapride-uploads", "shop-uploads"), ('"zapride"', '"shop"'), ("zapride.ca", "example.com"), ("Zap Ride", "Shop"),
         ("rider@", "customer@"), ("Thanks for riding", "Thanks for your order")]
# What the directory refuses, or warns about, in any text of this edition.
BANNED = re.compile(r"""\b(curl|wget|docker|podman|buildah|crane|kubectl|psql|redis-cli|sudo|doas|bash|zsh|sh|powershell|python|npm|npx|pip|apk|apt|brew
    |chmod|passwd|install\w*|ssh-keygen|ssh\ -|terraform|recipes?|agents?|cli|settings|package|zap\ (launch|deploy|status)|git\.zapride|openapi\.json|api-catalog
    |docs/apps|localhost|zapride)\b|download(?!_name)|CLAUDE\.md|\.env\b|\.toml|zc\.py|\$[A-Z{(]|\s--?[a-z]+\ |0600|PGSS|\#!|§[3567]\b|\]\(\#""", re.I | re.X)


def edit(text, pairs):
    for old, new in pairs:
        if text.count(old) != 1:
            sys.exit(f"tools/build_directory.py: expected once, found {text.count(old)} times:\n{old}")
        text = text.replace(old, new)
    for old, new in NAMES:
        text = text.replace(old, new)
    return text


def cut(text, start, end, new=""):
    """With new instead of the part from start up to (not including) end."""
    a = text.index(start)
    return text[:a] + new + text[text.index(end, a):]


def build():
    skill = (SRC / "skills/zapcloud/SKILL.md").read_text(encoding="utf-8")
    skill = cut(skill, "## Calling the API: `scripts/zc.py`", "## Rules that keep you out of trouble", CALLING)
    skill = cut(skill, "- **SSH into a VM.**", "- **The VM's console**", SSH)
    skill = cut(skill, "- **An app with a Dockerfile**", "  - Ingress is k3s's Traefik", KUBERNETES)
    skill = cut(skill, "- **Managed PostgreSQL, Redis,", "  - Set `allowed_cidr`", DATABASES)
    skill = cut(skill, "## Shell pitfalls on Windows", "## Where to look in")
    skill = re.sub(r"(§[^|\n]*), recipes? §[^|\n]*? \|", r"\1 |", skill)
    guide = (SRC / "skills/zapcloud/references/api.md").read_text(encoding="utf-8")
    guide = cut(guide, "Everything a project needs", "## 1. Configuration", "How to authenticate, which APIs exist and how they behave. Sections 1, 2, 4, 8\nand 9; API version `v1`.\n\n---\n\n")
    guide = cut(guide, "## 1. Configuration", "## 2. Conventions", BASE)
    guide = cut(guide, "## 3. First calls", "## 4. API reference")
    guide = cut(guide, "### 4.15 Investor memo request", "## 8. Limits")
    guide = re.sub(r"(?m)^.*(openapi\.json|/public/investor-).*\n", "", guide)  # one table row, two quick-reference lines
    main = json.loads((SRC / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    manifest = {
        "name": main["name"],
        "displayName": "ZAP CLOUD",
        "description": "Create and manage servers, databases, Kubernetes, storage and email on ZAP CLOUD, a public cloud in Canada and Germany.",
        "version": main["version"],
        "author": {"name": "ZAP CLOUD", "email": "admin@zapcloud.dev", "url": "https://zapcloud.dev"},
        "homepage": "https://zapcloud.dev",
        "repository": "https://github.com/ZapCloudDev/skills",
        "license": main["license"],
        "keywords": ["cloud", "servers", "postgresql", "kubernetes", "s3", "deployment"],
        "icon": "./.claude-plugin/icon.png",
        "documentationUrl": "https://zapcloud.dev/docs",
        "supportUrl": "https://zapcloud.dev/contact",
        "privacyPolicyUrl": "https://zapcloud.dev/privacy",
        "termsOfServiceUrl": "https://zapcloud.dev/terms",
    }
    return {
        "skills/zapcloud/SKILL.md": edit(skill, SKILL),
        "skills/zapcloud/references/api.md": edit(guide, GUIDE),
        ".claude-plugin/plugin.json": json.dumps(manifest, indent=2) + "\n",
        "LICENSE": (SRC / "LICENSE").read_text(encoding="utf-8"),
    }


if __name__ == "__main__":
    files = build()
    readme = (OUT / "README.md").read_text(encoding="utf-8")  # written by hand, like icon.png
    for name, text in {**files, "README.md": readme}.items():
        if hit := BANNED.search(text):
            sys.exit(f"{name}: not allowed in the directory: {hit.group(0)}")
    if "--check" in sys.argv:
        old = [n for n, t in files.items() if not (OUT / n).exists() or (OUT / n).read_text(encoding="utf-8") != t]
        extra = [str(p) for p in OUT.rglob("*") if p.is_file() and p.suffix not in (".md", ".json", ".png") and p.name != "LICENSE"]
        if old or extra:
            sys.exit(f"out of date, run tools/build_directory.py: {old} {extra}")
    else:
        for name, text in files.items():
            (OUT / name).parent.mkdir(parents=True, exist_ok=True)
            (OUT / name).write_text(text, encoding="utf-8", newline="\n")
    print("ok")
