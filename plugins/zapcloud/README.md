# ZAP CLOUD for AI agents

This plugin teaches your agent to use [ZAP CLOUD](https://zapcloud.dev), a
public cloud with Regions in Canada and Germany. Your agent can create, list,
connect to and delete virtual servers, Kubernetes clusters, managed PostgreSQL,
Redis, OpenSearch and Kafka, S3-compatible buckets, private networks and
firewalls. It can also put an app with a Dockerfile online and send email.

It works through the public REST API. Before it creates something that costs
money, or deletes something, the skill tells the agent to say what it costs and
to ask you first, unless you asked for exactly that.

## Set it up

1. Create an account at https://zapcloud.dev and a project.
2. In the console, open Account, then API keys, and create a key for that one
   project.
3. Give the key to your agent as an environment variable, never in a file you
   commit:

```bash
export ZAPCLOUD_URL=https://zapcloud.dev
export ZAPCLOUD_API_KEY=zc_...
```

## Try it

- "Create a PostgreSQL database in Canada for my project."
- "Put this app online with HTTPS."
- "What is running in my project, and what does it cost a month?"

## What is inside

| Path | What |
|---|---|
| `skills/zapcloud/SKILL.md` | How to work with the API safely: costs, secrets, waiting, errors |
| `skills/zapcloud/references/api.md` | The complete API guide with recipes |
| `skills/zapcloud/scripts/zc.py` | A small API helper in Python 3, with no dependencies |

Questions: admin@zapcloud.dev. License: MIT.
