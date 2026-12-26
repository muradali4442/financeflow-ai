"""Generate private development-only Dex fixtures and independent TLS keys."""

import json
import os
import secrets
import subprocess
import uuid
import bcrypt
from access import COMPANY, DIRECTORY
from storage import private_write


def provision():
    if not COMPANY:
        raise SystemExit("Set FLOW_COMPANY_ID")
    os.umask(0o077)
    root = DIRECTORY
    root.mkdir(parents=True, exist_ok=True)
    identity = root / "dex"
    identity.mkdir()
    for folder, host, san in [
        (root, "localhost", "DNS:localhost"),
        (identity, "127.0.0.1", "IP:127.0.0.1"),
    ]:
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:3072",
                "-nodes",
                "-days",
                "30",
                "-subj",
                "/CN=" + host,
                "-addext",
                "subjectAltName=" + san,
                "-keyout",
                folder / "tls.key",
                "-out",
                folder / "tls.crt",
            ],
            check=True,
            stderr=subprocess.DEVNULL,
        )
    secret = secrets.token_urlsafe(36)
    issuer = "https://127.0.0.1:8556"
    config = dict(
        issuer=issuer,
        storage=dict(type="memory"),
        web=dict(https="0.0.0.0:8556", tlsCert="/lab/tls.crt", tlsKey="/lab/tls.key"),
        oauth2=dict(skipApprovalScreen=True),
        enablePasswordDB=True,
        staticClients=[
            dict(
                id="financeflow",
                name="FinanceFlow",
                secret=secret,
                redirectURIs=["https://localhost:8443/callback"],
            )
        ],
        staticPasswords=[],
    )
    roles = {}
    passwords = {}
    for role in ["analyst", "reviewer", "viewer"]:
        email = role + "@financeflow.invalid"
        password = secrets.token_urlsafe(24)
        passwords[email] = password
        roles[email] = role
        config["staticPasswords"].append(
            dict(
                email=email,
                username=role,
                userID=str(uuid.uuid4()),
                hash=bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
            )
        )
    private_write(identity / "config.json", json.dumps(config))
    private_write(root / "lab-passwords.json", json.dumps(passwords, indent=2))
    private_write(
        root / "oidc.json",
        json.dumps(
            dict(
                issuer=issuer,
                client_id="financeflow",
                client_secret=secret,
                company=COMPANY,
                roles=roles,
            ),
            indent=2,
        ),
    )


if __name__ == "__main__":
    provision()
