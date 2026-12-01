# Job Finder

A local web app that searches **Welcome to the Jungle** (~90k jobs, incl. many company career pages that Google/LinkedIn/Indeed miss) and **Working Nomads** (~5k remote jobs) in one place.

## Run

Requires Python 3.9+ (no packages to install).

```
python server.py
```

It opens http://localhost:8765 in your browser. On Windows you can also double-click `start.bat`. Stop it with Ctrl+C.

Options: `python server.py --no-browser`, or set `PORT=9000` to change the port.

## Filters

| Filter | Welcome to the Jungle | Working Nomads |
|---|---|---|
| Keywords (titles only, or titles + descriptions/tags) | ✓ | ✓ |
| Country / city | ✓ | "Same country" matches jobs open to that country, plus "work from anywhere" jobs if ticked |
| My experience (max years) | uses the posting's minimum years | Entry ≈ 0, Mid ≈ 2, Senior ≈ 5 years |
| Job category | WTTJ categories | WN categories |
| Contract | ✓ | full-time / part-time / freelance |
| Work mode (remote / hybrid / on-site) | ✓ | remote only, so it's hidden when you ask for non-remote |
| Posted within, language | ✓ (language: WTTJ only) | ✓ (posted within) |

Filters, saved (★) jobs and the "already opened" list are kept in your browser's local storage.

## Seen (👁) and New

The app remembers one date per source: the publish time of the **newest job any of your searches returned**. When you open the app, it takes that date from your last visit, and every listing published at or before it shows 👁; newer ones show **New** (the header counts them). Your searches during this visit move the date forward for next time. A search only counts after it's been on screen for 3 seconds, so half-typed keywords don't.

- "Hide seen jobs (👁)" in the sidebar shows only listings newer than the mark (exact, filtered on the server).
- "Clear seen history" starts over.
- Stored in `data/seen.json`: just two timestamps, e.g. `{"wttj": 1792231321, "wn": 1792321531}`.
- Since it compares dates, not specific jobs, older listings under a filter you've never searched before also show as seen.

## How it gets the data

- **WTTJ**: queries the same public Algolia search index the WTTJ website uses (credentials are read from `welcometothejungle.com/api/env` at startup, the same way your browser gets them).
- **Working Nomads**: downloads their public job feed once (read-only) and refreshes it every 30 minutes; filtering happens locally.

Both are unofficial: if either site changes its internals, that source will show an error in the app while the other keeps working.

## Remote job scanner (`scan.py`)

A command-line scan for remote TypeScript / React / Node roles that someone outside the US/EU can apply to. It checks:

- the public job boards (Greenhouse, Lever, Ashby) of about 170 remote-friendly companies;
- the Remotive, Remote OK and Himalayas feeds (We Work Remotely was removed: applying there needs a paid subscription);
- **on-site jobs with relocation** (the `relocation` column says which kind; visa support is unverified, so check the ad; the remote-location filter is skipped for these):
  - Arbeitnow's visa-sponsorship filter (mostly Germany / Netherlands / EU; ads that need German are dropped);
  - Bayt searches in the UAE, Saudi Arabia, Qatar and Morocco. Jobs for nationals only, senior/management levels and ads older than 30 days are dropped. Countries and searches are `BAYT_COUNTRIES` / `BAYT_SEARCHES` in `scan.py`.

```
python scan.py          # only matches you haven't been shown before
python scan.py --all    # every current match
```

Double-clicking `scan.bat` does the same. Everything it keeps is in `data/` (git-ignored):

- `data/applied.txt`: companies to skip, one per line (matched as part of the company name).
- `data/scan_seen.json`: URLs of matches already shown.
- `data/scan_latest.csv`: every match from the last run, to open in a spreadsheet.

To add companies, put their board name into `GREENHOUSE`, `LEVER` or `ASHBY` at the top of the file (the part after `boards.greenhouse.io/`, `jobs.lever.co/` or `jobs.ashbyhq.com/`). The title, stack and location filters are the regexes below those lists.

It's tuned for a frontend-leaning developer with about 2 years of experience: backend-only titles are skipped, postings whose description asks for more than `MAX_YEARS` (3) years are dropped, and senior-sounding titles are kept but marked `senior`, since some of them only ask for 2 years.

## Startup outreach (`outreach.py`)

Finds startups that announced a seed or pre-seed round in the last week. These are usually hiring, and the founders still hire themselves. It reads Google News and a few startup news feeds, skips science and hardware companies, guesses each company's website and lists what it finds there: the stack (Next.js, React, mobile apps), open roles on Greenhouse / Lever / Ashby / Workable, the careers page, founder names and emails published on the site.

```
python outreach.py                   # new rounds from the last 7 days
python outreach.py --days 14         # look further back
python outreach.py --all             # include companies shown before
python outreach.py lookup acme.com   # the same lookup for one company, e.g. from a LinkedIn post
python outreach.py linkedin          # links to LinkedIn posts from the last 24h, to open in your browser
```

The website is guessed from the name (`acme.com`, `acme.ai`, `getacme.com`...), so a common name can point to the wrong company: check the site before writing. It doesn't send anything. Results go to `data/outreach_latest.csv` (with links to the news articles), and shown companies are remembered in `data/outreach_seen.json`.

### Outreach tab in the web app

`python server.py`, then the **Outreach** tab. It shows the same startups as cards:

- **Find new seed rounds** runs the search above (about a minute). Companies found by the command line show up here too.
- **Add a company**: give a website, and optionally paste a LinkedIn post or its link; emails in the post are picked up.
- Each card has the news, stack, engineering jobs, careers page, people and emails (it says whether each email came from the post or the company's site). Click an email to put it in "To".
- **Write email** opens notes for that company (what it does, the news and amount, who to write to, their stack and roles, which parts of your CV fit, keywords, a 3-point structure) above an empty form: no template, you write it. A word counter turns red past 150 words. The "fit" lines come from `FIT` in `static/index.html`; edit them when your CV changes. Drafts are saved as you type. **Open in Gmail** opens Gmail's compose window with your text (attach your CV there, then send it yourself); **Open in mail app** uses your default mail program.
- **✎ Draft with AI** (optional) asks Claude for a short draft built from the card's notes and your CV, in English or French. Anything you typed in the body is used as notes for the angle. Read and edit it before sending; **Undo draft** puts your text back. If Claude Code is installed (the `claude` command), it uses that, so it runs on your Claude subscription. Otherwise it uses the Anthropic API (`pip install anthropic` + `ANTHROPIC_API_KEY`, billed as credits). Force one with `JOBFINDER_DRAFT=subscription` or `JOBFINDER_DRAFT=api`. The CV is read from `data/cv.md`, `../career-ops/cv.md`, or the path in `JOBFINDER_CV`; contact lines (phone, email) are removed first.
- **Mark contacted** saves the date and adds the company to `data/applied.txt`. After 6 days without a "They replied", the card says "follow up?". **Skip** hides a company.
- The LinkedIn chips open the last-24h post searches in your browser.

Everything is kept in `data/outreach_companies.json`.
