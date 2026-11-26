#!/usr/bin/env python3
"""zc.py: call the ZapCloud API. Python 3 standard library only, so it behaves
the same in bash, zsh, PowerShell and cmd, and needs neither curl nor jq.

  python zc.py GET    /regions
  python zc.py GET    /projects/<p>/servers --find name=web-1 --field id
  python zc.py POST   /projects/<p>/servers name=web-1 region_id=fsn1-de assign_public_ip:=false
  python zc.py POST   /projects/<p>/servers @server.json     (a JSON file; "-" reads stdin)
  python zc.py DELETE /projects/<p>/servers/<id>
  python zc.py wait   /projects/<p>/servers/<id> active       (poll every 5 s; "gone" waits for a 404)

Paths may leave out the leading "/" (Git Bash rewrites /paths) and "/api/v1".
Body arguments: key=value sends a string, key:=<json> sends raw JSON (numbers,
true/false), key[]=value appends a string to a list (repeat it; needs no
quotes, so it is safe in every shell). --field a.b.0.c prints one value (strings unquoted, like
jq -r). --find key=value picks the first item of "items" whose key equals value
(prints nothing if there is none).

Environment: ZAPCLOUD_API_KEY (required), ZAPCLOUD_URL (default
https://zapcloud.dev). Errors go to stderr as "HTTP <status> <code>:
<message> (request_id ...)" and exit 1.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request


def call(method, path, body=None):
    """Returns (http_status, parsed_json_or_None). Status 0 = network error."""
    base = os.environ.get("ZAPCLOUD_URL", "https://zapcloud.dev").rstrip("/")
    key = os.environ.get("ZAPCLOUD_API_KEY", "")
    if not key:
        sys.exit("zc: ZAPCLOUD_API_KEY is not set")
    req = urllib.request.Request(
        base + "/api/v1" + path,
        data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                 "Accept": "application/json", "User-Agent": "zapcloud-skill-zc/1"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"error": raw.decode(errors="replace")[:500]}
    except (urllib.error.URLError, TimeoutError) as e:
        return 0, {"error": str(e)}


def fail(status, body):
    body = body or {}
    ref = f" (request_id {body['request_id']})" if body.get("request_id") else ""
    sys.stderr.write(f"zc: HTTP {status} {body.get('code', '')}: {body.get('error', '')}{ref}\n")
    sys.exit(1)


def parse_body(args):
    if not args:
        return None
    if len(args) == 1 and (args[0].startswith("@") or args[0] == "-"):
        src = sys.stdin if args[0] == "-" else open(args[0][1:], encoding="utf-8")
        with src:
            return json.load(src)
    body = {}
    for a in args:
        if ":=" in a and a.index(":=") < a.index("="):  # "k:=v" (raw JSON) unless an earlier "=" makes it a string
            k, v = a.split(":=", 1)
            try:
                body[k] = json.loads(v)
            except ValueError:
                sys.exit(f"zc: {a!r} is not valid JSON after ':=' (PowerShell 5.1 strips inner double quotes:"
                         " use key[]=value for lists of strings, or @file.json)")
        elif "[]=" in a and a.index("[]=") < a.index("="):  # "k[]=v": append the string v to list k
            k, v = a.split("[]=", 1)
            body.setdefault(k, []).append(v)
        elif "=" in a:
            k, v = a.split("=", 1)
            body[k] = v
        else:
            sys.exit(f"zc: body argument {a!r} is not key=value, key:=json or @file.json")
    return body


def pick(value, dotted):
    for part in dotted.split("."):
        if isinstance(value, list) and part.lstrip("-").isdigit() and -len(value) <= int(part) < len(value):
            value = value[int(part)]
        elif isinstance(value, dict):
            value = value.get(part)
        else:
            return None
    return value


def find(body, cond):
    k, v = cond.split("=", 1)
    return next((i for i in (body or {}).get("items", []) if str(i.get(k)) == v), None)


def show(value):
    if value is None:
        return
    print(value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False))


def wait(path, want, timeout):
    end, last = time.time() + timeout, None
    while True:
        status, body = call("GET", path)
        if status == 404 and want == "gone":
            return None
        if status in (0, 502, 503, 504):  # transient: keep polling
            body = {"status": f"unreachable ({status})"}
        elif status >= 400:
            fail(status, body)
        state = body.get("status")
        if state == want:
            return body
        if state in ("failed", "error"):
            sys.stderr.write(f"zc: {path} is {state}: {body.get('status_message', '')}\n")
            sys.exit(1)
        now = (state, body.get("provisioning_step") or body.get("status_message"))
        if now != last:
            sys.stderr.write(f"zc: {state}{' - ' + now[1] if now[1] else ''}\n")
            last = now
        if time.time() > end:
            sys.stderr.write(f"zc: timed out after {timeout}s waiting for {want}; last status {state}\n")
            sys.exit(1)
        time.sleep(5)


def main(argv):
    for stream in (sys.stdout, sys.stderr):  # Windows consoles: never crash on non-ASCII
        try:
            stream.reconfigure(errors="replace")
        except AttributeError:
            pass
    opts, args, i = {}, [], 0
    while i < len(argv):
        if argv[i] in ("--field", "--find", "--timeout"):
            if i + 1 >= len(argv):
                sys.exit(f"zc: {argv[i]} needs a value")
            opts[argv[i]] = argv[i + 1]
            i += 2
        else:
            args.append(argv[i])
            i += 1
    if len(args) < 2 or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args[:1] in (["-h"], ["--help"]) else 2
    if len(args[1]) > 2 and args[1][1] == ":" and args[1][2] in "/\\":
        sys.exit("zc: the shell turned the path into a Windows path (Git Bash does that to /paths);"
                 " write it without the leading slash, e.g. projects/<p>/servers")
    verb, path = args[0].upper(), "/" + args[1].lstrip("/")
    if path.startswith("/api/v1/"):
        path = path[len("/api/v1"):]
    if verb == "WAIT":
        if len(args) != 3:
            sys.exit("zc: wait <path> <status|gone>")
        result = wait(path, args[2], int(opts.get("--timeout", 1800)))
    elif verb in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        status, result = call(verb, path, parse_body(args[2:]))
        if status == 0 or status >= 400:
            fail(status, result)
    else:
        sys.exit(f"zc: unknown verb {args[0]!r}")
    if "--find" in opts:
        result = find(result, opts["--find"])
    if "--field" in opts and result is not None:
        result = pick(result, opts["--field"])
    show(result)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
