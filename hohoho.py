import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import random
import json
import argparse
import os
from collections import defaultdict

# Load credentials from a file
def load_credentials(credentials_file):
    credentials = {}
    with open(credentials_file, 'r') as file:
        for line in file:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if '=' not in line:
                continue
            key, value = line.split('=', 1)
            credentials[key.strip()] = value.strip()
    return credentials["GMAIL_USER"], credentials["GMAIL_PASSWORD"]

# Load config from a file
def load_config(config_file):
    config = {}
    with open(config_file, 'r') as file:
        for line in file:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if '=' not in line:
                continue
            key, value = line.split('=', 1)
            config[key.strip()] = value.strip()
    return config

# Load participants and exclusions from a file
def load_participants(file_path):
    with open(file_path, 'r') as file:
        data = json.load(file)
    participants = data["participants"]
    exclusions = set()
    for exclusion in data.get("exclusions", []):
        if exclusion.get("bidirectional", True):
            exclusions.add((str(exclusion["giver"]), str(exclusion["receiver"])))
            exclusions.add((str(exclusion["receiver"]), str(exclusion["giver"])))
        else:
            exclusions.add((str(exclusion["giver"]), str(exclusion["receiver"])))
    return participants, exclusions

# Build a graph where nodes are participants and edges represent allowed assignments
def build_graph(participants, exclusions):
    graph = defaultdict(list)
    ids = [str(p["id"]) for p in participants]
    for giver in ids:
        for receiver in ids:
            if giver != receiver and (giver, receiver) not in exclusions:
                graph[giver].append(receiver)
    return graph

# Perform the Secret Santa draw using graph traversal
def secret_santa_draw(graph):
    ids = list(graph.keys())
    while True:
        random.shuffle(ids)
        draw = {}
        available = set(ids)
        valid = True
        for giver in ids:
            choices = [receiver for receiver in graph[giver] if receiver in available]
            if not choices:
                valid = False
                break
            receiver = random.choice(choices)
            draw[giver] = receiver
            available.remove(receiver)
        if valid:
            return draw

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

# Load email template from file
def load_email_template(template_file):
    with open(template_file, 'r') as file:
        return file.read()

# Generate email content dynamically
def generate_email_content(template, giver_info, receiver_info, config):
    content = template
    for placeholder, value in {**giver_info, **receiver_info}.items():
        key = f"{{{{GIVER_{placeholder.upper()}}}}}"
        content = content.replace(key, str(giver_info.get(placeholder, "")))
        key = f"{{{{RECEIVER_{placeholder.upper()}}}}}"
        content = content.replace(key, str(receiver_info.get(placeholder, "")))
    content = content.replace("{{SENDER_NAME}}", config.get("SENDER_NAME", "Secret Santa"))
    return content

# Main function
def main():
    parser = argparse.ArgumentParser(description="hohoho: Secret Santa Email Sender")
    parser.add_argument("--file", required=True, help="Path to the participants file (JSON format).")
    parser.add_argument("--credentials", default=os.path.join("personal", "credentials.env"), help="Path to the credentials file (default: personal/credentials.env).")
    parser.add_argument("--config", default="config.env", help="Path to the config file (default: config.env).")
    parser.add_argument("--dry-run", action="store_true", help="Perform a dry run without sending emails.")

    args = parser.parse_args()

    # Load credentials and config
    gmail_user, gmail_password = load_credentials(args.credentials)
    config = load_config(args.config)

    # Load participants and exclusions
    participants, exclusions = load_participants(args.file)

    # Load email template
    template_path = config.get("TEMPLATE_PATH", "email_template.html")
    if not os.path.isabs(template_path):
        template_path = os.path.join(os.path.dirname(args.config), template_path)
    email_template = load_email_template(template_path)

    # Build the graph and perform the draw
    graph = build_graph(participants, exclusions)
    draw = secret_santa_draw(graph)

    if args.dry_run:
        print("Secret Santa Draw Results:")
        for giver_id, receiver_id in draw.items():
            giver = next(p for p in participants if str(p["id"]) == giver_id)
            receiver = next(p for p in participants if str(p["id"]) == receiver_id)
            print(f"{giver['id']} -> {receiver['id']}")
        print("Dry run complete. Emails not sent.")
        return

    print("Performing Secret Santa email sending...")

    total_emails = len(participants)
    for index, (giver_id, receiver_id) in enumerate(draw.items(), start=1):
        giver_info = next(p for p in participants if str(p["id"]) == giver_id)
        receiver_info = next(p for p in participants if str(p["id"]) == receiver_id)

        email_content = generate_email_content(email_template, giver_info, receiver_info, config)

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

