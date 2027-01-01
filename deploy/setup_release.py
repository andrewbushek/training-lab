"""One-time setup, so the Release button on GitHub can put Training Lab live.

Run it once as the Google project's owner, with gh signed in to GitHub:

    python3 deploy/setup_release.py --project PROJECT_ID --account OWNER_EMAIL

It looks first, prints everything it wants to change, and waits for a typed "yes".
Running it again is safe. It makes no key or password: Google is told to trust one
workflow file, on the main branch of this one repository, started by hand.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import ssl
import subprocess
import tempfile
import time
from pathlib import Path

from generate_gateway import generate
from release import HOSTING, V2, Release, Stop, command, say

NAME = "training-lab-release"
WORKFLOW = ".github/workflows/release.yml"
BRANCH = "refs/heads/main"
CLAIMS = ("repository_id", "repository_owner_id", "ref", "workflow_ref", "event_name")
# A Mac's python.org Python starts out trusting nobody, so it borrows the Mac's own list.
CERTIFICATES = Path("/etc/ssl/cert.pem")
# Builds are kept so a release can be undone; three are plenty, and storage isn't free.
KEEP_THREE = [
    {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"tagState": "any", "olderThan": "7d"}},
    {"name": "keep-three", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 3}},
]


def trusted(repo: dict) -> str:
    """The only thing Google accepts. Numbers, because a freed-up name can be taken by someone else."""
    wanted = (str(repo["id"]), str(repo["owner"]["id"]), BRANCH, f"{repo['full_name']}/{WORKFLOW}@{BRANCH}", "workflow_dispatch")
    return " && ".join(f"assertion.{claim} == '{value}'" for claim, value in zip(CLAIMS, wanted))


def only(found: list, what: str, flag: str):
    if len(found) != 1:
        raise Stop(f"Found {len(found)} {what}; name the right one with {flag}.")
    return found[0]


def find(args) -> tuple[Release, dict]:
    """Read the reviewed destination from what is live, instead of asking for a dozen names."""
    google = Release({"project": args.project}, {"x-goog-user-project": args.project})
    services = google.gcloud("run", "services", "list")
    named = lambda name, ending: [row for row in services if row["metadata"]["name"] == name or (not name and row["metadata"]["name"].endswith(ending))]
    api = only(named(args.api, "-api"), "API services", "--api")
    coach = only(named(args.coach, "-coach"), "Coach services", "--coach")
    region = api["metadata"]["labels"]["cloud.googleapis.com/location"]
    for row in (api, coach):
        if not row["spec"]["template"]["spec"].get("serviceAccountName") or row["metadata"]["labels"]["cloud.googleapis.com/location"] != region:
            raise Stop(f"{row['metadata']['name']} needs its own service account, in the same region as the other service. See DEPLOY.md.")
    gateway = only([row for row in google.gcloud("api-gateway", "gateways", "list") if args.gateway in ("", row["name"].split("/")[-1])], "gateways", "--gateway")
    site = only([row for row in google.google("GET", f"{HOSTING}/projects/{args.project}/sites")["sites"] if args.site in ("", row["name"].split("/")[-1])], "websites", "--site")
    apps = google.google("GET", f"https://firebase.googleapis.com/v1beta1/projects/{args.project}/webApps").get("apps", [])
    app = only([row for row in apps if args.web_app in ("", row["appId"])], "Firebase web apps", "--web-app")
    web = google.google("GET", f"https://firebase.googleapis.com/v1beta1/{app['name']}/config")
    number = google.gcloud("projects", "describe", args.project)["projectNumber"]
    google.s |= {
        "provider": f"projects/{number}/locations/global/workloadIdentityPools/{NAME}/providers/github",
        "account": f"{NAME}@{args.project}.iam.gserviceaccount.com",
        "region": region, "coach": coach["metadata"]["name"], "api": api["metadata"]["name"],
        "gateway": gateway["name"].split("/")[-1], "gatewayRegion": gateway["name"].split("/")[3], "gatewayAddress": f"https://{gateway['defaultHostname']}",
        "images": f"{region}-docker.pkg.dev/{args.project}/{NAME}",
        "site": site["name"].split("/")[-1], "siteAddress": site["defaultUrl"], "webApiKey": web["apiKey"], "authDomain": web["authDomain"],
    }
    google.look()
    google.s["apiAddress"] = google.live_routes["x-google-backend"]["address"]
    made = generate(google.s["apiAddress"], args.project)
    changed = [key for key in made if key != "paths" and made[key] != google.live_routes.get(key)]
    if changed:
        say(f"Note: the live gateway's {', '.join(changed)} isn't what this repository makes. The first release would replace it.")
    origin = re.search(r"github\.com[:/]([^/]+/[^/]+?)(\.git)?$", command("git", "-C", str(V2), "remote", "get-url", "origin").strip())
    return google, json.loads(command("gh", "api", f"repos/{origin.group(1)}"))


def steps(google: Release, repo: dict, policy: str) -> list[tuple[str, list[list[str]]]]:
    """Every change, in plain words, with its commands. A "create" is skipped when the thing exists."""
    s, member = google.s, ["--member", f"serviceAccount:{google.s['account']}"]
    pool = s["provider"].split("/providers/")[0]
    provider = ["github", "--location", "global", "--workload-identity-pool", NAME, "--issuer-uri", "https://token.actions.githubusercontent.com",
                "--attribute-mapping", ",".join(["google.subject=assertion.sub", *(f"attribute.{claim}=assertion.{claim}" for claim in CLAIMS)]),
                "--attribute-condition", trusted(repo)]
    return [
        ("Turn on the Google services this needs. They cost nothing.",
         [["services", "enable", *(f"{name}.googleapis.com" for name in ("iam", "iamcredentials", "sts", "cloudresourcemanager", "artifactregistry"))]]),
        (f"Add an account called {NAME}. It has no key and no password.",
         [["iam", "service-accounts", "create", NAME, "--display-name", "Training Lab release button"]]),
        (f"Let only one thing use that account: {WORKFLOW} on main of {repo['full_name']}, started by hand.",
         [["iam", "workload-identity-pools", "create", NAME, "--location", "global", "--display-name", "Training Lab release button"],
          ["iam", "workload-identity-pools", "providers", "create-oidc", *provider],
          ["iam", "service-accounts", "add-iam-policy-binding", s["account"], "--role", "roles/iam.workloadIdentityUser", "--member", f"principalSet://iam.googleapis.com/{pool}/attribute.repository_id/{repo['id']}"]]),
        ("Add a place for its server builds. Old ones are deleted; the last three stay. Expect about 10 cents a month.",
         [["artifacts", "repositories", "create", NAME, "--location", s["region"], "--repository-format", "docker", "--description", "Training Lab builds from the release button"],
          ["artifacts", "repositories", "set-cleanup-policies", NAME, "--location", s["region"], "--policy", policy, "--no-dry-run"],
          ["artifacts", "repositories", "add-iam-policy-binding", NAME, "--location", s["region"], "--role", "roles/artifactregistry.writer", *member]]),
        (f"Let it put new versions live: {s['coach']}, {s['api']}, the gateway {s['gateway']} and the website {s['site']}. "
         "It can't open your secrets or change who has access. But the code it puts live can read your data, so guard your GitHub sign-in.",
         [*(["run", "services", "add-iam-policy-binding", s[part], "--region", s["region"], "--role", "roles/run.developer", *member] for part in ("coach", "api")),
          *(["iam", "service-accounts", "add-iam-policy-binding", account, "--role", "roles/iam.serviceAccountUser", *member] for account in sorted(google.accounts)),
          *(["projects", "add-iam-policy-binding", s["project"], "--condition", "None", "--role", role, *member] for role in ("roles/run.viewer", "roles/apigateway.editor", "roles/firebasehosting.admin"))]),
    ]


def apply(google: Release, words: list[str]) -> None:
    """Run one change. Skip a create that is already done, and wait for Google to notice what is new."""
    if "create" in words or "create-oidc" in words:
        verb = next(word for word in words if word.startswith("create"))
        group, rest = words[:words.index(verb)], words[words.index(verb) + 1:]
        where = [word for flag in ("--location", "--workload-identity-pool") if flag in rest for word in (flag, rest[rest.index(flag) + 1])]
        try:
            made = google.gcloud(*group, "describe", google.s["account"] if group[-1] == "service-accounts" else rest[0], *where)
        except Stop:
            made = None
        if made and made.get("state") == "DELETED":  # switched off less than 30 days ago
            google.gcloud(*group, "undelete", rest[0], *where)
        if made and verb == "create":
            return
        if made:
            words = [*group, "update-oidc", *rest]
    for wait in (5, 10, 20, 40, 60, None):
        try:
            return google.gcloud(*words)
        except Stop as reason:
            if wait is None or not re.search("does not exist|not.found|has not been used", str(reason), re.I):
                raise
            time.sleep(wait)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", required=True, help="the Google project Training Lab runs in")
    parser.add_argument("--account", required=True, help="the Google account that owns it, already signed in to gcloud")
    for flag, what in (("--api", "API service"), ("--coach", "Coach service"), ("--gateway", "gateway"), ("--site", "Hosting site"), ("--web-app", "Firebase web app")):
        parser.add_argument(flag, default="", help=f"only if there is more than one {what}")
    parser.add_argument("--plan", action="store_true", help="print the plan and stop")
    args = parser.parse_args()
    os.environ["CLOUDSDK_CORE_ACCOUNT"] = args.account  # for this run only; the computer's own gcloud settings stay as they are
    if not ssl.get_default_verify_paths().cafile and CERTIFICATES.exists():
        os.environ["SSL_CERT_FILE"] = str(CERTIFICATES)
    try:
        google, repo = find(args)
        with tempfile.TemporaryDirectory() as folder:
            policy = Path(folder) / "keep-three.json"
            policy.write_text(json.dumps(KEEP_THREE), encoding="utf-8")
            plan = steps(google, repo, str(policy))
            say("\nThis lets the Release button on GitHub put Training Lab live. It will:\n")
            for number, (text, _) in enumerate(plan, 1):
                say(f"  {number}. {text}")
            say(f"  {len(plan) + 1}. Save your app's names and addresses on GitHub, as RELEASE_SETTINGS. Nothing in it is secret.\n")
            if args.plan or input('Type "yes" to do this: ').strip().lower() != "yes":
                return say("Nothing was changed.")
            for number, (_, commands) in enumerate(plan, 1):
                for words in commands:
                    apply(google, words)
                say(f"  {number}. Done")
        value = json.dumps(google.s)
        if subprocess.run(["gh", "variable", "set", "RELEASE_SETTINGS", "--repo", repo["full_name"]], input=value, text=True).returncode:
            say("\nGitHub didn't save the settings. Do it by hand: on GitHub, open Settings, Secrets and variables, Actions, "
                f"Variables, New repository variable. Name it RELEASE_SETTINGS and paste this:\n\n{value}")
        say("\nReady. Google needs about five minutes to notice. Then, on GitHub: Actions, Release, Run workflow. "
            "Start with “Only check, change nothing”.")
    except Stop as reason:
        raise SystemExit(f"Stopped: {reason}")


if __name__ == "__main__":
    main()
