"""Builds directory/zapcloud, the edition for Claude's plugin directory, from plugins/zapcloud.

The directory takes no scripts, nothing that reads a credential from the user's machine, and
nothing that makes Claude fetch a program or instructions from outside the plugin. So this
edition is the rules for calling the API and the API reference: no zap, no Terraform, no
recipes. Everything else is the same text.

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

CALLING = """## Calling the API with curl

Keep the key out of your commands: write it to a file only the user can read
(`chmod 600`), named `zc-header.txt` here, with this one line in it:

```
Authorization: Bearer YOUR_API_KEY
```

curl reads the header from there. Never commit the file, and delete it when the
task is done:

```bash
API=https://zapcloud.dev/api/v1

curl -sS -H @zc-header.txt "$API/projects/<p>/servers"                  # list, then find by name
curl -sS -H @zc-header.txt -H 'Content-Type: application/json' \\
  -X POST "$API/projects/<p>/servers" --data-binary @server.json        # create
curl -sS -H @zc-header.txt "$API/projects/<p>/servers/<id>"             # poll until "active"
curl -sS -H @zc-header.txt -X DELETE "$API/projects/<p>/servers/<id>"   # then poll until 404
```

`server.json` holds the fields, for example `{"name": "web-1", "region_id":
"fsn1-de", "size_id": "eco-cpu-2c2g", "image_id": "ubuntu-26.04", "ssh_key_ids":
["<key-id>"], "assign_public_ip": false}`. A file works the same in every shell.
Add `-w '%{http_code}'` to see the status. The examples in `references/api.md`
use curl and jq.

"""

# (old, new): each old text must be there exactly once, so a changed skill fails loudly here.
SKILL = [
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
""", """Ask the user for the key. Don't search their files or their environment for it,
and never guess or create one yourself.

Keep the key out of anything that lasts: no commits, logs, chat replies or
command lines that end up in shell history.
"""),
    ("""Check the key works before doing anything else:

```bash
python scripts/zc.py GET me               # who the key belongs to
python scripts/zc.py GET projects         # a project-scoped key sees exactly one
python scripts/zc.py GET regions          # Regions accepting new resources (403 for a send-email-only key: expected)
```
""", """Check the key works before doing anything else (the header file is explained
below):

```bash
curl -sS -H @zc-header.txt https://zapcloud.dev/api/v1/me         # who the key belongs to
curl -sS -H @zc-header.txt https://zapcloud.dev/api/v1/projects   # a project-scoped key sees exactly one
curl -sS -H @zc-header.txt https://zapcloud.dev/api/v1/regions    # Regions accepting new resources (403 for a send-email-only key: expected)
```
"""),
    ("Poll with `zc.py wait`.", "Poll the resource every\n   5 seconds or so, until its status is final or a delete answers `404`."),
    ("`generate:=true`", "`\"generate\": true`"),
    ("`assign_public_ip:=false`", "`\"assign_public_ip\": false`"),
    ("Use `zc.py`'s `key[]=value`,\n  or a file (`@body.json`, `curl.exe --data-binary \"@body.json\"`).",
     "Use a file:\n  `curl.exe --data-binary \"@body.json\"`."),
    ("No `psql` installed?\n    `docker run --rm -v \"$PWD:/w\" -w /w postgres:18-alpine psql ...` (in\n    PowerShell, `${PWD}`).",
     "Any PostgreSQL client works."),
    ("with every field, status and recipe, is in", "with every field and status, is in"),
    ("§4.9 and recipe §5.5", "§4.9"),
    ("Use `$env:NAME = \"value\"; command`.", "Set the\n  variable first, then run the command."),
    ("In Windows PowerShell 5.1, `curl` means `Invoke-WebRequest`. Call\n  `curl.exe`.",
     "In Windows PowerShell 5.1, `curl` is a different command. Call `curl.exe`."),
]
GUIDE = [
    ("authenticate, which APIs exist, how they behave, and step-by-step recipes for\n"
     "the common jobs (run a VM, run containers on Managed Kubernetes, store files\n"
     "in S3, use Managed OpenSearch, PostgreSQL, Redis and Kafka, send transactional\n"
     "email). It is the reference of the `zapcloud` skill and the only ZapCloud\n"
     "document you need. The newest copy is always at\n"
     "https://git.zapride.ca/zap-cloud/skills.\n",
     "authenticate, which APIs exist and how they behave. It is the reference of the\n`zapcloud` skill and the only document you need.\n"),
    ("> Source of truth: ZapCloud's OpenAPI contract. This guide describes API\n> version `v1`.", "> This guide describes API version `v1`."),
    ("[5 Recipes](#5-recipes) · ", ""),
    ("ZAPCLOUD_API_KEY=zc_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", "ZAPCLOUD_API_KEY=YOUR_API_KEY"),
    ("// optional cloud-init: \"#cloud-config…\" or a \"#!/bin/bash\" script", "// optional cloud-init for the new VM"),
    ("`doas`, not `sudo`: `doas apk add curl`. It also has no curl or\n  bash until you add them (`apk add`), and runs OpenRC (`doas rc-service <name>\n  restart`), not systemd.",
     "`doas`, not `sudo`, has no curl or bash at first, and runs OpenRC, not\n  systemd."),
    ("start from another database's backups (5.5)", "start from another database's backups"),
    ("snapshots to your bucket: 5.4)", "snapshots to your bucket)"),
    ("(take your own snapshots: 5.4)", "(take your own snapshots)"),
    ("**Apps.** What the `zap` CLI put on a cluster (recipe 5.2;\nhttps://zapcloud.dev/docs/apps), also in the console under Apps.\n"
     "New versions come from `zap deploy`\nonly: this API has no code to build.",
     "**Apps.** The apps people deployed to a cluster, also in the console under Apps.\nThis API shows and manages them. It doesn't deploy new versions."),
]
# What the directory refuses, or warns about, in any text of this edition.
BANNED = re.compile(r"\$\{?ZAPCLOUD_API_KEY|zc\.py|\|\s*(sh|bash|iex)\b|os\.environ|process\.env|docker run|\bzap (launch|deploy|status)|terraform|git\.zapride|openapi\.json|api-catalog|docs/apps|recipe|\$\(curl|\b(ba|z|da|k)?sh\s+curl|invoke-webrequest|\$env:|~/\.ssh|\$\{?[A-Z_]*(PASSWORD|TOKEN|SECRET)", re.I)


def edit(text, pairs):
    for old, new in pairs:
        if text.count(old) != 1:
            sys.exit(f"tools/build_directory.py: expected once, found {text.count(old)} times:\n{old}")
        text = text.replace(old, new)
    text = text.replace("```bash\n", "```\n")  # "bash" right before a curl line reads as running a download
    return re.sub(r"\$\{?ZAPCLOUD_API_KEY\}?", "YOUR_API_KEY", text)


def cut(text, start, end):
    """Without the part from start up to (not including) end."""
    a = text.index(start)
    return text[:a] + text[text.index(end, a):]


def build():
    skill = (SRC / "skills/zapcloud/SKILL.md").read_text(encoding="utf-8")
    start, end = skill.index("## Calling the API: `scripts/zc.py`"), skill.index("## Rules that keep you out of trouble")
    skill = skill[:start] + CALLING + skill[end:]
    skill = cut(skill, "- **An app with a Dockerfile**", "- **Kubernetes.** `GET kubernetes-clusters")
    skill = re.sub(r"(§[^|\n]*), recipes? §[^|\n]*? \|", r"\1 |", skill)
    guide = (SRC / "skills/zapcloud/references/api.md").read_text(encoding="utf-8")
    guide = cut(guide, "### 4.15 Investor memo request", "## 6. Handling secrets")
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
