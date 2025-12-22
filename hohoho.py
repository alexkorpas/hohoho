import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import random
import json
import argparse
from collections import defaultdict

# Load credentials from a file
def load_credentials(credentials_file):
    credentials = {}
    with open(credentials_file, 'r') as file:
        for line in file:
            if '=' in line:
                key, value = line.strip().split('=', 1)
                credentials[key.strip()] = value.strip()
    return credentials["GMAIL_USER"], credentials["GMAIL_PASSWORD"]

# Load config from a separate file (non-secret values)
def load_config(config_file):
    config = {}
    with open(config_file, 'r') as file:
        for line in file:
            if '=' in line:
                key, value = line.strip().split('=', 1)
                config[key.strip()] = value.strip()
    return config

# Load participants and exclusions from a file
def load_participants(file_path):
    with open(file_path, 'r') as file:
        data = json.load(file)
    participants = data["participants"]
    exclusions = set()
    for exclusion in data.get("exclusions", []):
        giver = exclusion["giver"]
        receiver = exclusion["receiver"]
        if exclusion.get("bidirectional", True):
            exclusions.add((giver, receiver))
            exclusions.add((receiver, giver))
        else:
            exclusions.add((giver, receiver))
    return participants, exclusions

# Build a graph where nodes are participant IDs and edges represent allowed assignments
def build_graph(participant_ids, exclusions):
    graph = defaultdict(list)
    for giver in participant_ids:
        for receiver in participant_ids:
            if giver != receiver and (giver, receiver) not in exclusions:
                graph[giver].append(receiver)
    return graph

# Perform the Secret Santa draw using graph traversal
def secret_santa_draw(graph):
    givers = list(graph.keys())
    for _ in range(1000):
        random.shuffle(givers)
        draw = {}
        available = set(givers)
        valid = True
        for giver in givers:
            choices = [r for r in graph[giver] if r in available]
            if not choices:
                valid = False
                break
            receiver = random.choice(choices)
            draw[giver] = receiver
            available.remove(receiver)
        if valid:
            return draw
    raise Exception("Could not find a valid draw. Check exclusions.")

# Send an email
def send_email(gmail_user, gmail_password, sender, receiver_email, subject, message):
    msg = MIMEMultipart()
    msg["From"] = sender
    msg["To"] = receiver_email
    msg["Subject"] = subject

    msg.attach(MIMEText(message, "html"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(gmail_user, gmail_password)
        server.sendmail(sender, receiver_email, msg.as_string())

# Load email template from file
def load_email_template(template_file):
    with open(template_file, 'r', encoding='utf-8') as file:
        return file.read()

# Generate email content dynamically
def generate_email_content(template, giver_info, receiver_info):
    content = template
    for placeholder, value in {**giver_info, **receiver_info}.items():
        content = content.replace(f"{{{{GIVER_{placeholder.upper()}}}}}", str(giver_info.get(placeholder, "")))
        content = content.replace(f"{{{{RECEIVER_{placeholder.upper()}}}}}", str(receiver_info.get(placeholder, "")))
    return content

# Main function
def main():
    parser = argparse.ArgumentParser(description="hohoho: Secret Santa Email Sender")
    parser.add_argument("--file", required=True, help="Path to the participants file (JSON format).")
    parser.add_argument("--credentials", default="credentials.env", help="Path to the credentials file (default: credentials.env).")
    parser.add_argument("--config", default="config.env", help="Path to the config file (default: config.env).")
    parser.add_argument("--dry-run", action="store_true", help="Perform a dry run without sending emails.")
    args = parser.parse_args()

    # Load credentials and config
    gmail_user, gmail_password = load_credentials(args.credentials)
    config = load_config(args.config)

    email_subject = config.get("EMAIL_SUBJECT", "🎄 Secret Santa Assignment")
    template_path = config.get("TEMPLATE_PATH", "email_template.html")
    sender_name = config.get("SENDER_NAME", gmail_user)

    # Load participants and exclusions
    participants, exclusions = load_participants(args.file)
    id_to_participant = {p["id"]: p for p in participants}
    participant_ids = list(id_to_participant.keys())

    # Load email template
    email_template = load_email_template(template_path)

    # Build the graph and perform the draw
    graph = build_graph(participant_ids, exclusions)
    draw = secret_santa_draw(graph)

    if args.dry_run:
        print("Secret Santa Draw Results:")
        for giver_id, receiver_id in draw.items():
            giver = id_to_participant[giver_id]
            receiver = id_to_participant[receiver_id]
            print(f"{giver['name']} -> {receiver['name']}")
        print("Dry run complete. Emails not sent.")
        return

    # Indicate the program is running
    print("Performing Secret Santa email sending...")

    total_emails = len(draw)
    for index, (giver_id, receiver_id) in enumerate(draw.items(), start=1):
        giver_info = id_to_participant[giver_id]
        receiver_info = id_to_participant[receiver_id]

        email_content = generate_email_content(email_template, giver_info, receiver_info)

        send_email(
            gmail_user,
            gmail_password,
            sender_name,
            giver_info["email"],
            email_subject,
            email_content
        )
        print(f"{index}/{total_emails} emails sent.")

    print("Emails sent successfully.")

if __name__ == "__main__":
    main()

