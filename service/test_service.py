import copy
import io
import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8901"
AB = r"C:\Users\steph\ops26\conformance\ab"


def post(payload):
    req = urllib.request.Request(BASE + "/v1/verify",
                                 data=json.dumps(payload).encode(),
                                 headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def load(name):
    return json.load(io.open(AB + "\\" + name, encoding="utf-8"))


def pem(name):
    return io.open(AB + "\\" + name, encoding="utf-8").read()


health = json.loads(urllib.request.urlopen(BASE + "/healthz", timeout=10).read())
print("healthz", health)
page = urllib.request.urlopen(BASE + "/", timeout=10)
print("page", page.status, page.headers.get("content-type"))

env_ed = load("ed.json")
env_p = load("p256.json")

cases = [
    ("ed25519 envelope", env_ed, pem("ed.pem")),
    ("p256 envelope", env_p, pem("p256.pem")),
    ("ed25519 envelope with p256 key", env_ed, pem("p256.pem")),
    ("p256 envelope with ed25519 key", env_p, pem("ed.pem")),
]
for label, env, key in cases:
    status, body = post({"envelope": env, "public_key_pem": key})
    print("%-34s http=%s %-24s %-28s alg=%s (%s)" % (label, status, body.get("verdict"),
          body.get("reason"), body.get("alg"), body.get("alg_source")))

tampered = copy.deepcopy(env_ed)
tampered["payload"] = env_ed["payload"][:-4] + "AAAA"
status, body = post({"envelope": tampered, "public_key_pem": pem("ed.pem")})
print("%-34s http=%s %-24s %s" % ("tampered payload", status, body.get("verdict"), body.get("reason")))

status, body = post({"envelope": env_ed, "public_key_pem": "-----BEGIN PUBLIC KEY-----\nzzzz\n-----END PUBLIC KEY-----"})
print("%-34s http=%s %-24s %s" % ("malformed key", status, body.get("verdict"), body.get("reason")))

status, body = post({"envelope": env_ed, "public_key_pem": ""})
print("%-34s http=%s %-24s %s" % ("missing key", status, body.get("verdict"), body.get("reason")))
