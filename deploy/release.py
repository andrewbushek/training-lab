"""What the Release button runs once every test has passed.

    release.py check   read what is live and confirm each permission; change nothing
    release.py go      prepare everything, then switch Coach, the API, the gateway and the website
    release.py back    switch all four to the version that was live before the last "go"
    release.py undo    put back whatever a failed or cancelled "go" or "back" had switched

Started by .github/workflows/release.yml, which signs gcloud in without a stored
key. RELEASE_SETTINGS is the reviewed destination that setup_release.py saved on
GitHub. Prints steps and results only: never a service's settings, a token or
health data.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from generate_gateway import generate

V2 = Path(__file__).resolve().parents[1]
SITE = V2 / "frontend/out"
STATE = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()) / "training-lab-release.json"
HOSTING = "https://firebasehosting.googleapis.com/v1beta1"
NAMES = {"coach": "Coach", "api": "the API", "gateway": "the gateway", "site": "the website"}
FORWARD = ("coach", "api", "gateway", "site")
# Quickest first, because a cancelled run gets only a few minutes. The gateway comes
# last: the old app doesn't mind a gateway that knows an extra route.
BACKWARD = ("site", "api", "coach", "gateway")
# Routes a release drops on purpose. If the live gateway has any other route that
# this version lacks, the live app holds work that never reached main: stop.
RETIRED_ROUTES: set[str] = set()
NOTE_LIMIT = 255  # Google refuses a website release with a longer message


class Stop(Exception):
    """A reason to stop, in plain words."""


def say(text: str, summary: bool = False) -> None:
    print(text, flush=True)
    if summary and os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as page:
            page.write(text + "\n\n")


def command(*words: str) -> str:
    try:
        done = subprocess.run(words, capture_output=True, text=True)
    except FileNotFoundError:
        raise Stop(f"{words[0]} isn't installed on this computer.") from None
    if done.returncode:
        reason = " ".join(line.strip() for line in done.stderr.splitlines() if line.strip())[-600:]
        raise Stop(f"“{' '.join(words[:4])}” failed: {reason}")
    return done.stdout


def web(method: str, url: str, headers: dict | None = None):
    """Ask without any sign-in, the way a stranger's browser would. Status 0 means no answer."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method=method, headers=headers or {}), timeout=30) as answer:
            return answer.status, answer.headers, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, b""
    except OSError:
        return 0, {}, b""


class Release:
    def __init__(self, settings: dict, headers: dict | None = None):
        self.s = settings
        self.headers = headers or {}
        self.token = None
        os.environ["CLOUDSDK_CORE_SHOULD_PROMPT_TO_ENABLE_API"] = "false"  # setup already did; this account may not

    def gcloud(self, *words: str):
        return json.loads(command("gcloud", *words, "--project", self.s["project"], "--quiet", "--format", "json") or "null")

    def google(self, method: str, url: str, body: dict | None = None, raw: bytes | None = None) -> dict:
        """Call a Google API that gcloud has no command for."""
        self.token = self.token or command("gcloud", "auth", "print-access-token").strip()
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        kind = "application/octet-stream" if raw is not None else "application/json"
        for wait in (2, 6, 15, None):
            request = urllib.request.Request(url, data=data, method=method, headers={**self.headers, "Authorization": f"Bearer {self.token}", "Content-Type": kind})
            try:
                with urllib.request.urlopen(request, timeout=120) as answer:
                    return json.loads(answer.read() or b"{}")
            except urllib.error.HTTPError as error:
                if wait is None or (error.code < 500 and error.code != 429):
                    try:
                        reason = json.loads(error.read())["error"]["message"]
                    except (ValueError, KeyError, TypeError):
                        reason = "no reason given"
                    raise Stop(f"Google refused {method} {url.split('?')[0]} ({error.code}): {reason}") from None
            except OSError as error:
                if wait is None:
                    raise Stop(f"Google didn't answer {method} {url.split('?')[0]}: {error}") from None
            time.sleep(wait)

    # What is live, and whether a release could finish ---------------------------------

    def look(self) -> dict:
        """What is live now: what a release switches away from, and what undo goes back to."""
        live, self.accounts = {}, set()
        for part in ("coach", "api"):
            service = self.gcloud("run", "services", "describe", self.s[part], "--region", self.s["region"])
            live[part] = {row["revisionName"]: row["percent"] for row in service["status"]["traffic"] if row.get("percent")}
            self.accounts.add(service["spec"]["template"]["spec"]["serviceAccountName"])  # setup_release.py makes sure there is one
            say(f"Live now: {NAMES[part]} is {', '.join(live[part])}")
        live["gateway"] = self.gcloud("api-gateway", "gateways", "describe", self.s["gateway"], "--location", self.s["gatewayRegion"])["apiConfig"]
        self.live_routes, self.gateway_account = self.config(live["gateway"])
        self.accounts.add(self.gateway_account)
        released = self.released()
        live["site"], self.note = released["version"]["name"], released.get("message", "")
        say(f"Live now: the gateway is {live['gateway'].split('/')[-1]}, and the website is from {released['releaseTime'][:10]}")
        return live

    def released(self) -> dict:
        """The website release that is live now."""
        return self.google("GET", f"{HOSTING}/sites/{self.s['site']}/releases?pageSize=1")["releases"][0]

    def pack(self, live: dict) -> str:
        """What was live, short enough to keep with the website's release: only the last part of each name."""
        short = {part: {name.removeprefix(f"{self.s[part]}-"): share for name, share in live[part].items()} for part in ("coach", "api")}
        short |= {part: live[part].split("/")[-1] for part in ("gateway", "site")}
        note = json.dumps(short, separators=(",", ":"))
        if len(note) > NOTE_LIMIT:
            raise Stop("The note for going back would be too long for Google, probably because traffic is split over many versions. Nothing was changed.")
        return note

    def unpack(self, note: str, live: dict) -> dict:
        """The full names again. The gateway keeps its API, so the live config says where the earlier one is."""
        short = json.loads(note)
        return {**{part: {f"{self.s[part]}-{name}": share for name, share in short[part].items()} for part in ("coach", "api")},
                "gateway": f"{live['gateway'].split('/configs/')[0]}/configs/{short['gateway']}",
                "site": f"sites/{self.s['site']}/versions/{short['site']}"}

    def config(self, name: str) -> tuple[dict, str]:
        """The routes in one of the gateway's configs, and the account it calls the API with."""
        api, config = name.split("/apis/")[1].split("/configs/")
        made = self.gcloud("api-gateway", "api-configs", "describe", config, "--api", api, "--view", "FULL")
        return json.loads(base64.b64decode(made["openapiDocuments"][0]["document"]["contents"])), made["gatewayServiceAccount"].split("/")[-1]

    def ready(self) -> None:
        """Stop before anything changes if a release would drop live work or couldn't finish."""
        self.routes = generate(self.s["apiAddress"], self.s["project"])
        unknown = self.live_routes["paths"].keys() - self.routes["paths"].keys() - RETIRED_ROUTES
        if unknown:
            raise Stop(f"The live app has routes this version doesn't know ({', '.join(sorted(unknown))}), so it holds work that isn't in main. Merge that first.")
        for path in sorted(self.routes["paths"].keys() - self.live_routes["paths"].keys()):
            say(f"New route: {path}")
        s, project = self.s, f"projects/{self.s['project']}"
        needed = {f"https://run.googleapis.com/v2/{project}/locations/{s['region']}/services/{s[part]}": ["run.services.update"] for part in ("coach", "api")}
        needed |= {f"https://iam.googleapis.com/v1/{project}/serviceAccounts/{account}": ["iam.serviceAccounts.actAs"] for account in self.accounts}
        needed[f"https://artifactregistry.googleapis.com/v1/{project}/locations/{s['region']}/repositories/{s['images'].split('/')[-1]}"] = ["artifactregistry.repositories.uploadArtifacts"]
        needed[f"https://cloudresourcemanager.googleapis.com/v1/{project}"] = ["apigateway.apiconfigs.create", "apigateway.gateways.update", "firebasehosting.sites.update"]
        missing = [f"{permission} on {resource.split('/')[-1]}" for resource, permissions in needed.items()
                   for permission in set(permissions) - set(self.google("POST", f"{resource}:testIamPermissions", {"permissions": permissions}).get("permissions", []))]
        if missing:
            raise Stop(f"This button isn't allowed to do everything yet: {', '.join(sorted(missing))}. Run deploy/setup_release.py again, or wait a few minutes if you just did.")
        if self.open_door():
            raise Stop(f"Not releasing: {self.open_door()}. Make that service private again first.")

    def open_door(self) -> str | None:
        """Google itself must turn away anyone who skips the gateway."""
        status = web("GET", f"{self.s['apiAddress']}/api/health")[0]
        return None if status in (401, 403) else f"the API's own address answers a stranger with {status}, not a refusal"

    # Prepare: slow, and invisible to the live app -------------------------------------

    def push(self, part: str, tag: str) -> str:
        """Send an image that already passed its checks; return the exact copy Google stored."""
        remote = f"{self.s['images']}/{part}"
        command("docker", "tag", f"training-lab-{part}", f"{remote}:{tag}")
        command("docker", "push", "--quiet", f"{remote}:{tag}")
        digests = json.loads(command("docker", "image", "inspect", "--format", "{{json .RepoDigests}}", f"{remote}:{tag}"))
        return next(digest for digest in digests if digest.startswith(f"{remote}@sha256:"))

    def make_config(self, live: str, tag: str) -> str:
        """Make the gateway's new config, or keep the live one when no route changed."""
        if self.routes == self.live_routes:
            return live
        parent, api = live.split("/configs/")[0], live.split("/apis/")[1].split("/configs/")[0]
        document = STATE.with_name("training-lab-gateway.json")
        document.write_text(json.dumps(self.routes, indent=2), encoding="utf-8")
        self.gcloud("api-gateway", "api-configs", "create", f"release-{tag}", "--api", api, "--openapi-spec", str(document), "--backend-auth-service-account", self.gateway_account)
        return f"{parent}/configs/release-{tag}"

    def upload(self) -> str:
        """Upload the built website as a version nobody sees yet."""
        rules = json.loads((V2 / "firebase.json").read_text(encoding="utf-8"))["hosting"]
        config = {"cleanUrls": rules["cleanUrls"], "trailingSlashBehavior": "ADD" if rules["trailingSlash"] else "REMOVE",
                  "headers": [{"glob": rule["source"], "headers": {header["key"]: header["value"] for header in rule["headers"]}} for rule in rules["headers"]]}
        files, packed = {}, {}
        for path in sorted(SITE.rglob("*")):
            name = path.relative_to(SITE)
            if path.is_file() and not any(piece.startswith(".") for piece in name.parts):
                body = gzip.compress(path.read_bytes(), mtime=0)
                files[f"/{name.as_posix()}"] = digest = hashlib.sha256(body).hexdigest()
                packed[digest] = body
        if "/index.html" not in files:
            raise Stop("The website wasn't built, so there is nothing to publish.")
        version = self.google("POST", f"{HOSTING}/sites/{self.s['site']}/versions", {"config": config})["name"]
        listed = list(files.items())
        for start in range(0, len(listed), 1000):
            asked = self.google("POST", f"{HOSTING}/{version}:populateFiles", {"files": dict(listed[start:start + 1000])})
            with ThreadPoolExecutor(8) as pool:
                list(pool.map(lambda digest: self.google("POST", f"{asked['uploadUrl']}/{digest}", raw=packed[digest]), asked.get("uploadRequiredHashes", [])))
        self.google("PATCH", f"{HOSTING}/{version}?update_mask=status", {"status": "FINALIZED"})
        return version

    # Switch: quick, one part at a time, and the same step backwards -------------------

    def switch(self, part: str, to, note: str = "") -> None:
        if part == "site":
            try:
                self.google("POST", f"{HOSTING}/sites/{self.s['site']}/releases?versionName={to}", {"message": note[:NOTE_LIMIT]})
            except Stop:
                if self.released()["version"]["name"] != to:  # Google also refuses a version that is already live, which is fine
                    raise
        elif part == "gateway":
            api, config = to.split("/apis/")[1].split("/configs/")
            self.gcloud("api-gateway", "gateways", "update", self.s["gateway"], "--location", self.s["gatewayRegion"], "--api", api, "--api-config", config)
        else:
            self.gcloud("run", "services", "update-traffic", self.s[part], "--region", self.s["region"], "--to-revisions", ",".join(f"{name}={share}" for name, share in to.items()))

    def problems(self, routes: dict, page: bytes | None) -> list[str]:
        """What a stranger's browser finds wrong with the live app. The gateway passes a
        browser's permission check on to the API, so an answer proves both work."""
        site, gateway, found = self.s["siteAddress"], self.s["gatewayAddress"], []
        status, _, shown = web("GET", f"{site}/")
        if status != 200 or (page is not None and shown != page):
            found.append("the website isn't the new one" if status == 200 else f"the website answers {status}")

        def asked(path: str) -> str | None:
            method = next(name for name in routes["paths"][path] if name not in ("options", "parameters")).upper()
            status, headers, _ = web("OPTIONS", gateway + re.sub(r"\{[^}]+\}", "x", path), {"Origin": site, "Access-Control-Request-Method": method})
            return None if status == 200 and headers.get("Access-Control-Allow-Origin") == site else f"{path} answers {status}"

        with ThreadPoolExecutor(8) as pool:
            found += filter(None, pool.map(asked, routes["paths"]))
        if web("GET", f"{gateway}/api/today")[0] != 401:
            found.append("the gateway doesn't ask a stranger to sign in")
        return found + list(filter(None, [self.open_door()]))

    def works(self, routes: dict, page: bytes | None = None, minutes: float = 6) -> None:
        """Pass, or give up after a while: a change can take a few minutes to reach everywhere."""
        until = time.monotonic() + minutes * 60
        while found := self.problems(routes, page):
            if time.monotonic() > until:
                raise Stop(f"The live app didn't pass its checks: {'; '.join(found[:5])}.")
            time.sleep(10)

    def move(self, order: tuple, live: dict, to: dict, routes: dict, page: bytes | None = None, note: str = "") -> None:
        """Switch whatever differs, then check. Each step is written down first, so undo can reverse it."""
        state = {"live": live, "routes": self.live_routes, "note": self.note, "switched": []}
        for part in order:
            if to[part] != live[part]:
                state["switched"].append(part)
                STATE.write_text(json.dumps(state), encoding="utf-8")
                self.switch(part, to[part], note)
                say(f"Switched: {NAMES[part]}")
        self.works(routes, page)
        STATE.unlink(missing_ok=True)

    # What the button can do ----------------------------------------------------------

    def check(self) -> None:
        self.look()
        self.ready()
        self.works(self.live_routes, minutes=1)
        say("Ready: the live app works, and this button may do every step of a release. Nothing was changed.", summary=True)

    def go(self) -> None:
        STATE.unlink(missing_ok=True)
        live = self.look()
        self.ready()
        note = self.pack(live)
        commit = command("git", "-C", str(V2), "rev-parse", "--short=7", "HEAD").strip()
        tag = f"{commit}-{datetime.now(timezone.utc):%m%d%H%M}"
        say(f"Preparing version {commit}. The live app doesn't change yet.")
        command("gcloud", "auth", "configure-docker", self.s["images"].split("/")[0], "--quiet")
        new = {}
        for part in ("coach", "api"):
            image = self.push(part, tag)
            self.gcloud("run", "deploy", self.s[part], "--image", image, "--region", self.s["region"], "--no-traffic", "--revision-suffix", tag)
            new[part] = {f"{self.s[part]}-{tag}": 100}
            say(f"Ready: {NAMES[part]}")
        new["gateway"] = self.make_config(live["gateway"], tag)
        say("Ready: the gateway" if new["gateway"] != live["gateway"] else "The gateway needs no change")
        new["site"] = self.upload()
        say("Ready: the website")
        # What was live is kept with the website's release, for "back".
        self.move(FORWARD, live, new, self.routes, (SITE / "index.html").read_bytes(), note)
        say(f"Training Lab is live with version {commit}. The website, the gateway and the API answer, and strangers are still refused. "
            "Open the app to check your own data and Coach, because this button can't sign in as you. "
            "If something is wrong, run it again and choose “Go back to the version before”.", summary=True)

    def back(self) -> None:
        STATE.unlink(missing_ok=True)
        live = self.look()
        try:
            earlier = self.unpack(self.note, live)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Stop("There's no earlier version to go back to. Either this button didn't release the live one, or you already went back.") from None
        self.move(BACKWARD, live, earlier, self.config(earlier["gateway"])[0])
        say("Training Lab is back on the version before, and it answers. Your data stays as it is. "
            "Open the app to check. If its pages don't load, put the latest version live again.", summary=True)

    def undo(self) -> None:
        state = json.loads(STATE.read_text(encoding="utf-8"))
        stuck = []
        for part in [part for part in BACKWARD if part in state["switched"]]:
            for wait in (10, 30, 60, 120, None):
                try:
                    self.switch(part, state["live"][part], state["note"])
                    say(f"Put back: {NAMES[part]}")
                    break
                except Stop as reason:
                    if wait is None:
                        stuck.append(f"{NAMES[part]} ({reason})")
                    else:
                        time.sleep(wait)
        if stuck:
            raise Stop(f"Couldn't put back {'; '.join(stuck)}. Open Claude on this repository and ask it to finish going back.")
        self.works(state["routes"], minutes=2)
        STATE.unlink()
        say("That didn't finish, so the app is back to what was live before, and it works.", summary=True)


def main() -> None:
    what = sys.argv[1] if len(sys.argv) == 2 else ""
    if what not in ("check", "go", "back", "undo"):
        raise SystemExit(__doc__)
    if what == "undo" and not STATE.exists():
        return say("Nothing had been switched, so the live app is as it was.", summary=True)
    try:
        getattr(Release(json.loads(os.environ["RELEASE_SETTINGS"])), what)()
    except Stop as reason:
        say(f"::error::{reason}")
        raise SystemExit(1)
    except KeyboardInterrupt:
        say("::error::Cancelled.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
