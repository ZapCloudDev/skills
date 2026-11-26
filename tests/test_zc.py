"""Unit checks for zc.py's argument and output handling: python tests/test_zc.py"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "plugins/zapcloud/skills/zapcloud/scripts"))
import zc  # noqa: E402

assert zc.parse_body([]) is None
assert zc.parse_body(["name=web-1", "count:=3", "public:=false", "ids:=[\"a\"]", "note=x:=y"]) == {
    "name": "web-1", "count": 3, "public": False, "ids": ["a"], "note": "x:=y"}
assert zc.parse_body(["ssh_key_ids[]=k1", "ssh_key_ids[]=k2", "label=a[]=b"]) == {
    "ssh_key_ids": ["k1", "k2"], "label": "a[]=b"}
body = {"items": [{"id": "1", "name": "a", "n": 3}, {"id": "2", "name": "b"}]}
assert zc.find(body, "name=b") == {"id": "2", "name": "b"}
assert zc.find(body, "n=3")["id"] == "1"
assert zc.find(body, "name=zzz") is None
assert zc.pick(body, "items.1.name") == "b"
assert zc.pick(body, "items.-1.id") == "2"
assert zc.pick(body, "items.5.id") is None
assert zc.pick({"a": "x"}, "a.b") is None
print("ok")
