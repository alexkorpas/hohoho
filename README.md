# hohoho 🎅

A configurable Python script to automate Secret Santa draw assignments and send personalized emails using Gmail.

---

## ✨ Features

- ✅ Fair draw: every valid assignment is equally likely
- ✅ Exclusion rules, no mutual swaps, and "no repeats from last time" (`--previous`)
- ✅ Sanity checks before anything is sent (credentials, ids, emails, template placeholders)
- ✅ Saves each draw in its own encoded, timestamped history file, so a failed send can be resumed and lost emails resent
- ✅ Supports dynamic fields (custom participant data)
- ✅ Sends HTML emails (with a plain-text version) with embedded GIFs and styling
- ✅ Uses Gmail via App Passwords (no password sharing!)
- ✅ Dry-run and preview modes for testing
- ✅ Config/env-based (no extra Python packages needed)

---

## 📦 Setup Instructions

### 1. Clone the repo
```bash
git clone https://github.com/alexkorpas/secret_santa_emailer.git
cd secret_santa_emailer
```

### 2. Keep your real files in `personal/`

The `personal/` folder is ignored by Git. Put everything with real names and addresses there: credentials, participant lists, your own configs and templates. Draw history and preview files are written next to the participants file, so they end up there too.

```
personal/
  credentials.env
  participants_family.json
  config_2025.env
  email_2025.html
```

### 3. Prepare environment files

#### 🔐 Credentials (Gmail)
Create your credentials file from the provided example:
```bash
mkdir -p personal
cp credentials.env.example personal/credentials.env
```
Then **edit `personal/credentials.env`** and fill in your Gmail and App Password:
```env
GMAIL_USER=your.email@gmail.com
GMAIL_PASSWORD=your_app_password_here
```

To create a Gmail App Password:
1. Make sure **2-Step Verification** is turned on for your Google account (App passwords need it).
2. Go to [https://myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) and log into your Gmail account.
3. Write any name in the **App name** field.
4. Click **Create**. Copy the 16-character password shown.
5. Paste it into your credentials file as `GMAIL_PASSWORD` **without spaces and quotes**.

> ❗ Do not use your Gmail login password — it won’t work.

#### ⚙️ Config (non-secret)
Edit `config.env` (or your own copy in `personal/`) to customize:
```env
EMAIL_SUBJECT=🎁 Your Secret Santa Assignment Has Arrived!
TEMPLATE_PATH=email_template.html
SENDER_NAME=Secret Santa Bot 🎅
NO_MUTUAL_SWAPS=true
```

- `TEMPLATE_PATH` is relative to the folder of the config file.
- `NO_MUTUAL_SWAPS` (default `true`) forbids A giving to B while B gives to A. Set it to `false` to allow that.

---

## 👥 Participants File: `participants.json`

This file contains two sections:
- `participants`: list of people (with a unique `id`, a required `email`, and any **custom fields** such as `name`)
- `exclusions`: list of restricted giver-receiver pairs (optionally bidirectional)

### Example:
```json
{
  "participants": [
    {
      "id": "alice",
      "name": "Alice",
      "email": "alice@example.com",
      "team": "Marketing",
      "quote": "Let's circle back!"
    },
    {
      "id": "bob",
      "name": "Bob",
      "email": "bob@example.com",
      "team": "Engineering",
      "quote": "Works on my machine."
    }
  ],
  "exclusions": [
    { "giver": "alice", "receiver": "bob", "bidirectional": true }
  ]
}
```

> ✅ `id` can be a string or number. It must be unique.

> ✅ You can add **any custom fields** (e.g. `team`, `favorite_food`, `quote`, `department`).

> ✅ Two people may share an email address (e.g. someone reads the email for a grandparent). The script warns about it and asks before going on.

---

## 📧 Email Template: `email_template.html`

Use placeholders for both giver and receiver:
- Format: `{{GIVER_FIELD}}`, `{{RECEIVER_FIELD}}`, plus `{{SENDER_NAME}}`
- **Case-insensitive** field matching: `team`, `TEAM`, and `Team` all resolve to `{{GIVER_TEAM}}`
- Replace any field from `participants.json`

### Example:
```html
<p>Hello {{GIVER_NAME}} from {{GIVER_TEAM}},</p>
<p>You are the Secret Santa for {{RECEIVER_NAME}}! 🎁</p>
<p>Remember, your quote is: “{{GIVER_QUOTE}}”</p>
```

> 💡 The included `email_template.html` shows this in action: it uses the giver's `name`, `team`, `quote` and `favorite_thing`, and the receiver's `name`, `team`, `favorite_thing` and `quote` as gift hints. Try it with `--preview`.

### Example preview
This is the email Bob gets from the included example files ([HTML version](examples/preview_bob.html)), made with `--preview bob`:

<img src="examples/preview_bob.png" alt="Example Secret Santa email for Bob" width="500">

> ❗ Every participant must have every field the template uses. An unknown placeholder or a missing field stops the script before anything is sent.

---

## ✅ Sanity checks

Every run checks these before drawing or sending, and stops with a list of every problem it finds:
- The participants file is valid JSON (a trailing comma is pointed out by line)
- Ids are unique, every participant has a valid email, and exclusions only name existing ids
- Every template placeholder is known and filled for every participant
- The Gmail credentials are present and Gmail accepts them (it logs in without sending)
- A valid draw is possible with the exclusions and rules

---

## 🚀 Usage

### Dry Run (no emails sent, nothing saved)
```bash
python hohoho.py --file participants.json --config config.env --credentials personal/credentials.env --dry-run
```

### Preview an email (nothing sent)
Writes `preview_<id>.html` next to the participants file, using a random receiver (not the real draw):
```bash
python hohoho.py --file participants.json --config config.env --credentials personal/credentials.env --preview alice bob
```

### Real Run (sends emails!)
```bash
python hohoho.py --file personal/participants_family.json --config personal/config_2025.env --credentials personal/credentials.env
```
The script shows what it is about to send and waits for you to type `yes`.

Every real run saves its draw in its own history file next to the participants file, named with the date and time: `personal/participants_family_2026-12-27_11-30-23.history`. The script prints the name when it saves it.

If a draw for the same participants file was already sent this year, or one is unfinished, the script warns you and asks you to type `new` before making another draw. A second draw gives everyone a second, different assignment.

Add `--previous` so nobody gets the same receiver as in the latest completed draw of that participants file, or give a specific history file:
```bash
python hohoho.py --file personal/participants_family.json --config personal/config_2026.env --credentials personal/credentials.env --previous
python hohoho.py --file personal/participants_family.json --config personal/config_2026.env --credentials personal/credentials.env --previous personal/participants_family_2025-12-22_10-00-00.history
```

> 💡 You’ll see progress as emails are sent: `1/5 sent to alice`.

### If sending stops halfway
Every sent email is recorded as it goes. Fix the problem and finish the **same** draw by giving its history file, along with the participants file and config it was made with (the script checks they match):
```bash
python hohoho.py --file personal/participants_family.json --config personal/config_2026.env --credentials personal/credentials.env \
  --resume personal/participants_family_2026-12-27_11-30-23.history
```

### Resend someone's email
Sends these givers their assignment from that draw again (one or more ids), to the address currently in the participants file. Use it after fixing a wrong address:
```bash
python hohoho.py --file personal/participants_family.json --config personal/config_2026.env --credentials personal/credentials.env \
  --resend personal/participants_family_2026-12-27_11-30-23.history alice bob
```
The confirmation lists the address each email will go to.

### Draw history
Each history file holds one draw: the assignments, which participants file and config it used, and a log of every email sent or resent, with its time and address. It is compressed and base64-encoded, so opening it shows nothing readable. This is encoding, not encryption: it prevents accidental peeking, not a determined one. Don't edit or delete these files if you want `--resume`, `--resend` and `--previous` to work.

---

## ✅ Summary

| File | Purpose |
|------|---------|
| `participants.json` | Example givers & receivers, exclusions, dynamic fields |
| `email_template.html` | Example HTML email with placeholders |
| `config.env` | Example subject, sender name, template path, rules |
| `credentials.env.example` | Template for `personal/credentials.env` |
| `personal/` | Your real files: credentials, participants, configs, templates, draw history (ignored by Git) |

---

🎄 Happy gifting! Built with Python + Gmail + holiday spirit.

## 📝 License

This project is licensed under the [MIT License](LICENSE.md).
