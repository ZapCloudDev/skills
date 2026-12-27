# ZapCloud skills

Agent skills for building on [ZapCloud](https://zapcloud.dev). The
`zapcloud` skill teaches an agent the ZapCloud API and how to use it safely:
VMs, Managed Kubernetes, managed PostgreSQL, Redis, OpenSearch and Kafka, buckets,
networking and transactional email. It also ships `zc.py`, a dependency-free
API helper that behaves the same in every shell.

## Install

**Claude Code**

```bash
claude plugin marketplace add https://git.zapride.ca/zap-cloud/skills.git
claude plugin install zapcloud@zapcloud
```

Inside a session, the same works as `/plugin marketplace add …` and
`/plugin install zapcloud@zapcloud`. `claude plugin marketplace update zapcloud`
pulls new versions.

**Other agents, or Claude apps:** use the folder
[`plugins/zapcloud/skills/zapcloud`](plugins/zapcloud/skills/zapcloud) as-is. It is a
standard `SKILL.md` skill: copy it into your agent's skills directory, or zip it
and upload it as a skill.

## Configure

Create an API key in the ZapCloud console (Account → API keys; a
project-scoped key from an **editor** is best) and give it to the agent's
environment:

```bash
export ZAPCLOUD_URL=https://zapcloud.dev
export ZAPCLOUD_API_KEY=zc_...        # never commit it
```

## Contents

| Path | What |
|---|---|
| `plugins/zapcloud/skills/zapcloud/SKILL.md` | How to work with ZapCloud safely: discovery, idempotency, async operations, costs, secrets, errors, connecting |
| `plugins/zapcloud/skills/zapcloud/references/api.md` | The complete API guide and recipes (the source of truth for client projects) |
| `plugins/zapcloud/skills/zapcloud/scripts/zc.py` | API helper: `python zc.py GET regions`, `POST ... key=value`, `wait ... active` |
| `directory/zapcloud` | The edition for Claude's plugin directory: no scripts. Built by `python tools/build_directory.py`: run it after every change to the skill |
| `tests/` | `python tests/test_zc.py`, `python tests/test_directory.py` |

## License

[MIT](LICENSE)
