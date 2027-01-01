"""Deployment helpers require explicit destinations without embedding owner identity."""
from pathlib import Path
import re

V2 = Path(__file__).resolve().parents[2]


def guide(name):
    """The guides sit beside the app here, and in docs/ in the open source copy."""
    return next(path for path in (V2 / name, V2 / "docs" / name) if path.exists()).read_text()


def test_secret_import_requires_explicit_destination_and_keeps_controls():
    source = (V2 / "deploy/import-secret.ps1").read_text()
    for parameter in ("ProjectId", "PersonalAccount"):
        assert re.search(r"\[Parameter\(Mandatory = \$true\)\]\s*\[ValidatePattern\([^\n]+\)\]\s*\[string\]\$" + parameter, source)
    assert "[ValidateSet('GARMIN_PERSONAL_API_KEY', 'ANTHROPIC_API_KEY')]" in source
    for control in ("Read-Host 'Credential' -AsSecureString", "'--data-file=-'", '"--project=$projectId"', '"--account=$personalAccount"', "ZeroFreeBSTR", "CLOUDSDK_CORE_DISABLE_FILE_LOGGING"):
        assert control in source
    assert not re.search(r"\$(?:projectId|personalAccount)\s*=\s*'", source, re.I)


def test_deployment_docs_have_no_literal_owner_email_or_real_demo_claim():
    for name in ("DEPLOY.md", "ARCHITECTURE.md"):
        source = guide(name)
        assert not re.search(r"[\w.+-]+@(?:gmail|hotmail|outlook)\.com", source, re.I)
        assert "uses the real targets" not in source
    deployment = guide("DEPLOY.md")
    assert "ALLOWED_EMAIL=$AllowedEmail" in deployment
    assert "AUTH_REQUIRED=true" in deployment
    assert "--no-allow-unauthenticated" in deployment
    for line in deployment.splitlines():
        if line.startswith("pwsh -File deploy/import-secret.ps1"):
            assert "-ProjectId $ProjectId -PersonalAccount $PersonalAccount" in line


def test_source_auth_support_email_is_a_placeholder_only():
    import json
    from pathlib import Path
    config = json.loads((Path(__file__).resolve().parents[2] / "firebase.json").read_text())
    assert config["auth"]["providers"]["googleSignIn"]["supportEmail"] == "owner@example.invalid"
    assert config["auth"]["providers"]["anonymous"] is False
    assert config["auth"]["providers"]["emailPassword"] is False


def test_checked_in_cloud_templates_have_no_live_destination():
    import json
    config = json.loads((V2 / "firebase.json").read_text())
    assert "location" not in config["firestore"]
    assert all("YOUR_FIREBASE_PROJECT_ID" in uri for uri in config["auth"]["providers"]["googleSignIn"]["authorizedRedirectUris"])
    gateway = json.loads((V2 / "deploy/gateway.template.json").read_text())
    assert gateway["securityDefinitions"]["firebase"]["x-google-audiences"] == "REPLACE_WITH_FIREBASE_PROJECT_ID"
    assert gateway["x-google-backend"]["address"].endswith(".invalid")
