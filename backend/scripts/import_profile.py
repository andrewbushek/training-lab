"""Create one private GCP profile from an explicitly reviewed local JSON file.

Dry-run is the default and never contacts Google. Run from backend with the
repository environment, after verifying project, UID, payload digest and permission.
"""
from __future__ import annotations
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.domain.profile import ProfileImport, normalized_profile_patch
from app.store.profiles import ProfileExists, ProfileStore, profile_key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--uid", required=True)
    parser.add_argument("--expected-email", required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    raw = args.file.read_bytes()
    if len(raw) > 32768 or sha256(raw).hexdigest() != args.expected_sha256:
        raise SystemExit("Import size or reviewed payload digest does not match.")
    try:
        payload = ProfileImport.model_validate_json(raw)
        patch = normalized_profile_patch(payload.athlete)
        destination = "profiles/" + profile_key(args.uid)
    except Exception:
        raise SystemExit("Import schema or UID is invalid; no data was written.") from None
    print(json.dumps({"project": args.project, "document": destination,
                      "schemaVersion": 1, "fields": sorted(patch), "sha256": args.expected_sha256,
                      "mode": "write" if args.write else "dry-run"}))
    if not args.write:
        return
    # Verify the intended Firebase identity in the same project before writing.
    # This does not create a user, credential, grant or public signup route.
    import firebase_admin
    from firebase_admin import auth
    from google.cloud import firestore
    try:
        app = firebase_admin.initialize_app(options={"projectId": args.project}, name="profile-import")
        user = auth.get_user(args.uid, app=app)
        if user.disabled or not user.email_verified or (user.email or "").lower() != args.expected_email.lower() or not any(provider.provider_id == "google.com" for provider in user.provider_data):
            raise ValueError("Identity mismatch")
    except Exception:
        raise SystemExit("The intended verified Google account could not be confirmed; no profile was written.") from None
    profiles = ProfileStore(SimpleNamespace(db=firestore.Client(project=args.project)))
    try:
        profiles.update(args.uid, patch, create_only=True)
    except ProfileExists:
        raise SystemExit("Destination already exists; nothing was overwritten.") from None
    except Exception:
        raise SystemExit("Import failed; inspect destination state before retrying. No profile values are printed.") from None
    print("Profile created. Legacy records were not deleted.")


if __name__ == "__main__":
    main()
