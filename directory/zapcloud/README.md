# ZAP CLOUD for Claude

This plugin teaches Claude to use [ZAP CLOUD](https://zapcloud.dev), a public
cloud with Regions in Canada and Germany. Claude can create, list, connect to
and delete virtual servers, Kubernetes clusters, managed PostgreSQL, Redis,
OpenSearch and Kafka, S3-compatible buckets, private networks and firewalls. It
can also send transactional email.

It is made by ZAP CLOUD. It contains instructions only: no programs, no
servers, and nothing that is downloaded later.

## What you need

- A ZAP CLOUD account and a project: https://zapcloud.dev/signup
- An API key for that one project. In the console, open Account, then API keys.
  Claude asks you for it.

## What it does with your data

- Claude calls the public ZAP CLOUD API at https://zapcloud.dev with your key.
  The key and your requests go there and nowhere else.
- The plugin itself stores nothing. ZAP CLOUD keeps your account's data as its
  [privacy policy](https://zapcloud.dev/privacy) says.
- Resources on ZAP CLOUD cost money. Claude is told to say the price and ask you
  before it creates something that costs money or deletes something, unless you
  asked for exactly that.

## Try it

- "Create a PostgreSQL database in Canada for my project."
- "Open port 443 on my web server."
- "What is running in my project, and what does it cost a month?"

Questions: admin@zapcloud.dev. License: MIT.
