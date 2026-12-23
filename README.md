# AI-Powered LinkedIn Post Generator

A LangChain agent that writes a professional LinkedIn post from a **topic** and a **language** (English or Bangla). A router agent classifies the topic as Tech or General and hands it over to the matching writer agent.

## Setup

Requires Python 3.10, 3.11 or 3.12 and a free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). Commands are for Windows PowerShell.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env   # then put your key in .env
```

On macOS/Linux, use `python3 -m venv .venv`, `.venv/bin/python` and `cp`.

## Usage

```powershell
.venv\Scripts\python linkedin_agent.py                  # asks for topic and language, then publishes
.venv\Scripts\python linkedin_agent.py --topic "Cloud Security" --language Bangla --no-post   # preview only
.venv\Scripts\python linkedin_agent.py --demo           # the two examples below, not published
```

| Demo topic | Language | Expected route |
|---|---|---|
| AI in Healthcare | English | Tech Writer Agent |
| Work-Life Balance | Bangla | General Writer Agent |

## Publishing to LinkedIn

By default the generated post is published **publicly** on your profile as soon as it is written, with no review step. Use `--no-post` to only generate it. `--demo` does not publish; with `--demo --post`, both examples are published.

1. Create an app in the [LinkedIn Developer Portal](https://www.linkedin.com/developers/apps).
2. On its **Products** tab, add **Share on LinkedIn** and **Sign In with LinkedIn using OpenID Connect**.
3. On its **Auth** tab, add the redirect URL `http://localhost:8000/callback`.
4. Put the client ID, client secret and the same redirect URL in `.env`.

```powershell
.venv\Scripts\python linkedin_agent.py --topic "AI in Healthcare" --language English
```

The first run opens a browser for sign-in. The token is saved in `.linkedin_token.json` (ignored by git) and reused until it expires, after about 60 days. The code is in `linkedin_publisher.py`.

## Agent workflow

```mermaid
flowchart LR
    A[Topic + Language] --> B[Router Agent]
    B -->|Tech| C[Tech Writer Agent]
    B -->|General| D[General Writer Agent]
    C --> E[Paragraph check]
    D --> E
    E --> F[LinkedIn post]
```

1. **Input** - the user gives a topic and a language (`English` or `Bangla`; `Bengali` is also accepted; defaults to English).
2. **Router agent** - the LLM returns a structured `Route` with `category` (`Tech` or `General`) and a short `reason`.
3. **Conditional handover** - `RunnableBranch` sends the same input to one writer agent.
4. **Writer agent** - writes the post in the chosen language.
5. **Paragraph check** - a draft that does not have 2-4 paragraphs is regenerated, up to 3 attempts in total, after which an error is shown.

The model is `gemini-3.8-flash`. If a call to it fails, for example with a 503 "high demand" error, the same call is sent to `gemini-3.5-flash-lite`.

## Routing logic

| Category | When | Writer |
|---|---|---|
| Tech | The main subject is technology: software, AI, data, cybersecurity, cloud, hardware, programming | Tech Writer Agent |
| General | Everything else, such as leadership, careers, wellbeing, marketing or workplace culture, even if technology is mentioned in passing | General Writer Agent |

So "AI in Healthcare" goes to the Tech writer, while "Remote Work Productivity" is expected to go to the General writer.

The classification is made by the LLM, not by a keyword list, so it also works for topics written in other languages. The `Route` schema limits the answer to the two categories. The branch is:

```python
RunnableBranch(
    (lambda x: x["route"].category == "Tech", tech_writer),
    general_writer,  # default
)
```

## Writer agents

Both writers follow the same output rules (selected language, 2-4 short paragraphs, professional and engaging tone, closing question or call-to-action, no invented statistics). They differ in persona: the Tech writer focuses on use cases and trade-offs, and the General writer on relatable workplace situations and takeaways.

Only the paragraph count is checked in code. Language, tone and the closing question are prompt instructions, so review a post before publishing it.
