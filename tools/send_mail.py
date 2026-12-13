"""Mail files from data/safe/ through the work SMTP relay.  F7 in Helix previews, F8 sends.

    .\\.venv\\Scripts\\python.exe tools\\send_mail.py [paths...] [--send]

Default path data/safe/last.csv (repo-relative).  Without --send it only previews: guards, then to, from, subject and per
file the full path, size, data rows (.csv) and last write time.  With --send the same guards run, then the files go as
attachments; the body is the preview, nothing from inside the files.  Review the preview before sending.

Settings are tokens in data/safe/names.csv (read by run_sql.names): {{V18}} SMTP host, {{V19}} from, {{V20}} to.  Port 25,
STARTTLS when the server offers it, no login.  Guards, all before any network: each file exists, is not empty, lies under
data/safe/, is at most 10 MB, and all together at most 20 MB.

Always exits 0 and writes only to stdout, for the reason given in run_sql.py (Helix's :sh hides a failing command's output).
"""
from __future__ import annotations

import argparse
import datetime
import os
import smtplib
import sys
import traceback
from email.message import EmailMessage

import run_sql  # same folder: python puts the script's folder on sys.path

PORT = 25
MAX_FILE, MAX_ALL = 10 * 1024 * 1024, 20 * 1024 * 1024
HOST, FROM, TO = "V18", "V19", "V20"


def settings(names_path):
    """(host, from, to) from names.csv, or raises ValueError naming the missing token and the file."""
    real = run_sql.names(names_path)
    got = []
    for tok in (HOST, FROM, TO):
        if not real.get(tok):
            raise ValueError(f"no row in {names_path} for {{{{{tok}}}}} (SMTP host V18, from address V19, to address V20). "
                             "Update it from the latest email.")
        got.append(real[tok].strip())
    return tuple(got)


def collect(paths, root):
    """[(full path, size)] once every guard passes, else raises ValueError."""
    safe = os.path.normcase(os.path.realpath(os.path.join(root, "data", "safe"))) + os.sep
    files, total = [], 0
    for p in paths:
        full = os.path.realpath(os.path.join(root, p))  # an absolute p wins over root
        if not os.path.normcase(full).startswith(safe):
            raise ValueError(f"Refusing {full}: only files under {safe.rstrip(os.sep)} may be sent.")
        if not os.path.isfile(full):
            raise ValueError(f"File not found: {full}")
        size = os.path.getsize(full)
        if size == 0:
            raise ValueError(f"File is empty: {full}")
        if size > MAX_FILE:
            raise ValueError(f"File is over 10 MB ({size / 1048576:.1f} MB): {full}")
        files.append((full, size))
        total += size
    if total > MAX_ALL:
        raise ValueError(f"Files together are over 20 MB ({total / 1048576:.1f} MB).")
    return files


def describe(full, size):
    """The preview block for one file: path, size, data rows (.csv), last write time."""
    lines = [full, f"  size: {size / 1024:.1f} KB"]
    if full.lower().endswith(".csv"):
        with open(full, "rb") as f:
            lines.append(f"  data rows: {max(sum(1 for _ in f) - 1, 0)}")
    lines.append("  last write: " + datetime.datetime.fromtimestamp(os.path.getmtime(full)).strftime("%Y-%m-%d %H:%M"))
    return "\n".join(lines)


def build(frm, to, subject, body, files):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = frm, to, subject
    msg.set_content(body)
    for full, _ in files:
        kind = "text/csv" if full.lower().endswith(".csv") else "application/octet-stream"
        with open(full, "rb") as f:
            msg.add_attachment(f.read(), maintype=kind.split("/")[0], subtype=kind.split("/")[1], filename=os.path.basename(full))
    return msg


def main(argv, root=None, names_path=None, now=None):
    """Prints the preview, or sends and prints the result.  Returns nothing; every failure is an `ERROR: ...` line."""
    root = root or run_sql.ROOT
    names_path = names_path or os.path.join(root, "data", "safe", "names.csv")
    ap = argparse.ArgumentParser(prog="send_mail.py")
    ap.add_argument("paths", nargs="*", default=[os.path.join("data", "safe", "last.csv")])
    ap.add_argument("--send", action="store_true")
    args = ap.parse_args(argv)
    try:
        host, frm, to = settings(names_path)
        files = collect(args.paths, root)
    except ValueError as e:
        print(f"ERROR: {e}")
        return
    stamp = (now or datetime.datetime.now()).strftime("%Y-%m-%d %H:%M")
    subject = "[pmwb] " + ", ".join(os.path.basename(f) for f, _ in files) + " " + stamp
    body = "\n\n".join(describe(*f) for f in files) + "\n"
    if not args.send:
        print(f"To: {to}\nFrom: {frm}\nSubject: {subject}\n\n{body}\nPreview only. F8 sends.")
        return
    msg = build(frm, to, subject, body, files)
    try:
        with smtplib.SMTP(host, PORT, timeout=60) as s:
            s.ehlo()
            if s.has_extn("starttls"):
                s.starttls()  # ponytail: certificate not verified (smtplib default); pass an ssl context if the relay needs it
                s.ehlo()
            s.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:  # SMTPRecipientsRefused is an SMTPException
        print(f"ERROR: {type(e).__name__}: {e}")
        return
    print(f"Sent to {to}: {subject}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr = sys.stdout
    try:
        main(sys.argv[1:])
    except BaseException:  # ponytail: exit 0 with the traceback printed, or Helix's :sh shows only "status 1"
        traceback.print_exc(file=sys.stdout)
