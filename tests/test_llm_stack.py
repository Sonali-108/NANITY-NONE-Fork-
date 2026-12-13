#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["kaggle>=2.2", "six", "pyyaml"]
# ///
"""Run the PLE dev set (29 tasks) with the real kit, using Kaggle Model Proxy credits.

  uv run kaggle_ple.py doctor              # token, quota, one tool-call round trip
  uv run kaggle_ple.py run                 # all tasks not yet done, one at a time
  uv run kaggle_ple.py run --tasks wind-diaphragm-shear
  uv run kaggle_ple.py run --wait          # sleep through quota refills
  uv run kaggle_ple.py status

A small proxy inside this script sits between the kit and Kaggle. It renews the short-lived Kaggle token
and adds the "google/" prefix to model names, so the kit sees an ordinary MODEL_PROXY_URL.
"""
import argparse, datetime as dt, json, os, re, secrets, shutil, subprocess, sys, threading, time
import urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = Path.home() / "ple-run"
WORK = HOME / "kaggle"
STATE = WORK / "state.json"


# ---------------------------------------------------------------- Kaggle
class Kaggle:
    def __init__(self):
        from kaggle.api.kaggle_api_extended import KaggleApi
        self.api = KaggleApi()
        self.api.authenticate()
        self.lock = threading.Lock()
        self.url = self.token = ""
        self.expires = 0.0

    def credentials(self, force=False):
        with self.lock:
            if force or time.time() > self.expires - 300:
                env = self.api._fetch_model_proxy_env(source="auth")   # what `kaggle benchmarks auth` calls
                self.url = env["MODEL_PROXY_URL"].rstrip("/")
                self.token = env["MODEL_PROXY_API_KEY"]
                stamp = env.get("MODEL_PROXY_EXPIRY_TIME", "").rstrip("Z").split("+")[0]
                self.expires = (dt.datetime.fromisoformat(stamp).replace(tzinfo=dt.timezone.utc).timestamp()
                                if stamp else time.time() + 3000)
            return self.url, self.token

    def quota(self):
        """(dollars left, dollars used today, refill time of the tightest window)."""
        balances = self.api.benchmarks_quota().quota_balances or []
        if not balances:
            return float("inf"), 0.0, None
        left = lambda b: b.total_quota_allowed - b.quota_used
        tight = min(balances, key=left)
        daily = next((b for b in balances if "DAILY" in str(b.refill_period)), tight)
        return left(tight), daily.quota_used, tight.refill_time


# ---------------------------------------------------------------- local proxy
def sanitize_messages(body):
    """The Kaggle gpt-oss backend converts messages to harmony tokens and calls content.strip(): a null content
    (a tool-call-only assistant turn) fails there with HTTP 400. Send "" instead. Returns how many were fixed."""
    n = 0
    for m in body.get("messages") or []:
        if isinstance(m, dict) and m.get("content") is None:
            m["content"] = ""
            n += 1
    return n


class Proxy:
    def __init__(self, kg, key, port):
        self.kg, self.key, self.port = kg, key, port
        self.exhausted = False
        self.usage = [0, 0, 0]          # requests, input tokens, output tokens
        self.names = {}                 # requested model -> the name the Kaggle proxy accepted
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, body, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.reply(200, b'{"data":[]}')

            def do_POST(self):
                if self.headers.get("Authorization", "") != f"Bearer {proxy.key}":
                    return self.reply(401, b'{"error":"bad key"}')
                if not self.path.rstrip("/").endswith("/chat/completions"):
                    return self.reply(400, b'{"error":"only chat/completions is served"}')
                try:
                    body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    code, data, ctype = proxy.forward(body)
                except Exception as e:                       # keep serving; the harness retries 502
                    code, data, ctype = 502, json.dumps({"error": repr(e)[:300]}).encode(), "application/json"
                try:
                    self.reply(code, data, ctype)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def forward(self, body):
        model = body.get("model", "").removesuffix("-judge")
        # names without a provider are tried as given first, then with "google/" (remembered once one works)
        names = self.names.get(model) or ([model] if "/" in model else [model, f"google/{model}"])
        renewed = trimmed = False
        tried = 0
        sanitize_messages(body)
        while True:
            body["model"] = names[tried]
            url, token = self.kg.credentials()
            req = urllib.request.Request(f"{url}/openapi/v1/chat/completions", data=json.dumps(body).encode(), method="POST",
                                         headers={"Authorization": f"Bearer {token}",
                                                  "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=1750) as r:
                    data, ctype = r.read(), r.headers.get("Content-Type", "application/json")
                self.count(data)
                self.names[model] = [body["model"]]
                return 200, data, ctype
            except urllib.error.HTTPError as e:
                data = e.read()
                text = data.decode("utf-8", "ignore")
                if e.code == 404 and "not found" in text.lower() and tried + 1 < len(names):
                    tried += 1
                    continue
                if e.code == 401 and not renewed:
                    renewed = True
                    self.kg.credentials(force=True)
                    continue
                if e.code == 400 and not trimmed and re.search("max_completion_tokens|reasoning_effort", text):
                    trimmed = True
                    if "max_completion_tokens" in text and "max_completion_tokens" in body:
                        body["max_tokens"] = body.pop("max_completion_tokens")
                    if "reasoning_effort" in text:
                        body.pop("reasoning_effort", None)
                    print("[proxy] dropped/renamed a parameter the Kaggle proxy rejected", flush=True)
                    continue
                print(f"[proxy] HTTP {e.code}: {text[:300]}", flush=True)
                try:
                    if self.kg.quota()[0] < 0.10:
                        self.exhausted = True
                except Exception:
                    pass
                return e.code, data, "application/json"

    def count(self, data):
        try:
            u = json.loads(data).get("usage") or {}
            self.usage[0] += 1
            self.usage[1] += u.get("prompt_tokens", 0)
            self.usage[2] += u.get("completion_tokens", 0)
        except (ValueError, AttributeError):
            pass


# ---------------------------------------------------------------- run
def sh(*cmd, cwd=None):
    subprocess.run(cmd, cwd=cwd, check=True)


def load_state():
    return json.loads(STATE.read_text()) if STATE.exists() else {"tasks": {}}


def save_state(s):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2))
    tmp.replace(STATE)


def snapshot(repo, model, trace):
    """Copy the harness into a throwaway git repo with the Kaggle model set. Your repo is not touched."""
    entry = WORK / "entry"
    if entry.exists():
        shutil.rmtree(entry)
    shutil.copytree(repo, entry, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.env", "artifacts", ".venv"))
    path = entry / "submission.yaml"
    text = re.sub(r"(?m)^model_api:.*$", f"model_api: google-cloud/{model}", path.read_text())
    text = re.sub(r"(?m)^model_base_url:.*\n", "", text)
    if trace:
        text = re.sub(r"(?m)^env:.*$", 'env:\n  DEBUG_TRACE: "1"', text, count=1)
    path.write_text(text)
    git = ["git", "-c", "user.name=dev", "-c", "user.email=dev@localhost"]
    sh(*git, "init", "-q", cwd=entry)
    sh(*git, "add", "-A", cwd=entry)
    sh(*git, "commit", "-qm", "kaggle local run", cwd=entry)
    return entry


def all_tasks(kit):
    import yaml
    dev = yaml.safe_load((kit / "eval" / "dev_set.yaml").read_text())["tasks"]
    order = {"checks": 0, "checks-judge": 1, "rubric": 2}     # no judge and small images first
    return [t["id"] for t in sorted(dev, key=lambda t: order.get(t["grading"], 3))]


def hf_token():
    if os.environ.get("HF_TOKEN"):
        return os.environ["HF_TOKEN"]
    env = HOME / "local.env"
    if env.exists():
        m = re.search(r"(?m)^(?:export )?HF_TOKEN=['\"]?([^'\"\s]+)", env.read_text())
        if m:
            return m.group(1)
    return ""


def wait_for_refill(kg, need, wait):
    while True:
        left, _, refill = kg.quota()
        if left >= need:
            return
        when = refill.isoformat() if refill else "unknown"
        if not wait:
            sys.exit(f"quota: ${left:.2f} left, need ${need:.2f}. Refill: {when}. Run again then, or use --wait.")
        print(f"quota: ${left:.2f} left, sleeping (refill {when})", flush=True)
        time.sleep(900)


def run(a, kg):
    WORK.mkdir(parents=True, exist_ok=True)
    if not (a.kit / "eval" / "run.py").exists():
        sys.exit(f"kit not found at {a.kit}")
    if not (a.repo / "submission.yaml").exists():
        sys.exit(f"harness not found at {a.repo}")
    state = load_state()
    if a.fresh:
        state = {"tasks": {}}
    if "model" in state and state["model"] != a.model:
        sys.exit(f"earlier results used {state['model']}; pass --fresh to start over")
    state["model"] = a.model

    entry = snapshot(a.repo, a.model, a.trace)
    key = secrets.token_hex(24)
    envfile = WORK / "run.env"
    envfile.touch(mode=0o600)
    envfile.write_text(f"MODEL_PROXY_URL=http://localhost:{a.port}\nMODEL_PROXY_KEY={key}\n"
                       f"JUDGE_MODEL={a.judge or a.model}\n" + (f"HF_TOKEN={hf_token()}\n" if hf_token() else ""))
    proxy = Proxy(kg, key, a.port)

    wanted = a.tasks.split(",") if a.tasks else all_tasks(a.kit)
    todo = [t for t in wanted if a.tasks or not state["tasks"].get(t, {}).get("measured")]
    print(f"{len(todo)} of {len(wanted)} tasks to run", flush=True)
    for i, task in enumerate(todo, 1):
        wait_for_refill(kg, a.min_left, a.wait)
        before, usage0 = kg.quota()[1], list(proxy.usage)
        proxy.exhausted = False
        out = WORK / "runs" / f"{task}-{time.strftime('%m%d-%H%M%S')}"
        print(f"\n=== [{i}/{len(todo)}] {task}  ->  {out}", flush=True)
        subprocess.run(["uv", "run", "python", "eval/run.py", str(entry), "--tasks", task, "--env-file",
                        str(envfile), "--trials", "1", "--attempts", "1", "--no-export", "--out", str(out)],
                       cwd=a.kit)
        try:
            row = json.loads((out / "results.json").read_text())["tasks"][0]
        except (OSError, ValueError, KeyError, IndexError):
            row = {"score": 0, "measured": False, "status": "no results.json (see terminal output)"}
        after = kg.quota()[1]
        cost = after - before if after >= before else after        # day rolled over during the task
        measured = bool(row.get("measured")) and not proxy.exhausted
        state["tasks"][task] = {
            "score": row.get("score", 0), "measured": measured,
            "status": "quota ran out, will rerun" if proxy.exhausted else row.get("status", ""),
            "cost_usd": round(cost, 3), "requests": proxy.usage[0] - usage0[0],
            "tokens_in": proxy.usage[1] - usage0[1], "tokens_out": proxy.usage[2] - usage0[2],
            "out": str(out)}
        save_state(state)
        print(f"    score {row.get('score', 0):.3f}  cost ${cost:.2f}  {state['tasks'][task]['status']}")
        if proxy.usage[0] == usage0[0]:
            sys.exit("The model was never called, so something in the setup is broken. Stopping before the rest.")
    show()


def show():
    tasks = load_state()["tasks"]
    if not tasks:
        return print("no results yet")
    print(f"\n{'task':36}{'score':>7}{'cost $':>8}{'M in':>7}  status")
    for name, r in tasks.items():
        score = f"{r['score']:.3f}" if r["measured"] else "-"
        print(f"{name:36}{score:>7}{r['cost_usd']:8.2f}{r['tokens_in'] / 1e6:7.2f}  {r['status']}")
    done = [r for r in tasks.values() if r["measured"]]
    if done:
        print(f"\n{len(done)} measured, mean {sum(r['score'] for r in done) / len(done):.3f} "
              f"(over all 29: {sum(r['score'] for r in done) / 29:.3f}), "
              f"spent ${sum(r['cost_usd'] for r in tasks.values()):.2f}")


def doctor(a, kg):
    url, _ = kg.credentials()
    left, used, refill = kg.quota()
    print(f"token ok ({url})\nquota left ${left:.2f}, used today ${used:.2f}, refill {refill}")
    proxy = Proxy(kg, "doctor", a.port)
    tool = {"type": "function", "function": {"name": "add", "description": "Add two numbers",
            "parameters": {"type": "object", "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
                           "required": ["a", "b"]}}}
    msgs = [{"role": "user", "content": "Use the add tool to add 2 and 3."}]
    body = {"model": a.model, "messages": msgs, "tools": [tool], "max_completion_tokens": a.max_tokens}
    if a.effort.lower() not in ("", "none", "off"):
        body["reasoning_effort"] = a.effort
    code, data, _ = proxy.forward(dict(body))
    if code != 200:
        sys.exit(f"FAIL: {a.model} returned HTTP {code}. Is it in your Kaggle model list? {data[:400]!r}")
    msg = json.loads(data)["choices"][0]["message"]
    if not msg.get("tool_calls"):
        sys.exit(f"FAIL: no tool call came back: {msg}")
    call = msg["tool_calls"][0]
    msgs += [msg, {"role": "tool", "tool_call_id": call["id"], "content": "5"}]
    code, data, _ = proxy.forward({**body, "messages": msgs})
    if code != 200:
        sys.exit(f"FAIL on the second turn: HTTP {code} {data[:400]!r}")
    print(f"{a.model}: tool-call round trip ok")
    mem = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    swap = int(re.search(r"SwapTotal:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1)) / 2**20
    print(f"RAM {mem:.1f} GB + swap {swap:.1f} GB (kit's largest task wants 16.25), "
          f"free disk {shutil.disk_usage(Path.home()).free / 2**30:.0f} GB")
    for exe in ("docker", "uv", "git", "harbor"):
        print(f"{exe}: {shutil.which(exe) or 'MISSING'}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=["doctor", "run", "status"])
    p.add_argument("--repo", type=Path, default=HOME / "NONE")
    p.add_argument("--kit", type=Path, default=HOME / "ple")
    p.add_argument("--model", default="gemini-3.8-flash")
    p.add_argument("--judge", default="", help="judge model (default: same as --model)")
    p.add_argument("--tasks", help="comma-separated ids; reruns them even if done")
    p.add_argument("--min-left", type=float, default=3.0, help="dollars required before starting a task")
    p.add_argument("--wait", action="store_true")
    p.add_argument("--trace", action="store_true", help="DEBUG_TRACE=1 in the run copy")
    p.add_argument("--fresh", action="store_true", help="forget earlier results")
    p.add_argument("--port", type=int, default=4000)
    p.add_argument("--effort", default="medium", help="doctor only: reasoning_effort for the test call (none = omit)")
    p.add_argument("--max-tokens", type=int, default=8000, help="doctor only: output token limit for the test call")
    a = p.parse_args()
    a.repo, a.kit = a.repo.expanduser().resolve(), a.kit.expanduser().resolve()
    if a.cmd == "status":
        return show()
    kg = Kaggle()
    {"run": run, "doctor": doctor}[a.cmd](a, kg)


if __name__ == "__main__":
    main()
