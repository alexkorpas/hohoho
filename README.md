# hohoho 🎅

A configurable Python script to automate Secret Santa draw assignments and send personalized emails using Gmail.

---

## ✨ Features

- ✅ Graph-based draw logic with exclusion rules
- ✅ Supports dynamic fields (custom participant data)
- ✅ Sends HTML emails with embedded GIFs and styling
- ✅ Uses Gmail via App Passwords (no password sharing!)
- ✅ Dry-run mode for testing assignments
- ✅ Config/env-based (no extra Python packages needed)

---

## 📦 Setup Instructions

### 1. Clone the repo
```bash
git clone https://github.com/yourusername/secret-santa-emailer.git
cd secret-santa-emailer
```

### 2. Prepare environment files

#### 🔐 Credentials (Gmail)
Create your `credentials.env` file using the provided example:
```bash
cp credentials.env.example credentials.env
```
Then **edit `credentials.env`** and fill in your Gmail and App Password:
```env
GMAIL_USER=your.email@gmail.com
GMAIL_PASSWORD=your_app_password_here
```

##### 📘 How to create a Gmail App Password:
1. Go to [https://myaccount.google.com](https://myaccount.google.com) and log into your Gmail account.
2. Navigate to **Security** in the sidebar.
3. Make sure **2-Step Verification** is turned on.
4. After enabling it, scroll down to **App passwords**.
5. Choose:
   - App: `Mail`
   - Device: `Other`, then enter something like `SecretSantaScript`
6. Click **Generate**. Copy the 16-digit password shown.
7. Paste it into your `credentials.env` as `GMAIL_PASSWORD`.

> ❗ Do not use your Gmail login password — it won’t work.

#### ⚙️ Config (non-secret)
Edit `config.env` to customize:
```env
EMAIL_SUBJECT=🎁 Your Secret Santa Assignment Has Arrived!
TEMPLATE_PATH=email_template.html
SENDER_NAME=Secret Santa Bot 🎅
```

---

## 👥 Participants File: `participants.json`

This file contains two sections:
- `participants`: list of people (with a unique `id`, required `name` and `email`, and any **custom fields**)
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

---

## 📧 Email Template: `email_template.html`

Use placeholders for both giver and receiver:
- Format: `{{GIVER_FIELD}}`, `{{RECEIVER_FIELD}}`
- **Case-insensitive** field matching: `team`, `TEAM`, and `Team` all resolve to `{{GIVER_TEAM}}`
- Replace any field from `participants.json`
- Replace `{{SENDER_NAME}}` from `config.env`

### Example:
```html
<p>Hello {{GIVER_NAME}} from {{GIVER_TEAM}},</p>
<p>You are the Secret Santa for {{RECEIVER_NAME}}! 🎁</p>
<p>Remember, your quote is: “{{GIVER_QUOTE}}”</p>
```

> ✅ If a placeholder field is missing, it will be replaced with an empty string.

---

## 🚀 Usage

### Dry Run (no emails sent)
```bash
python hohoho.py \
  --file participants.json \
  --credentials credentials.env \
  --config config.env \
  --dry-run
```

### Real Run (sends emails!)
```bash
python hohoho.py \
  --file participants.json \
  --credentials credentials.env \
  --config config.env
```

> 💡 You’ll see progress as emails are sent: `1/5 emails sent.`

---

## 🧪 Minimal Working Example

Use the following minimal files:

### participants.json
```json
{
  "participants": [
    { "id": 1, "name": "Alice", "email": "alice@example.com" },
    { "id": 2, "name": "Bob", "email": "bob@example.com" }
  ]
}
```

### email_template.html
```html
<p>Hello {{GIVER_NAME}},</p>
<p>You are Secret Santa for {{RECEIVER_NAME}}!</p>
```

### config.env
```env
EMAIL_SUBJECT=Your Secret Santa Assignment
TEMPLATE_PATH=email_template.html
SENDER_NAME=Secret Santa Bot
```

---

## ✅ Summary

| File | Purpose |
|------|---------|
| `participants.json` | Givers & receivers, exclusions, dynamic fields |
| `email_template.html` | Dynamic HTML email with placeholders |
| `config.env` | Subject, sender name, template path |
| `credentials.env` | Gmail + App Password (ignored from Git) |

---

🎄 Happy gifting! Built with Python + Gmail + holiday spirit.

