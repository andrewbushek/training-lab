"""The Release button: it prepares everything before switching anything, and a release that
doesn't finish leaves the app as it was. Runs against a pretend Google; nothing here is real."""
import base64
import gzip
import importlib
import json
import os
from pathlib import Path
import re

import pytest
import yaml

V2 = Path(__file__).resolve().parents[2]
# The app is in v2/ here, and at the top of the open source copy.
REPO_ROOT = next(folder for folder in (V2, V2.parent) if (folder / ".github").exists())
WORKFLOW = REPO_ROOT / ".github/workflows/release.yml"
SETTINGS = {
    "project": "lab", "region": "here", "coach": "lab-coach", "api": "lab-api", "apiAddress": "https://api.test",
    "gateway": "lab", "gatewayRegion": "here", "gatewayAddress": "https://gateway.test", "images": "here-docker.pkg.dev/lab/builds",
    "site": "lab", "siteAddress": "https://site.test", "webApiKey": "key", "authDomain": "lab.test",
    "provider": "projects/1/locations/global/workloadIdentityPools/training-lab-release/providers/github", "account": "button@lab.test",
}
CONFIGS = "projects/1/locations/global/apis/lab/configs/"
REPO = {"id": 74, "full_name": "someone/training-lab", "owner": {"id": 65}}


class Google:
    """What is live, who may do what, and every change in the order it was made."""

    def __init__(self, routes: dict):
        self.live = {"coach": {"lab-coach-old": 100}, "api": {"lab-api-old": 100}, "gateway": CONFIGS + "old", "site": "sites/lab/versions/old"}
        self.note, self.configs, self.sites = "", {"old": routes}, {"old": b"old page"}
        self.did, self.lacking, self.refuse, self.broken, self.public = [], set(), "", False, False

    def change(self, what: str) -> None:
        if self.refuse and self.refuse in what:
            raise importlib.import_module("release").Stop("refused by the test")
        self.did.append(what)

    def gcloud(self, *words):
        flag = lambda name: words[words.index(name) + 1]
        if "describe" in words and words[0] == "run":
            part = "coach" if words[3] == "lab-coach" else "api"
            private = [{"name": "ALLOWED_EMAIL", "value": "private-marker"}]
            return {"spec": {"template": {"spec": {"serviceAccountName": f"{part}@lab.test", "containers": [{"env": private}]}}},
                    "status": {"traffic": [*({"revisionName": name, "percent": share} for name, share in self.live[part].items()), {"revisionName": "older", "tag": "kept"}]}}
        if words[:3] == ("api-gateway", "gateways", "describe"):
            return {"apiConfig": self.live["gateway"]}
        if words[:3] == ("api-gateway", "api-configs", "describe"):
            document = base64.b64encode(json.dumps(self.configs[words[3]]).encode()).decode()
            return {"openapiDocuments": [{"document": {"contents": document}}], "gatewayServiceAccount": "projects/-/serviceAccounts/gateway@lab.test"}
        if words[:2] == ("run", "deploy"):
            assert "--no-traffic" in words and not any("env" in word or "secret" in word or "unauth" in word for word in words)
            return self.change(f"prepare {words[2]}")
        if words[:3] == ("api-gateway", "api-configs", "create"):
            self.change("prepare gateway")
            self.configs[words[3]] = json.loads(Path(flag("--openapi-spec")).read_text(encoding="utf-8"))
        elif words[:3] == ("run", "services", "update-traffic"):
            part = "coach" if words[3] == "lab-coach" else "api"
            self.change(f"switch {part} {flag('--to-revisions')}")
            self.live[part] = {name: int(share) for name, share in (row.split("=") for row in flag("--to-revisions").split(","))}
        elif words[:3] == ("api-gateway", "gateways", "update"):
            self.change(f"switch gateway {flag('--api-config')}")
            self.live["gateway"] = CONFIGS + flag("--api-config")
        else:
            raise AssertionError(words)

    def google(self, method, url, body=None, raw=None):
        if url.endswith(":testIamPermissions"):
            return {"permissions": [name for name in body["permissions"] if name not in self.lacking]}
        if method == "GET":
            return {"releases": [{"releaseTime": "2030-01-01T00:00:00Z", "message": self.note, "version": {"name": self.live["site"]}}]}
        if url.endswith("/versions"):
            self.rules, self.files, self.sent = body["config"], {}, {}
            return {"name": "sites/lab/versions/new"}
        if url.endswith(":populateFiles"):
            self.files |= body["files"]
            return {"uploadUrl": "https://upload.test", "uploadRequiredHashes": sorted(set(body["files"].values()))}
        if raw is not None:
            self.sent[url.split("/")[-1]] = gzip.decompress(raw)
        elif method == "PATCH":
            self.change("prepare site")
            self.sites["new"] = self.sent[self.files["/index.html"]]
        else:
            version = url.split("versionName=")[1]
            stop = importlib.import_module("release").Stop
            if len(body["message"]) > 255:
                raise stop("Release `message` is too long, must be 255 characters or fewer")
            if version == self.live["site"]:
                raise stop("supplied version is the current active version")
            self.change(f"switch site {version.split('/')[-1]}")
            self.live["site"], self.note = version, body["message"]
        return {}

    def web(self, method, url, headers=None):
        broken = self.broken and "lab-api-old" not in self.live["api"]
        if url == "https://site.test/":
            return 200, {}, self.sites[self.live["site"].split("/")[-1]]
        if url.startswith("https://api.test"):
            return (200 if self.public else 403), {}, b""
        path = url.removeprefix("https://gateway.test")
        known = any(re.fullmatch(re.sub(r"\{[^}]+\}", "[^/]+", route), path) for route in self.configs[self.live["gateway"].split("/")[-1]]["paths"])
        if method == "OPTIONS":
            return (404 if not known else 503 if broken else 200), {"Access-Control-Allow-Origin": headers["Origin"]}, b""
        return 401, {}, b""


@pytest.fixture
def button(tmp_path, monkeypatch):
    """The button, connected to a pretend Google where the version before this one is live."""
    monkeypatch.syspath_prepend(str(V2 / "deploy"))
    monkeypatch.setenv("CLOUDSDK_CORE_SHOULD_PROMPT_TO_ENABLE_API", "")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    release = importlib.import_module("release")
    before = release.generate(SETTINGS["apiAddress"], SETTINGS["project"])
    before["paths"].pop("/api/photos/{photo_id}")
    google = Google(before)
    (tmp_path / "out/_next").mkdir(parents=True)
    for name, text in (("index.html", "new page"), ("_next/app.js", "code"), (".hidden", "never published")):
        (tmp_path / "out" / name).write_text(text, encoding="utf-8")
    ticks = iter(range(0, 10**9, 45))

    def command(*words):
        if words[:3] == ("docker", "image", "inspect"):
            return json.dumps(["elsewhere@sha256:1", words[-1].rsplit(":", 1)[0] + "@sha256:2"])
        return "abc1234\n" if words[0] == "git" else ""

    for name, value in (("command", command), ("web", google.web), ("SITE", tmp_path / "out"), ("STATE", tmp_path / "state.json")):
        monkeypatch.setattr(release, name, value)
    monkeypatch.setattr(release.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(release.time, "monotonic", lambda: next(ticks))
    made = release.Release(dict(SETTINGS))
    made.gcloud, made.google = google.gcloud, google.google
    made.pretend, made.module = google, release
    return made


def test_everything_is_ready_before_anything_switches(button, capsys):
    button.go()
    google = button.pretend
    assert [step.split(" ")[:2] for step in google.did] == [
        ["prepare", "lab-coach"], ["prepare", "lab-api"], ["prepare", "gateway"], ["prepare", "site"],
        ["switch", "coach"], ["switch", "api"], ["switch", "gateway"], ["switch", "site"]]
    assert google.live["site"].endswith("/new") and google.live["gateway"].startswith(CONFIGS + "release-abc1234-")
    assert "/api/photos/{photo_id}" in google.configs[google.live["gateway"].split("/")[-1]]["paths"]
    assert sorted(google.files) == ["/_next/app.js", "/index.html"]
    assert not button.module.STATE.exists()
    said = capsys.readouterr().out
    assert "Training Lab is live" in said and "private-marker" not in said


@pytest.mark.parametrize("step", ["switch coach", "switch api", "switch gateway release", "switch site new", "checks"])
def test_a_release_that_fails_leaves_the_app_as_it_was(button, step):
    google, stop = button.pretend, button.module.Stop
    before, google.note = json.loads(json.dumps(google.live)), "what the live release says"
    google.refuse, google.broken = ("" if step == "checks" else step), step == "checks"
    with pytest.raises(stop):
        button.go()
    google.refuse = ""  # Google recovers, or never minded the way back
    button.undo()
    assert google.live == before and google.note in ("what the live release says", "")
    assert not button.module.STATE.exists()


@pytest.mark.parametrize("step", ["prepare lab-coach", "prepare lab-api", "prepare gateway", "prepare site"])
def test_a_release_that_fails_while_preparing_switches_nothing(button, step):
    button.pretend.refuse = step
    with pytest.raises(button.module.Stop):
        button.go()
    assert not button.module.STATE.exists() and not any(done.startswith("switch") for done in button.pretend.did)


def test_undo_says_so_when_something_is_stuck(button):
    google = button.pretend
    google.broken, google.refuse = True, "switch site old"
    with pytest.raises(button.module.Stop):
        button.go()
    with pytest.raises(button.module.Stop, match="Couldn't put back the website"):
        button.undo()
    assert google.live["api"] == {"lab-api-old": 100} and google.live["coach"] == {"lab-coach-old": 100} and google.live["gateway"] == CONFIGS + "old"


def test_the_gateway_is_left_alone_when_no_route_changed(button):
    google = button.pretend
    google.configs["old"] = button.module.generate(SETTINGS["apiAddress"], SETTINGS["project"])
    button.go()
    assert google.live["gateway"] == CONFIGS + "old" and not any("gateway" in done for done in google.did)


def test_going_back_returns_to_the_version_before_and_only_once(button):
    google = button.pretend
    before = json.loads(json.dumps(google.live))
    with pytest.raises(button.module.Stop, match="no earlier version"):
        button.back()
    button.go()
    button.back()
    assert google.live == before
    with pytest.raises(button.module.Stop, match="no earlier version"):
        button.back()


def test_real_names_fit_in_the_note_and_come_back_whole(button):
    google = button.pretend
    google.live = {
        "coach": {"lab-coach-effort-6522": 40, "lab-coach-abc1234-12311742": 40, "lab-coach-abc1234-12311801": 20}, "api": {"lab-api-effort-6522": 100},
        "gateway": CONFIGS + "training-lab-v2-brief-1210", "site": "sites/lab/versions/0123456789abcdef"}
    google.configs["training-lab-v2-brief-1210"], google.sites["0123456789abcdef"] = google.configs["old"], b"old page"
    before = json.loads(json.dumps(google.live))
    assert len(json.dumps(before, separators=(",", ":"))) > 255  # why the note leaves out what the settings already say
    button.go()
    button.back()
    assert google.live == before


def test_a_note_that_cannot_fit_stops_before_anything_is_prepared(button):
    button.pretend.live["api"] = {f"lab-api-version-{number:02}": 5 for number in range(20)}
    with pytest.raises(button.module.Stop, match="too long"):
        button.go()
    assert button.pretend.did == []


def test_undo_accepts_a_website_that_never_changed(button, capsys):
    google = button.pretend
    google.refuse = "switch site new"
    with pytest.raises(button.module.Stop):
        button.go()
    button.undo()
    assert "Couldn't put back" not in capsys.readouterr().out and not any("switch site" in done for done in google.did)


@pytest.mark.parametrize("problem", ["unknown route", "permission", "public API"])
def test_it_stops_before_changing_anything(button, problem):
    google = button.pretend
    if problem == "unknown route":
        google.configs["old"]["paths"]["/api/from-elsewhere"] = {"get": {}}
    google.lacking = {"apigateway.gateways.update"} if problem == "permission" else set()
    google.public = problem == "public API"
    with pytest.raises(button.module.Stop):
        button.go()
    assert google.did == []


def test_only_checking_changes_nothing(button):
    button.check()
    assert button.pretend.did == []


def test_every_hosting_rule_reaches_the_website(button):
    button.go()
    hosting = json.loads((V2 / "firebase.json").read_text(encoding="utf-8"))["hosting"]
    # The button has to learn any new kind of rule before firebase.json may use it.
    assert set(hosting) == {"public", "ignore", "cleanUrls", "trailingSlash", "headers"} and hosting["public"] == "frontend/out"
    assert button.pretend.rules["cleanUrls"] is True and button.pretend.rules["trailingSlashBehavior"] == "ADD"
    assert [rule["glob"] for rule in button.pretend.rules["headers"]] == ["**", "/_next/static/**"]
    assert button.pretend.rules["headers"][0]["headers"]["X-Frame-Options"] == "DENY"


# The one-time setup ---------------------------------------------------------------

@pytest.fixture
def setup(button, monkeypatch):
    setup = importlib.import_module("setup_release")
    button.accounts, button.ran = {"api@lab.test", "coach@lab.test", "gateway@lab.test"}, []

    def gcloud(*words):
        if "describe" in words:
            raise button.module.Stop("not there yet")
        button.ran.append(words)

    button.gcloud = gcloud
    monkeypatch.setattr(setup, "find", lambda args: (button, REPO))
    monkeypatch.setattr("sys.argv", ["setup_release.py", "--project", "lab", "--account", "owner@example.test"])
    monkeypatch.setenv("CLOUDSDK_CORE_ACCOUNT", "")
    monkeypatch.setenv("SSL_CERT_FILE", "")
    return setup


def test_google_trusts_one_file_on_one_branch_started_by_hand(setup):
    assert setup.trusted(REPO) == (
        "assertion.repository_id == '74' && assertion.repository_owner_id == '65' && assertion.ref == 'refs/heads/main'"
        " && assertion.workflow_ref == 'someone/training-lab/.github/workflows/release.yml@refs/heads/main'"
        " && assertion.event_name == 'workflow_dispatch'")
    assert REPO_ROOT / setup.WORKFLOW == WORKFLOW


def test_setup_grants_only_what_a_release_needs(setup, button):
    grants = {(words[words.index("add-iam-policy-binding") - 1], words[words.index("add-iam-policy-binding") + 1], words[words.index("--role") + 1], words[words.index("--member") + 1])
              for _, commands in setup.steps(button, REPO, "policy.json") for words in commands if "add-iam-policy-binding" in words}
    me = f"serviceAccount:{SETTINGS['account']}"
    pool = "principalSet://iam.googleapis.com/projects/1/locations/global/workloadIdentityPools/training-lab-release/attribute.repository_id/74"
    assert grants == {
        ("service-accounts", SETTINGS["account"], "roles/iam.workloadIdentityUser", pool),
        ("repositories", "training-lab-release", "roles/artifactregistry.writer", me),
        ("services", "lab-coach", "roles/run.developer", me), ("services", "lab-api", "roles/run.developer", me),
        *(("service-accounts", account, "roles/iam.serviceAccountUser", me) for account in ("api@lab.test", "coach@lab.test", "gateway@lab.test")),
        *(("projects", "lab", role, me) for role in ("roles/run.viewer", "roles/apigateway.editor", "roles/firebasehosting.admin")),
    }


@pytest.mark.parametrize("answer", ["no", "", "yes"])
def test_setup_changes_nothing_without_a_typed_yes(setup, button, monkeypatch, answer, capsys):
    saved = []
    monkeypatch.setattr("builtins.input", lambda question: answer)
    monkeypatch.setattr(setup.subprocess, "run", lambda words, input, text: saved.append((words, json.loads(input))) or type("Done", (), {"returncode": 0}))
    setup.main()
    assert "Nothing was changed" in capsys.readouterr().out or answer == "yes"
    assert bool(button.ran) == bool(saved) == (answer == "yes")
    if saved:
        assert saved[0][0] == ["gh", "variable", "set", "RELEASE_SETTINGS", "--repo", "someone/training-lab"] and saved[0][1] == SETTINGS


def test_setup_borrows_the_computers_certificates_only_when_python_has_none(setup, button, monkeypatch, tmp_path):
    """A Mac's python.org Python starts with none, and then every question to Google fails."""
    computers, chosen, used = tmp_path / "computers.pem", tmp_path / "chosen.pem", []
    computers.touch()
    chosen.touch()
    monkeypatch.setattr(setup, "CERTIFICATES", computers)
    monkeypatch.setattr(setup, "find", lambda args: used.append(os.environ["SSL_CERT_FILE"]) or (button, REPO))
    monkeypatch.setattr("builtins.input", lambda question: "no")
    for already in ("", str(chosen)):
        monkeypatch.setenv("SSL_CERT_FILE", already)
        setup.main()
    assert used == [str(computers), str(chosen)]


# The button on GitHub -------------------------------------------------------------

def test_the_button_only_starts_by_hand_and_signs_in_last():
    source = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(source)
    started = workflow[True]  # YAML reads a bare "on" as true
    assert list(started) == ["workflow_dispatch"] and workflow["permissions"] == {}
    test, release = workflow["jobs"]["test"], workflow["jobs"]["release"]
    assert test["permissions"] == {"contents": "read"}
    assert release["permissions"] == {"contents": "read", "id-token": "write"} and release["needs"] == "test"
    # Other people's actions are pinned to an exact copy, and nothing secret is stored or passed around.
    assert all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", step["uses"]) for job in (test, release) for step in job["steps"] if "uses" in step)
    assert "secrets." not in source and all(step["with"]["persist-credentials"] is False for job in (test, release) for step in job["steps"] if "checkout" in step.get("uses", ""))
    # npm and pip packages run before the sign-in. After it, only this repository's own script does.
    steps = release["steps"]
    signed_in = next(index for index, step in enumerate(steps) if "google-github-actions/auth" in step.get("uses", ""))
    assert all("release.py" not in step.get("run", "") for step in steps[:signed_in])
    assert [step["run"] for step in steps[signed_in + 1:]] == ['exec python3 deploy/release.py "$STEP"', "python3 deploy/release.py undo"]
    assert steps[-1]["if"] == "failure() || cancelled()"
    # An untouched form is harmless, and each choice runs the matching command.
    assert started["workflow_dispatch"]["inputs"]["what"]["default"] == "Only check, change nothing"
    choices = json.loads(re.search(r"fromJSON\('(\{.*?\})'\)", steps[signed_in + 1]["env"]["STEP"])[1])
    assert list(choices) == started["workflow_dispatch"]["inputs"]["what"]["options"] and list(choices.values()) == ["go", "back", "check"]
    assert f"inputs.what == '{next(iter(choices))}'" in workflow["env"]["NEW_VERSION"]


def test_release_tools_name_no_real_destination():
    for path in (V2 / "deploy/release.py", V2 / "deploy/setup_release.py", WORKFLOW):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"[\w.+-]+@(?:gmail|hotmail|outlook)\.com|https://[\w-]+\.(?:web\.app|firebaseapp\.com|run\.app|gateway\.dev)", source, re.I)
