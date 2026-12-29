import base64
import io
import re
import subprocess
import tempfile
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path

from pypdf import PdfReader

LOCAL = Path(__file__).parent / "local"


def extract(data):
    if len(data) > 6000000:
        raise ValueError("PDF too large")
    pdf = PdfReader(io.BytesIO(data))
    if len(pdf.pages) > 5:
        raise ValueError("Maximum five pages")
    text = []
    scanned = []
    for n, page in enumerate(pdf.pages, 1):
        content = page.extract_text()
        if not content.strip():
            scanned.append(n)
            with tempfile.TemporaryDirectory() as tmp:
                prefix = tmp + "/page"
                subprocess.run(
                    [
                        "pdftoppm",
                        "-singlefile",
                        "-f",
                        str(n),
                        "-scale-to",
                        "1800",
                        "-png",
                        "-",
                        prefix,
                    ],
                    input=data,
                    check=True,
                    timeout=20,
                )
                content = subprocess.check_output(
                    ["tesseract", prefix + ".png", "stdout", "-l", "eng+deu"],
                    text=True,
                    timeout=30,
                )
        text.append(content)
    body = " ".join(" ".join(text).split())

    def find(pattern):
        m = re.search(pattern, body, re.I)
        return m.group(1) if m else None

    kind = next(
        (
            label
            for label, pat in [
                ("Credit note", r"credit note|gutschrift"),
                ("Receipt", r"receipt|quittung|zahlungsbeleg"),
                ("Invoice", r"invoice|rechnung"),
            ]
            if re.search(pat, body, re.I)
        ),
        "Unknown",
    )
    # Keep line boundaries so transaction IDs cannot consume a currency from the next line.
    number = r"\d+(?:[.,]\d+)*"
    unit = r"(?:USD|EUR|GBP|AED|PKR|€)"
    pattern = rf"(?<![\w.,/-])(?:{unit}[ \t]*{number}|{number}[ \t]*{unit})(?!\w)"
    amounts = list(dict.fromkeys(re.findall(pattern, "\n".join(text), re.I)))
    return dict(
        kind=kind,
        ocr_pages=scanned,
        pages=len(text),
        date=find(r"\b(\d{4}-\d{2}-\d{2}|\d{2}\.\d{2}\.\d{4})\b"),
        invoice=find(r"\b((?:INV|RE|GUT)[-/][A-Z0-9/-]+)"),
        transaction=find(
            r"(?:transaction|transfer|reference|referenz|transaktion|ref)\s*(?:id)?[: #]+([A-Z0-9/-]+)"
        ),
        amount=amounts[0] if len(amounts) == 1 else None,
        amount_candidates=amounts[:8],
        excerpt=body[:750],
    )


def gmail(interactive=True):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    LOCAL.mkdir(mode=0o700, exist_ok=True)
    path = LOCAL / "token.json"
    scopes = [
        "https://www.googleapis.com/auth/gmail." + s for s in ("readonly", "send")
    ]
    creds = (
        Credentials.from_authorized_user_file(str(path), scopes)
        if path.exists()
        else None
    )
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds or not creds.valid:
        if not interactive:
            raise ValueError("Reconnect Gmail manually")
        if not (LOCAL / "credentials.json").is_file():
            raise SystemExit(
                f"Save a Google Desktop OAuth client JSON to {LOCAL / 'credentials.json'} and retry."
            )
        creds = InstalledAppFlow.from_client_secrets_file(
            str(LOCAL / "credentials.json"), scopes
        ).run_local_server(port=0)
    path.write_text(creds.to_json())
    path.chmod(0o600)
    return build("gmail", "v1", credentials=creds).users().messages()


def parse_reply(raw, row):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    senders = msg.get_all("From", [])
    subjects = msg.get_all("Subject", [])
    if len(senders) != 1 or len(subjects) != 1 or senders[0].defects:
        return
    addresses = senders[0].addresses
    if (
        len(addresses) != 1
        or addresses[0].addr_spec.casefold() != row["email"].casefold()
    ):
        return
    if not re.search(
        r"(?<![\w/-])" + re.escape(row["ref"]) + r"(?![\w/-])", str(subjects[0])
    ):
        return
    part = msg.get_body(preferencelist=("plain",))
    text = part.get_content() if part else "Manual review required for HTML email"
    return text.split("\n>")[0].strip()[:3000] or "Review empty message"


def latest(api, row):
    if not row.get("email"):
        return
    q = "in:inbox from:" + row["email"] + ' subject:"' + row["ref"] + '"'
    for m in api.list(userId="me", q=q, maxResults=5).execute().get("messages", []):
        raw = api.get(userId="me", id=m["id"], format="raw").execute()["raw"]
        body = parse_reply(base64.urlsafe_b64decode(raw), row)
        if body:
            return m["id"], body


def send(api, row):
    msg = EmailMessage()
    msg["To"] = row["email"]
    if (
        len(msg["To"].addresses) != 1
        or msg["To"].addresses[0].addr_spec != row["email"]
    ):
        raise ValueError("Check recipient")
    msg["Subject"] = "Payment reminder " + row["ref"]
    msg.set_content(row["note"])
    encoded = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    return api.send(userId="me", body={"raw": encoded}).execute()["id"]
