import argparse
import json
import os
import random
import re
import smtplib
import sys
from collections import defaultdict
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465
MAX_DRAW_ATTEMPTS = 200_000
PLACEHOLDER = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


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

# Send an email
def send_email(gmail_user, gmail_password, sender_name, receiver_email, subject, message):
    msg = MIMEMultipart()
    msg["From"] = f"{sender_name} <{gmail_user}>"
    msg["To"] = receiver_email
    msg["Subject"] = subject

    msg.attach(MIMEText(message, "html"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(gmail_user, gmail_password)
        server.sendmail(gmail_user, receiver_email, msg.as_string())


# Main function
def main():
    parser = argparse.ArgumentParser(description="hohoho: Secret Santa Email Sender")
    parser.add_argument("--file", required=True, help="Path to the participants file (JSON format).")
    parser.add_argument("--credentials", default=os.path.join("personal", "credentials.env"),
                        help="Path to the credentials file (default: personal/credentials.env).")
    parser.add_argument("--config", default="config.env", help="Path to the config file (default: config.env).")
    parser.add_argument("--dry-run", action="store_true", help="Perform a dry run without sending emails.")
    args = parser.parse_args()

    # Config and participants (checks ids, emails and exclusions)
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

    # Credentials, checked by logging into Gmail
    gmail_user, gmail_password = credentials = load_credentials(args.credentials)
    print("Checking Gmail credentials...", flush=True)
    verify_credentials(*credentials)
    print("Sanity checks passed.")

    # The draw
    no_mutual_swaps = config_flag(config, "NO_MUTUAL_SWAPS", True)
    ids = list(participants)
    draw = secret_santa_draw(ids, build_allowed(ids, exclusions), no_mutual_swaps)

    if args.dry_run:
        print("Secret Santa Draw Results:")
        for giver_id, receiver_id in draw.items():
            print(f"{giver_id} -> {receiver_id}")
        print("Dry run complete. Emails not sent.")
        return

    print("Performing Secret Santa email sending...")

    total_emails = len(draw)
    for index, (giver_id, receiver_id) in enumerate(draw.items(), start=1):
        giver_info = participants[giver_id]
        receiver_info = participants[receiver_id]

        email_content = render_email(template, giver_info, receiver_info, config.get("SENDER_NAME", "Secret Santa"))

        send_email(
            gmail_user,
            gmail_password,
            config.get("SENDER_NAME", "Secret Santa"),
            giver_info["email"],
            config.get("EMAIL_SUBJECT", "Your Secret Santa Assignment!"),
            email_content
        )
        print(f"{index}/{total_emails} emails sent.")

    print("Emails sent successfully.")

if __name__ == "__main__":
    main()
