"""Builds directory/zapcloud, the edition for Claude's plugin directory, from plugins/zapcloud.

The directory takes no scripts, no download-and-run commands and nothing that reads a
credential from the user's machine. Everything else is the same text.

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
    ("with `ZAPCLOUD_API_KEY` in the\n  environment (https://zapcloud.dev/docs/terraform)",
     "with the key set as its guide\n  shows (https://zapcloud.dev/docs/terraform)"),
    ("Use `zc.py`'s `key[]=value`,\n  or a file (`@body.json`, `curl.exe --data-binary \"@body.json\"`).",
     "Use a file:\n  `curl.exe --data-binary \"@body.json\"`."),
]
GUIDE = [
    ("ZAPCLOUD_API_KEY=zc_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", "ZAPCLOUD_API_KEY=YOUR_API_KEY"),
    ("curl -fsSL https://zapcloud.dev/install.sh | sh     # Windows: irm https://zapcloud.dev/install.ps1 | iex\n"
     "export ZAPCLOUD_API_KEY=zc_...                      # a project key, as everywhere\n",
     "# The guide above says how to install zap and how to give it a project key.\n"),
]
# What the directory refuses, or warns about, in any text of this edition.
BANNED = re.compile(r"\$\{?ZAPCLOUD_API_KEY|zc\.py|\|\s*(sh|bash|iex)\b|os\.environ|process\.env", re.I)


def edit(text, pairs):
    for old, new in pairs:
        if text.count(old) != 1:
            sys.exit(f"tools/build_directory.py: expected once, found {text.count(old)} times:\n{old}")
        text = text.replace(old, new)
    return re.sub(r"\$\{?ZAPCLOUD_API_KEY\}?", "YOUR_API_KEY", text)


def build():
    skill = (SRC / "skills/zapcloud/SKILL.md").read_text(encoding="utf-8")
    start, end = skill.index("## Calling the API: `scripts/zc.py`"), skill.index("## Rules that keep you out of trouble")
    skill = skill[:start] + CALLING + skill[end:]
    guide = (SRC / "skills/zapcloud/references/api.md").read_text(encoding="utf-8")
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
