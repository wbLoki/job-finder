"""Draft an outreach email with Claude, for the user to read and edit before sending.

Uses Claude Code (`claude -p`, your Claude subscription) when it's installed; otherwise the Anthropic API,
which needs `pip install anthropic` and an API key in ANTHROPIC_API_KEY (credits). Nothing is sent: the draft only fills
the form in the Outreach tab.
"""
import os
import re
import shutil
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
# Your CV as text. Override with JOBFINDER_CV=path\to\cv.md
CV_PATHS = [os.environ.get("JOBFINDER_CV", ""), os.path.join(HERE, "data", "cv.md"),
            os.path.join(HERE, "..", "career-ops", "cv.md")]
MODEL = "claude-opus-5-5"

SYSTEM = """You draft short cold emails from a job seeker to people at a startup. The sender will read and edit
the draft before sending it, so write something they would plausibly send themselves.

Style:
- 60 to 120 words in the body. Plain, direct, friendly, a bit informal. Short sentences. No bullet points.
- It should read like one person writing to another, not like a cover letter or a marketing email.
- Never use: "I hope this email finds you well", "I am writing to express my interest", "passionate",
  "excited to", "leverage", "synergy", "thrilled", em dashes, exclamation marks.
- Open with one specific, real detail about the company (from the facts given), not with the sender's name.
- Then one or two concrete things the sender has built that match what the company does. Only use facts from
  the CV. Never invent experience, numbers, or skills.
- End with one small, easy ask (a short call, or whether they're hiring for this), and sign with the first name.
- Don't claim to know things about the company beyond the facts given. Don't flatter.
- If the sender's notes are given, follow them: they decide the angle and what to mention.
- Write in the language requested.

Reply in exactly this format and nothing else:
Subject: <subject, under 8 words, lowercase is fine, specific to this company>

<body>"""


def cv_text():
    for p in CV_PATHS:
        if p and os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                # Drop the contact line (phone, email): the model doesn't need it
                return "\n".join(l for l in f.read().splitlines() if "@" not in l and not re.search(r"\+\d{3}", l))
    raise RuntimeError("CV not found: put it in data/cv.md or set JOBFINDER_CV")


def company_facts(c):
    eng = [j[1] for j in c.get("jobs", []) if re.search(r"engineer|developer|front|full.?stack|mobile|react|software", j[1], re.I)]
    rows = [("Company", c.get("company")), ("Website", c.get("site")), ("What they do", c.get("about")),
            ("How the sender found them", {"seed": "news of their funding round", "linkedin": "a LinkedIn post",
                                           "manual": "added by hand"}.get(c.get("source"), "")),
            ("News / post", c.get("news")), ("Their web stack", ", ".join(c.get("stack", []))),
            ("Topics on their site", ", ".join(c.get("topics", []))),
            ("Open engineering roles", "; ".join(eng[:5]) or "none listed"),
            ("People found", ", ".join(c.get("people", [])))]
    return "\n".join(f"{k}: {v}" for k, v in rows if v)


def load_saved_key():
    """On Windows, a key saved with `setx` only reaches windows opened afterwards: read it from the registry."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.name != "nt":
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            os.environ["ANTHROPIC_API_KEY"] = winreg.QueryValueEx(k, "ANTHROPIC_API_KEY")[0]
    except OSError:
        pass


def build_prompt(c, to, notes, language):
    lang = language or ("French" if re.search(r"\.(fr|ma)$", c.get("site", "")) or re.search(
        r"\b(lève|levée|recrute|nous)\b", c.get("news", ""), re.I) else "English")
    return (f"<company>\n{company_facts(c)}\n</company>\n\n<sender_cv>\n{cv_text()}\n</sender_cv>\n\n"
            f"Recipient(s): {to or 'not chosen yet'}\nLanguage: {lang}\n"
            + (f"\n<sender_notes>\n{notes.strip()}\n</sender_notes>\n" if notes.strip() else "")
            + "\nWrite the email.")


def parse(text):
    text = text.strip()
    m = re.match(r"(?is)subject:\s*(.+?)\n\s*\n(.*)", text)
    return {"subject": m.group(1).strip(), "body": m.group(2).strip()} if m else {"subject": "", "body": text}


def draft(c, to="", notes="", language=""):
    """Use the Claude Code CLI (your Claude subscription) when it's installed, else the API (credits).
    Force one with JOBFINDER_DRAFT=subscription or JOBFINDER_DRAFT=api."""
    mode = os.environ.get("JOBFINDER_DRAFT", "")
    if mode == "subscription" or (mode != "api" and shutil.which("claude")):
        return draft_with_subscription(c, to, notes, language)
    return draft_with_api(c, to, notes, language)


def draft_with_subscription(c, to, notes, language):
    exe = shutil.which("claude")
    if not exe:
        return {"error": "Claude Code (the `claude` command) isn't installed or not on PATH."}
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}  # else it bills the API
    try:
        p = subprocess.run([exe, "-p", "--system-prompt", SYSTEM, "--tools", "", "--no-session-persistence",
                            "--output-format", "text"],
                           input=build_prompt(c, to, notes, language), capture_output=True, text=True,
                           encoding="utf-8", timeout=180, env=env, cwd=tempfile.gettempdir())
    except subprocess.TimeoutExpired:
        return {"error": "Claude Code took more than 3 minutes. Try again."}
    if p.returncode != 0 or not p.stdout.strip():
        msg = (p.stderr or p.stdout).strip().splitlines()
        return {"error": "Claude Code failed: " + (msg[-1] if msg else f"exit code {p.returncode}")
                + " (is it logged in? run `claude` once in a terminal)"}
    return parse(p.stdout)


def draft_with_api(c, to, notes, language):
    try:
        import anthropic
    except ImportError:
        return {"error": "The AI draft needs the Anthropic SDK: run  pip install anthropic  then restart server.py"}
    load_saved_key()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return {"error": "Set your Anthropic API key first (PowerShell:  $env:ANTHROPIC_API_KEY='sk-ant-...' ; then python server.py)"}
    prompt = build_prompt(c, to, notes, language)
    client = anthropic.Anthropic()
    try:
        r = client.beta.messages.create(
            model=MODEL, max_tokens=4000, system=SYSTEM,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            messages=[{"role": "user", "content": prompt}])
    except anthropic.AuthenticationError:
        return {"error": "Your Anthropic API key was rejected. Check ANTHROPIC_API_KEY."}
    except anthropic.RateLimitError:
        return {"error": "Rate limited by the Anthropic API. Try again in a minute."}
    except anthropic.APIStatusError as e:
        return {"error": f"Anthropic API error {e.status_code}: {e.message}"}
    except anthropic.APIConnectionError:
        return {"error": "Couldn't reach the Anthropic API. Check your internet connection."}
    if r.stop_reason == "refusal":
        return {"error": "The model declined to write this draft."}
    return parse("".join(b.text for b in r.content if b.type == "text"))
