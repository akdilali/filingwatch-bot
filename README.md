# FilingWatch Bot

A Python bot that watches new USPTO trademark filings, picks the most interesting ones and posts them to X. It also posts SEC funding alerts and a daily tech news digest.

> **Status:** posting is paused. The scan and scoring pipeline runs against the official USPTO TSDR API, but the X API no longer accepts posts without paid credits (HTTP 402), so the daily schedule is switched off.

## How it works

```mermaid
flowchart LR
    tsdr["USPTO TSDR API"] --> scan["Incremental scan<br/>tsdr_scraper.py"]
    scan --> score["Scoring and filters<br/>main_v2.py, weird_filter.py"]
    score --> pick["Top filings,<br/>not posted before"]
    pick --> visual["Drawing or card image<br/>visuals.py"]
    visual --> post["Post to X<br/>Tweepy + AI comment"]
    scan --> history[("history.json")]
    history --> weekly["Weekly stats<br/>analyzer.py"]
    weekly --> post
```

1. **Incremental scan** – `tsdr_scraper.py` reads new filings from the official USPTO TSDR API. It finds the latest trademark serial number, compares it with the last serial stored in the state file and fetches only the filings in between, 25 serial numbers per request and under the API limit of 60 requests per minute. If the bot has been offline for a long time, the catch-up is capped at the latest 2,000 filings.
2. **Scoring** – `main_v2.py` gives each filing an importance score based on the owner (well-known companies), technology keywords and popular sectors. `weird_filter.py` flags unusual filings; at most one of those is posted per day.
3. **Selection** – the top two filings per run are selected. Anything already listed in `posted_tweets.json` is skipped, so a filing is never posted twice.
4. **Visuals** – if the filing has an official drawing it is downloaded; otherwise `visuals.py` renders a card image with Pillow.
5. **Posting** – tweets are sent through the X API with Tweepy, with a short AI-written comment (OpenAI `gpt-4o-mini`).
6. **History and weekly stats** – every scanned filing is appended to `history.json`. On Mondays `analyzer.py` builds a weekly statistics tweet from it.

## Other jobs

- `sec_bot.py` – reads the SEC EDGAR Form D feed and posts funding rounds of USD 20 million or more.
- `tech_news.py` – posts items from Techmeme, Product Hunt and GitHub Trending.

## Scheduling

The bot is built to run on GitHub Actions once a day. After each run the workflow commits the state files back to the repository, which gives the bot persistence without a database. The workflow is kept in `deploy/github-actions/daily_bot.yml` for reference; move it to `.github/workflows/` to enable it.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # add your USPTO, X and OpenAI keys
python main_v2.py preview   # show candidates without posting
python main_v2.py run       # scan and post
```

## Tests

The scoring rules and the unusual-filing filter are covered by unit tests, which also run on GitHub Actions.

```bash
pip install pytest
python -m pytest
```

## Built with

Python, Requests, BeautifulSoup, USPTO TSDR API, Tweepy, Pillow, OpenAI API, GitHub Actions
