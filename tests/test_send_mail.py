"""
test_send_mail.py -- `tools/send_mail.py`: preview and send of files under data/safe/ through an SMTP relay.

smtplib.SMTP is a fake that records what it is given; no network.  Settings live in a scratch mail.txt.
"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import smtplib
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import send_mail  # noqa: E402

SECRET = "ROW-CONTENT-NEVER-SHOWN"
CALLS = []  # one dict per fake SMTP


class FakeSMTP:
    offers_tls = True
    refuse = None

    def __init__(self, host, port, timeout=None):
        self.rec = dict(host=host, port=port, timeout=timeout, tls=False, msgs=[])
        CALLS.append(self.rec)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def ehlo(self):
        pass

    def has_extn(self, name):
        return name == "starttls" and self.offers_tls

    def starttls(self, *a, **kw):
        self.rec["tls"] = True

    def send_message(self, msg):
        if self.refuse:
            raise self.refuse
        self.rec["msgs"].append(msg)


def setup(lines=("host=relay.example", "from=a@example.test", "to=b@example.test"), offers_tls=True, refuse=None):
    """A scratch root with data/safe/{mail.txt, last.csv (header + 2 rows)}; fake SMTP installed. Returns the root."""
    root = tempfile.mkdtemp()
    safe = os.path.join(root, "data", "safe")
    os.makedirs(safe)
    with open(os.path.join(safe, "mail.txt"), "w", encoding="utf-8") as f:
        f.write("".join(n + "\n" for n in lines))
    with open(os.path.join(safe, "last.csv"), "w", encoding="utf-8") as f:
        f.write(f"A,B\n1,{SECRET}\n2,x\n")
    CALLS.clear()
    FakeSMTP.offers_tls, FakeSMTP.refuse = offers_tls, refuse
    smtplib.SMTP = FakeSMTP
    return root


def run(root, *argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        send_mail.main(list(argv), root=root)
    return buf.getvalue()


def test_preview_shows_facts_not_content():
    root = setup()
    try:
        out = run(root)
        assert "To: b@example.test" in out and "From: a@example.test" in out, out
        assert "Subject: [pmwb] last.csv " in out, out
        assert os.path.realpath(os.path.join(root, "data", "safe", "last.csv")) in out, out
        assert "data rows: 2" in out and "size:" in out and "last write:" in out, out
        assert out.rstrip().endswith("Preview only. F8 sends."), out
        assert SECRET not in out and "relay.example" not in out
        assert CALLS == []
    finally:
        shutil.rmtree(root)


def test_guards_stop_before_network():
    root = setup()
    try:
        safe = os.path.join(root, "data", "safe")
        outside = os.path.join(root, "outside.csv")
        with open(outside, "w") as f:
            f.write("A\n1\n")
        open(os.path.join(safe, "empty.csv"), "w").close()
        with open(os.path.join(safe, "big.csv"), "wb") as f:
            f.write(b"x" * (send_mail.MAX_FILE + 1))
        for name in ("m1.csv", "m2.csv", "m3.csv"):  # 3 x 8 MB: each fine, together over 20 MB
            with open(os.path.join(safe, name), "wb") as f:
                f.write(b"x" * (8 * 1024 * 1024))
        cases = [(["outside.csv"], "only files under"), ([outside], "only files under"),
                 ([os.path.join("data", "safe", "..", "..", "outside.csv")], "only files under"),
                 ([os.path.join("data", "safe", "missing.csv")], "File not found"),
                 ([os.path.join("data", "safe", "empty.csv")], "File is empty"),
                 ([os.path.join("data", "safe", "big.csv")], "over 10 MB"),
                 ([os.path.join("data", "safe", n) for n in ("m1.csv", "m2.csv", "m3.csv")], "over 20 MB")]
        for paths, want in cases:
            for flag in ([], ["--send"]):
                out = run(root, *paths, *flag)
                assert out.startswith("ERROR: ") and want in out, (paths, out)
                assert CALLS == [] and "Preview only" not in out
    finally:
        shutil.rmtree(root)


def test_send_records_connection_and_attachments():
    root = setup()
    try:
        with open(os.path.join(root, "data", "safe", "note.txt"), "w") as f:
            f.write("hi")
        out = run(root, "--send", "data/safe/last.csv", "data/safe/note.txt")
        assert out.startswith("Sent to b@example.test: [pmwb] last.csv, note.txt "), out
        (c,) = CALLS
        assert (c["host"], c["port"]) == ("relay.example", 25) and c["timeout"] == 60
        assert c["tls"] is True
        (m,) = c["msgs"]
        assert m["From"] == "a@example.test" and m["To"] == "b@example.test"
        parts = [(p.get_filename(), p.get_content_type()) for p in m.iter_attachments()]
        assert parts == [("last.csv", "text/csv"), ("note.txt", "application/octet-stream")], parts
        assert SECRET not in m.get_body().get_content()
    finally:
        shutil.rmtree(root)


def test_starttls_only_when_offered():
    root = setup(offers_tls=False)
    try:
        run(root, "--send")
        assert CALLS[0]["tls"] is False and len(CALLS[0]["msgs"]) == 1
    finally:
        shutil.rmtree(root)


def test_server_refusal_prints_error_only():
    root = setup(refuse=smtplib.SMTPRecipientsRefused({"b@example.test": (550, b"relay denied")}))
    try:
        out = run(root, "--send")
        assert out.startswith("ERROR: SMTPRecipientsRefused") and "relay denied" in out, out
        assert out.count("\n") == 1 and "Sent" not in out
    finally:
        shutil.rmtree(root)


def test_missing_key_or_file_names_the_file():
    mail = lambda root: os.path.join(root, "data", "safe", "mail.txt")
    root = setup(lines=("from=a@example.test", "to=b@example.test"))
    try:
        out = run(root, "--send")
        assert out.startswith("ERROR: ") and "host=" in out and mail(root) in out, out
        os.remove(mail(root))
        out = run(root, "--send")
        assert out.startswith("ERROR: ") and "not found" in out and mail(root) in out, out
        assert CALLS == []
    finally:
        shutil.rmtree(root)
