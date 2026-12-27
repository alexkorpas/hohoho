import argparse
import base64
import glob
import json
import os
import random
import re
import smtplib
import sys
import zlib
from collections import defaultdict
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from html.parser import HTMLParser

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465
MAX_DRAW_ATTEMPTS = 200_000
HISTORY_HEADER = "SECRET SANTA DRAW HISTORY v1 - encoded so that opening this file does not reveal any draw. Do not edit."
PLACEHOLDER = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


# ---------------------------------------------------------------- helpers

# Print an error (and any details) and stop
def fail(title, details=()):
    print(f"Error: {title}", file=sys.stderr)
    for detail in details:
        print(f"  - {detail}", file=sys.stderr)
    sys.exit(1)

# Ask a question on the terminal; no input (e.g. not a terminal) counts as an empty answer
def ask(question):
    try:
        return input(question).strip().lower()
    except EOFError:
        print()
        return ""

# Show what is about to be sent and stop unless the user types "yes"
def confirm_sending(lines):
    print()
    for line in lines:
        print(line)
    if ask("Type 'yes' to send: ") != "yes":
        print("Cancelled. Nothing was sent.")
        sys.exit(1)

def read_text(path, what):
    try:
        with open(path, "r", encoding="utf-8") as file:
            return file.read()
    except FileNotFoundError:
        fail(f"{what} not found: {path}")
    except OSError as e:
        fail(f"could not read {what} {path}: {e}")

# Read KEY=VALUE lines, skipping blanks and # comments
def load_env_file(path, what):
    values = {}
    for line in read_text(path, what).splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values

def config_flag(config, key, default):
    value = config.get(key, "").lower()
    if not value:
        return default
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    fail(f"{key} in the config file must be true or false, not '{config[key]}'")


# ---------------------------------------------------------------- credentials

def load_credentials(credentials_file):
    credentials = load_env_file(credentials_file, "credentials file")
    missing = [key for key in ("GMAIL_USER", "GMAIL_PASSWORD") if not credentials.get(key)]
    if missing:
        fail(f"credentials in {credentials_file}", [f"{key} is missing or empty" for key in missing])
    return credentials["GMAIL_USER"], credentials["GMAIL_PASSWORD"]

# Open a logged-in Gmail connection
def smtp_login(gmail_user, gmail_password):
    try:
        server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30)
    except (smtplib.SMTPException, OSError) as e:
        fail("Gmail login", [f"could not connect to {SMTP_HOST}: {e}"])
    try:
        server.login(gmail_user, gmail_password)
    except smtplib.SMTPAuthenticationError as e:
        server.close()
        fail("Gmail login", [f"Gmail rejected the login for {gmail_user}: {e.smtp_code} {e.smtp_error.decode(errors='replace')}",
                             "Use a 16-character App Password, not your normal Gmail password."])
    except (smtplib.SMTPException, OSError) as e:
        server.close()
        fail("Gmail login", [f"could not log into {SMTP_HOST}: {e}"])
    return server

# Log in without sending anything, to prove the credentials work
def verify_credentials(gmail_user, gmail_password):
    server = smtp_login(gmail_user, gmail_password)
    try:
        server.quit()
    except (smtplib.SMTPException, OSError):
        pass


# ---------------------------------------------------------------- participants

# Report a trailing comma (common hand-editing mistake) with its line number
def trailing_comma_hint(text):
    match = re.search(r",(\s*)[\]}]", text)
    if not match:
        return []
    line = text.count("\n", 0, match.start()) + 1
    return [f"line {line} has a comma right before a closing ] or }}, which JSON does not allow"]

# Check ids are unique, every participant has an email, and exclusions only name known ids
def validate_participants(data):
    errors = []
    seen = set()
    for index, person in enumerate(data["participants"], start=1):
        if not isinstance(person, dict) or "id" not in person:
            errors.append(f"participant #{index} has no 'id'")
            continue
        pid = str(person["id"])
        if pid in seen:
            errors.append(f"id '{pid}' is used by more than one participant")
        seen.add(pid)
        email = str(person.get("email", "")).strip()
        if not email:
            errors.append(f"'{pid}' has no email")
        elif "@" not in email or " " in email:
            errors.append(f"'{pid}' has an invalid email: '{email}'")
    for index, exclusion in enumerate(data.get("exclusions", []), start=1):
        for role in ("giver", "receiver"):
            if role not in exclusion:
                errors.append(f"exclusion #{index} has no '{role}'")
            elif str(exclusion[role]) not in seen:
                errors.append(f"exclusion #{index}: {role} '{exclusion[role]}' is not a participant id")
    return errors

# Load participants (as {id: info}) and exclusions (as a set of (giver, receiver))
def load_participants(file_path):
    text = read_text(file_path, "participants file")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        fail(f"{file_path} is not valid JSON", [f"line {e.lineno}, column {e.colno}: {e.msg}"] + trailing_comma_hint(text))
    if not isinstance(data, dict) or not isinstance(data.get("participants"), list):
        fail(f"{file_path} must contain a \"participants\" list")
    errors = validate_participants(data)
    if errors:
        fail(f"participants in {file_path}", errors)
    participants = {str(p["id"]): p for p in data["participants"]}
    exclusions = set()
    for exclusion in data.get("exclusions", []):
        giver, receiver = str(exclusion["giver"]), str(exclusion["receiver"])
        exclusions.add((giver, receiver))
        if exclusion.get("bidirectional", True):
            exclusions.add((receiver, giver))
    return participants, exclusions

# Shared addresses can be on purpose (someone reads the email for another person), so only warn
def check_shared_emails(participants):
    by_email = defaultdict(list)
    for pid, person in participants.items():
        by_email[str(person["email"]).strip().lower()].append(pid)
    shared = {email: ids for email, ids in by_email.items() if len(ids) > 1}
    if not shared:
        return
    print("Warning: some participants share an email address, so that inbox will see all of their assignments:")
    for email, ids in shared.items():
        print(f"  - {email}: {', '.join(ids)}")
    if ask("Continue anyway? [y/N] ") not in ("y", "yes"):
        fail("stopped because of shared email addresses")


# ---------------------------------------------------------------- template and email

# Every placeholder must be known, and every participant must have the field it needs
def check_template(template, participants):
    errors = []
    for name in sorted(set(PLACEHOLDER.findall(template))):
        if name == "SENDER_NAME":
            continue
        role, _, field = name.partition("_")
        if role not in ("GIVER", "RECEIVER") or not field:
            errors.append(f"{{{{{name}}}}} is not a known placeholder (use GIVER_<FIELD>, RECEIVER_<FIELD> or SENDER_NAME)")
            continue
        lacking = [pid for pid, person in participants.items() if field not in {key.upper() for key in person}]
        if lacking:
            errors.append(f"{{{{{name}}}}} needs the field '{field.lower()}', which is missing for: {', '.join(lacking)}")
    return errors

def render_email(template, giver, receiver, sender_name):
    values = {"SENDER_NAME": sender_name}
    values.update({f"GIVER_{key.upper()}": str(value) for key, value in giver.items()})
    values.update({f"RECEIVER_{key.upper()}": str(value) for key, value in receiver.items()})
    return PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)

# Plain-text version of the HTML email, for mail apps that do not show HTML (and for spam filters)
class _TextExtractor(HTMLParser):
    BLOCK_TAGS = {"p", "br", "div", "h1", "h2", "h3", "h4", "li", "tr", "table", "ul", "ol"}
    SKIP_TAGS = {"head", "title", "style", "script"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP_TAGS:
            self.skipping += 1
        elif tag in self.BLOCK_TAGS:
            self.parts.append("\n- " if tag == "li" else "\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP_TAGS:
            self.skipping = max(0, self.skipping - 1)
        elif tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipping:
            self.parts.append(re.sub(r"\s+", " ", data))

def html_to_text(html):
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    lines = [line.strip() for line in "".join(parser.parts).splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"

def build_message(gmail_user, sender_name, receiver_email, subject, html):
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name, gmail_user))
    msg["To"] = receiver_email
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=gmail_user.rpartition("@")[2] or None)
    msg.set_content(html_to_text(html))
    msg.add_alternative(html, subtype="html")
    return msg


# ---------------------------------------------------------------- draw history (encoded files)

# Every execution that makes a draw writes its own history file next to the participants file:
# participants_dad.json -> participants_dad_2026-12-27_11-30-23.history

def timestamp():
    return datetime.now().isoformat(timespec="seconds")

def new_history_path(participants_file, created):
    base = f"{os.path.splitext(participants_file)[0]}_{created.replace('T', '_').replace(':', '-')}"
    path, n = base + ".history", 2
    while os.path.exists(path):
        path, n = f"{base}-{n}.history", n + 1
    return path

def load_history(path):
    if not os.path.exists(path):
        fail(f"history file not found: {path}")
    lines = read_text(path, "draw history").splitlines()
    try:
        if not lines or not lines[0].startswith("SECRET SANTA DRAW HISTORY"):
            raise ValueError("unknown header")
        entry = json.loads(zlib.decompress(base64.b64decode("".join(lines[1:]))).decode("utf-8"))
        if not isinstance(entry.get("pairs"), dict):
            raise ValueError("no draw in it")
        return entry
    except (ValueError, zlib.error) as e:
        fail(f"the history file {path} is damaged or in an old format ({e})")

# Encode (compress + base64) so that cat/less on the file shows nothing readable; write atomically
def save_history(path, entry):
    payload = base64.b64encode(zlib.compress(json.dumps(entry, ensure_ascii=False).encode("utf-8"), 9)).decode("ascii")
    body = "\n".join(payload[i:i + 76] for i in range(0, len(payload), 76))
    temp_path = path + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as file:
        file.write(HISTORY_HEADER + "\n" + body + "\n")
    os.replace(temp_path, path)

# All saved draws of a participants file, oldest first, as (path, entry)
def draws_for(participants_file):
    stem = os.path.splitext(participants_file)[0]
    found = []
    for path in glob.glob(glob.escape(stem) + "_*.history"):
        entry = load_history(path)
        if entry.get("participants_file") == os.path.basename(participants_file):
            found.append((path, entry))
    return sorted(found, key=lambda item: item[1]["created"])


# ---------------------------------------------------------------- the draw

def build_allowed(ids, exclusions):
    return {giver: {r for r in ids if r != giver and (giver, r) not in exclusions} for giver in ids}

# True if every giver can get a different receiver (bipartite matching), i.e. a draw can exist at all
def has_full_matching(ids, allowed):
    owner = {}

    def assign(giver, visited):
        for receiver in allowed[giver]:
            if receiver not in visited:
                visited.add(receiver)
                if receiver not in owner or assign(owner[receiver], visited):
                    owner[receiver] = giver
                    return True
        return False

    return all(assign(giver, set()) for giver in ids)

# Shuffle until a draw follows every rule. Every valid draw is equally likely.
def secret_santa_draw(ids, allowed, no_mutual_swaps, max_attempts=MAX_DRAW_ATTEMPTS):
    stuck = [giver for giver in ids if not allowed[giver]]
    if stuck:
        fail("no valid draw is possible", [f"'{giver}' is not allowed to give to anyone" for giver in stuck])
    if no_mutual_swaps and len(ids) == 2:
        fail("no valid draw is possible", ["with only 2 people the draw is always a mutual swap; set NO_MUTUAL_SWAPS=false"])
    if not has_full_matching(ids, allowed):
        fail("no valid draw is possible", ["the exclusions leave some people with too few possible receivers to go round"])
    receivers = list(ids)
    for _ in range(max_attempts):
        random.shuffle(receivers)
        if all(r in allowed[g] for g, r in zip(ids, receivers)):
            draw = dict(zip(ids, receivers))
            if not no_mutual_swaps or all(draw[r] != g for g, r in draw.items()):
                return draw
    fail("could not find a valid draw", [f"no draw followed all the rules in {max_attempts:,} tries",
                                         "the exclusions, --previous and NO_MUTUAL_SWAPS may together be too strict"])


# ---------------------------------------------------------------- sending

# Send each giver in `givers` the email for their receiver in `entry`, over one Gmail connection.
# Every email is logged in the history at once (time, giver, address). For a normal send it also
# counts as sent, so a failure can be resumed; with resend=True it is only logged.
def send_assignments(entry, givers, participants, template, config, credentials, history_path, resend=False):
    gmail_user, gmail_password = credentials
    sender_name = config.get("SENDER_NAME", "Secret Santa")
    subject = config.get("EMAIL_SUBJECT", "Your Secret Santa Assignment!")
    server = smtp_login(gmail_user, gmail_password)
    sent_now = 0
    try:
        for index, giver_id in enumerate(givers, start=1):
            giver = participants[giver_id]
            receiver = participants[entry["pairs"][giver_id]]
            html = render_email(template, giver, receiver, sender_name)
            msg = build_message(gmail_user, sender_name, giver["email"], subject, html)
            try:
                try:
                    server.send_message(msg)
                except smtplib.SMTPServerDisconnected:
                    server = smtp_login(gmail_user, gmail_password)
                    server.send_message(msg)
            except (smtplib.SMTPException, OSError) as e:
                print(f"\nSending stopped at '{giver_id}': {e}", file=sys.stderr)
                if not resend:
                    print(f"{sent_now} email(s) were sent this time. The draw is saved: fix the problem, then run "
                          f"--resume {history_path} to send the remaining {len(givers) - sent_now}.", file=sys.stderr)
                sys.exit(1)
            sent_now += 1
            entry.setdefault("log", []).append({"event": "resent" if resend else "sent", "giver": giver_id,
                                                "to": giver["email"], "at": timestamp()})
            if not resend:
                entry["sent"].append(giver_id)
                entry["complete"] = len(entry["sent"]) == len(entry["pairs"])
            save_history(history_path, entry)
            print(f"{index}/{len(givers)} sent to {giver_id}")
    finally:
        try:
            server.quit()
        except (smtplib.SMTPException, OSError):
            pass
    print("All emails sent successfully.")

# Make sure a saved draw still matches the participants file
def check_entry_matches(entry, participants):
    missing = sorted({pid for pair in entry["pairs"].items() for pid in pair if pid not in participants})
    if missing:
        fail("the saved draw names ids that are no longer in the participants file", missing)


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description="hohoho: Secret Santa Email Sender")
    parser.add_argument("--file", help="Path to the participants file (JSON). Needed except with --resume and --resend.")
    parser.add_argument("--credentials", default=os.path.join("personal", "credentials.env"),
                        help="Path to the credentials file (default: personal/credentials.env).")
    parser.add_argument("--config", help="Path to the config file (default: config.env; --resume and --resend "
                                         "use the config the draw was made with).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Make a draw and print it, without sending or saving anything.")
    mode.add_argument("--resume", metavar="HISTORY", help="Finish sending the unfinished draw saved in this .history file.")
    mode.add_argument("--resend", nargs="+", metavar="ARG",
                      help="HISTORY ID [ID ...]: send these givers their assignment from this .history file again.")
    mode.add_argument("--preview", nargs="+", metavar="ID",
                      help="Write the email these givers would get (with a random receiver, not the real draw) to preview_<ID>.html.")
    parser.add_argument("--previous", nargs="?", const=True, metavar="HISTORY",
                        help="When drawing, nobody gets the same receiver as in this .history file "
                             "(default: the latest completed draw of this participants file).")
    args = parser.parse_args()

    # --resume / --resend: everything comes from the history file
    entry = history_path = None
    if args.resume or args.resend:
        if args.resend and len(args.resend) < 2:
            parser.error("--resend needs a .history file and at least one id")
        if args.file:
            parser.error("--resume and --resend take the participants file from the .history file; leave out --file")
        if args.previous:
            parser.error("--previous only applies when making a new draw")
        history_path = args.resume or args.resend[0]
        if not history_path.endswith(".history"):
            parser.error(f"{history_path} is not a .history file")
        entry = load_history(history_path)
        base = os.path.dirname(history_path)
        args.file = os.path.join(base, entry["participants_file"])
        if not args.config:
            if not entry.get("config_file"):
                fail(f"{history_path} does not record which config it was sent with; add --config <that config>")
            args.config = os.path.join(base, entry["config_file"])
    elif not args.file:
        parser.error("--file is required (except with --resume and --resend)")
    args.config = args.config or "config.env"

    # Config, participants, template: all checked before anything else happens
    config = load_env_file(args.config, "config file")
    participants, exclusions = load_participants(args.file)
    template_path = config.get("TEMPLATE_PATH", "email_template.html")
    if not os.path.isabs(template_path):
        template_path = os.path.join(os.path.dirname(args.config), template_path)
    template = read_text(template_path, "email template")
    errors = check_template(template, participants)
    if errors:
        fail(f"email template {template_path}", errors)
    check_shared_emails(participants)
    no_mutual_swaps = config_flag(config, "NO_MUTUAL_SWAPS", True)
    ids = list(participants)

    # The receivers of a previous draw become one-way exclusions
    if args.previous:
        if args.previous is True:
            completed = [item for item in draws_for(args.file) if item[1]["complete"]]
            previous = completed[-1] if completed else None
        else:
            previous = (args.previous, load_history(args.previous))
        if previous:
            exclusions |= {(g, r) for g, r in previous[1]["pairs"].items() if g in participants and r in participants}
            print(f"Avoiding the receivers from {previous[0]} ({previous[1]['created']}).")
        else:
            print(f"Warning: --previous has nothing to avoid, because {args.file} has no completed draw saved yet.")

    if args.preview:
        unknown = [pid for pid in args.preview if pid not in participants]
        if unknown:
            fail("unknown ids for --preview", unknown)
        allowed = build_allowed(ids, exclusions)
        sender_name = config.get("SENDER_NAME", "Secret Santa")
        for pid in args.preview:
            if not allowed[pid]:
                fail(f"'{pid}' is not allowed to give to anyone")
            receiver = participants[random.choice(sorted(allowed[pid]))]
            out_path = os.path.join(os.path.dirname(args.file), f"preview_{re.sub(r'[^A-Za-z0-9_.-]', '_', pid)}.html")
            with open(out_path, "w", encoding="utf-8") as file:
                file.write(render_email(template, participants[pid], receiver, sender_name))
            print(f"Wrote {out_path} (random receiver, not the real draw)")
        return

    credentials = load_credentials(args.credentials)
    print("Checking Gmail credentials...", flush=True)
    verify_credentials(*credentials)
    print("Sanity checks passed.")
    about = [f"Participants: {args.file}", f"Config: {args.config}", f"Subject: {config.get('EMAIL_SUBJECT', 'Your Secret Santa Assignment!')}"]

    if args.resend:
        check_entry_matches(entry, participants)
        unknown = [pid for pid in args.resend[1:] if pid not in entry["pairs"]]
        if unknown:
            fail(f"these ids are not givers in {history_path}", unknown)
        givers = list(dict.fromkeys(args.resend[1:]))
        confirm_sending([f"About to resend {len(givers)} email(s) from the draw of {entry['created']}:"]
                        + [f"  {pid} -> {participants[pid]['email']}" for pid in givers] + about)
        send_assignments(entry, givers, participants, template, config, credentials, history_path, resend=True)
        return

    if args.resume:
        if entry["complete"]:
            fail(f"the draw in {history_path} is already complete; use --resend for single emails")
        if entry.get("abandoned"):
            fail(f"the draw in {history_path} was abandoned for a newer draw on {entry.get('abandoned_at', '?')}")
        check_entry_matches(entry, participants)
        pending = [g for g in entry["pairs"] if g not in entry["sent"]]
        confirm_sending([f"About to send the remaining {len(pending)} of {len(entry['pairs'])} emails "
                         f"from the draw of {entry['created']}."] + about)
        send_assignments(entry, pending, participants, template, config, credentials, history_path)
        return

    # A new draw: warn about unfinished draws and about draws already sent this year
    unfinished = []
    if not args.dry_run:
        earlier = draws_for(args.file)
        unfinished = [(path, e) for path, e in earlier if not e["complete"] and not e.get("abandoned")]
        sent_this_year = [(path, e) for path, e in earlier if e["complete"] and e["created"][:4] == timestamp()[:4]]
        for path, e in unfinished:
            print(f"\nWarning: the draw in {path} is unfinished ({len(e['sent'])} of {len(e['pairs'])} emails sent).")
            print(f"Finish it with --resume {path}")
        for path, e in sent_this_year:
            print(f"\nWarning: a draw for {args.file} was already sent on {e['created']} ({path}).")
            print(f"To fix one person's email, use --resend {path} <id> instead.")
        if unfinished or sent_this_year:
            print("A new draw gives everyone who already got an email a second, different assignment.")
            if ask("Type 'new' to start a new draw anyway: ") != "new":
                print("Cancelled. Nothing was sent.")
                sys.exit(1)

    draw = secret_santa_draw(ids, build_allowed(ids, exclusions), no_mutual_swaps)

    if args.dry_run:
        print("Secret Santa Draw Results:")
        for giver_id, receiver_id in draw.items():
            print(f"{giver_id} -> {receiver_id}")
        print("Dry run complete. Emails not sent, draw not saved.")
        return

    confirm_sending([f"About to send {len(draw)} emails for a new draw."] + about)
    for path, e in unfinished:
        e["abandoned"] = True
        e["abandoned_at"] = timestamp()
        save_history(path, e)
    created = timestamp()
    history_path = new_history_path(args.file, created)
    base = os.path.dirname(history_path) or "."
    entry = {"version": 2, "created": created, "participants_file": os.path.basename(args.file),
             "config_file": os.path.relpath(args.config, base), "pairs": draw, "sent": [], "complete": False,
             "rules": {"no_mutual_swaps": no_mutual_swaps, "previous": bool(args.previous)}, "log": []}
    save_history(history_path, entry)
    print(f"Draw saved to {history_path}. Sending...")
    send_assignments(entry, list(draw), participants, template, config, credentials, history_path)

if __name__ == "__main__":
    main()
