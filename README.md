# Growth engine for a new city: map, outreach and ads in one app

**Live version: https://app-production-a80e296d.up.railway.app**
It asks for a login: type any user name and the shared password, which you get from the project owner.

    BUILD 1 map of ranked companies --signals--> BUILD 2 channels, drafts, practice call, CRM
            |                                          ^ "Ads that fit" and outreach sit side by side at each company
            +--target groups with counts--> BUILD 3 ads in rounds --results--> next round from the winners

One app, one database, one brand file (`outreach.yaml`: facts, allowed numbers, personas). A person decides at every step; nothing is sent or published.

Type a city. The engine finds companies in OpenStreetMap, Wikidata and current job ads, reads their websites,
checks them against the LEI register, ranks them twice and shows the best 50 on an OpenStreetMap map.

## Try the live version

1. Open the link above and log in.
2. Type a city and wait for the map. A new city takes a minute or two; one that was searched recently opens at once.
3. Click a company to see its facts, choose channels and get drafts. "Start simulated call" lets you play the prospect by voice, "Practise by typing" does the same in text.
4. Open "Create ads" for ads that fit the map, and "Open CRM" for all contacts.

All testers share one workspace: everyone can see, change and delete all entries. Please do not enter details of real people.
AI answers can be slow or fall back to simpler texts when Gemini is busy.

## Start on your own computer (Mac)

    cd "lead-engine"
    bash run.sh

Then open http://localhost:8000. The script starts Postgres and Redis with Docker if Docker is running,
otherwise with Homebrew. Stop the app with Ctrl+C.

Put your email in `.env` (`CONTACT_EMAIL`): OpenStreetMap and Wikidata ask apps to identify themselves.
Add a free Groq and/or Gemini key there to switch on the AI ranking. With both keys the calls run in parallel. Restart afterwards.

One-line or scheduled run for another city: `bash run.sh --city Hamburg --csv hamburg.csv`

## How the ranking works

1. **First rank:** all companies found, using public data only (size, industry, prominence).
2. **Research:** the best 80 get their website read: headcount, canteen, managing director, buying signals.
3. **Rerank:** a rule score out of 100. With an API key, the AI then reads all facts and gives its own fit score with a reason.
   Final score = 60% AI + 40% rules (`ai_weight` in `config.yaml`). Without a key, the rule score counts alone.

OpenStreetMap, Wikidata and the job board are queried at the same time, and up to 24 websites are read at once.
The map appears as soon as the rule ranking is ready and updates when the AI has finished (at most 60 s later).

Rule score:

| Factor | Points |
|---|---|
| Company size | 25 |
| Buying signals (current job ads count more than website keywords) | 30 |
| Industry fit | 20 |
| No canteen | 15 |
| Data reliability | 10 |

Change weights, radius, industries and models in `config.yaml`; the next search uses them.
Use "Search again" for a city that is already saved.

## Workflow and recheck

The page shows every LangGraph step live, with its time and details, and keeps this record in Postgres (`events` table):

    search (3 sources in parallel) -> first ranking -> read websites -> register and score
      -> recheck every fact -> show the map -> AI ranking -> check the AI texts -> save

- **Recheck every fact** compares each fact with the text it came from before anything is shown. It removes quotes that cannot be
  found again, headcounts that describe other companies ("for companies with 50 employees"), contacts that are not names, and
  facts from websites that do not mention the company.
- **Check the AI texts** rejects an AI judgement if it mentions a number, growth, hiring, benefits, a new site or a canteen that no
  source supports. The company then keeps its rule score.

This proves that facts match their source. It cannot prove that the source itself is right or up to date.

## Sources and reliability

| Source | Used for |
|---|---|
| OpenStreetMap (Overpass, Nominatim) | companies, exact location |
| Wikidata | large employers, headcount |
| Bundesagentur für Arbeit, Jobsuche | who hires office staff now, workplace address. Public key, but no officially documented API |
| Company website and job ad text | headcount, canteen, benefits, managing director |
| GLEIF LEI register | official name, seat and status. Covers only companies with an LEI |

A company confirmed by 3 or more independent sources is rated **high**, by 2 **medium**, by 1 **low**. If the company and Wikidata
disagree strongly on headcount, the card says so and the rating drops. Companies the register lists as inactive are removed.

## Build 2: outreach (in the company panel on the map)

Click a company on the map: its description opens on the right, with the channels, drafts, approval and practice call directly below.
Looking at a company does not save it. It enters the CRM when you write drafts or start a call for it. "Open CRM" shows all contacts.

**Nothing is ever sent or dialled.** There is no code for sending email, LinkedIn messages or phone calls.

    company data -> suggested channels -> YOU choose -> drafts -> YOU approve, edit, reject or ask for a rewrite
      -> simulated voice call (you play the prospect) -> CRM: status, next step, date, summary, objections, recording

- **Channels follow the data:** address, general email, phone, LinkedIn page, contact, size, industry and signals decide what is possible
  and suggested. Each suggestion shows its reason and the opt-in rule that applies.
- **Two LangGraph pauses** (`interrupt`) wait for a person. The state is in Postgres, so a review can continue after a restart.
- **Voice call:** Gemini Live (`gemini-3.8-live`) in the browser. The agent can only book listed slots. If voice is not available, the same
  agent works by typing. Recordings are saved in `data/recordings/`. On Gemini's free tier Google may use the content, so do not use real people.
- **Test companies** are invented and marked "Test". Add them on the CRM page. Real companies come from the map.
- Names of contacts are not sent to the AI: the greeting is added by the app itself.
- Texts, facts, personas and the voice are set in `outreach.yaml`. `SHEET_WEBHOOK_URL` in `.env` mirrors the CRM to your own Google Sheet.

Files: `app/outreach.py` channels, drafts, workflow · `app/call.py` voice agent · `app/crm.py` CRM · `app/crm_api.py` web API · `static/outreach.js` channels, drafts and call on both pages · `static/crm.*` CRM page

## Build 3: creative engine (page "Create ads")

**Nothing is published.** The result is a folder with files.

    brief -> plan -> write (Gemini, your system prompt) -> rules + AI reviewer -> draw -> look at the finished picture
      -> YOU choose (keep, edit, try again, create more) -> files -> results -> next batch from the winners

- **Brief:** persona, angle, hook, format, or an idea in your own words. The user picks how many ads (1 to 5) and whether they are images, videos or both. "Make a batch of 30" covers all 12 angles:
  12 images, 8 carousels, 7 videos, 3 audio stories. No angle and format pair comes twice.
- **Linked to the map:** the map you have open shows which situations its companies are in, for example how many hire office staff,
  and suggests the angle and audience (`segments` in `ads.yaml`). At each company on the map, "Ads that fit" shows matching ads or starts new ones.
  The ads speak about the city of that map ("Bald in Potsdam"); cities in `served` (`outreach.yaml`) get no launch ads.
  Company names never reach the writer or an ad: ads speak to a group, not to one firm.
- **Files:** `creatives/<date>_run-<n>_<kind>/` with the ads, `creatives.csv` (angle, persona, hook, hypothesis, first A/B test, tracking code) and `overview.html`.
  Chosen ads are copied to `creatives/chosen/`.
- **Quality check, three parts:** rules (length, numbers, reviews, customers, tax claims, "already in Nuremberg", buzzwords), an AI reviewer, and a check of the
  drawn picture (cut-off text, small type, overlaps, contrast). A failed text is rewritten up to twice, then replaced by the example text of its angle.
  Your own edits go through the same rules.
- **Drawings** are code (`app/ad_art.py`), not photos or generated images: no invented people and no invented food photos. The colours are an assumption, not an official brand guide.
- **Voice:** Gemini's speech model, otherwise the voice built into macOS. Chrome draws the pictures, ffmpeg comes with the Python packages.
- **Winner loop:** enter views, clicks and leads per ad. Thompson sampling then picks about 70% proven angles in new formats and 30% others. Simulated numbers are marked.

Files: `ads.yaml` angles, limits, batch mix · `prompts/creative_system_prompt.md` the writer's system prompt · `app/ads.py` pipeline · `app/ad_art.py` drawings ·
`app/ad_render.py` pictures, video, sound · `app/ads_api.py` web API · `static/ads.*` page

## Build 4: inbound asset (page "Inbound")

The **Lunch-Check 2027** tells an office, HR or finance manager what a meal subsidy costs per month and whether wage tax is due (values for 2027: 4.70 € official meal value, up to 7.80 € per working day). Whoever wants the result by email leaves name, company, email and headcount.

1. The visitor sends the form on the public page (Google Apps Script hosts it).
2. The script writes the lead and a task into your Google Sheet and sends the result by email. **In test mode (the default) every email goes only to your own inbox.**
3. The app reads new rows every minute. Each becomes a CRM record with its consent, a next step and a date. Agreement to an AI call unlocks that channel.
4. Each chosen ad has "Copy link". Leads that come through it are credited to that ad in the ad results.

To put it online, open the page "Inbound" and follow the six steps. To test without going online, use "Open the page here": the lead lands in the CRM and nothing is emailed. The calculation exists once in the page and once in `app/leads.py`; a test compares them on 300 cases.

The link and the secret of the script are stored in `data/lunch_check.json`. Do not share that file. This is a prototype: before real use it needs Bella&Bona's own domain, imprint and privacy notice.

## Put it online

The live version runs on Railway: this app, Postgres, Redis and one disk mounted at `/storage`. It has its own data, separate from any local copy.
`Dockerfile` builds the app and `start-online.sh` starts it. To publish a change (needs the Railway CLI and access to the project):

    railway up --service app

| Variable | Use |
|---|---|
| `APP_PASSWORD` | Shared password for all visitors. The app does not start online without it. |
| `DATABASE_URL`, `REDIS_URL` | Postgres and Redis (required) |
| `STORAGE_DIR` | Where the disk is mounted, `/storage` by default |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | AI features (optional) |
| `CONTACT_EMAIL` | Identifies the app to OpenStreetMap and Wikidata |

Set them in Railway, never in the code. `app/gate.py` checks the password for every page, the API and the calls; on your own computer it is off
while `APP_PASSWORD` is empty. Run only one copy of the app, because searches and ad rounds run inside it.

## Tests

With Docker running:

    docker compose up -d --wait
    .venv/bin/pip install pytest
    .venv/bin/python -m pytest -q

The tests use a simulated internet, their own database (`leads_test`) and Redis db 9. Without Docker, point `TEST_ADMIN_URL` (Postgres) and
`TEST_REDIS_URL` at your own servers. `bash run.sh` creates `.venv` on its first start.

## Where data is stored

- **Postgres:** `searches`, `companies` (the ranked 50), and the LangGraph checkpoints that let a stopped search continue.
- **Redis:** map tiles (30 days), city and address lookups, source data, website text, AI answers.
- **Files:** call recordings and the Lunch-Check settings in `data/`, finished ads in `creatives/`. Online, both folders are on the Railway disk.

## Files

`app/graph.py` LangGraph workflow · `app/sources.py` OpenStreetMap and Wikidata · `app/jobs.py` job ads · `app/register.py` LEI register ·
`app/website.py` website reader ·
`app/scoring.py` filter and score · `app/recheck.py` fact and AI text checks · `app/steps.py` live view · `app/llm.py` AI rerank with fallback · `app/store.py` Postgres · `app/cache.py` Redis ·
`app/main.py` web API and tile cache · `app/gate.py` password for the online version · `static/` map page · `tests/` tests with a simulated internet

## Limits to know

- Headcount is company-wide, not per site. "Not public" and "Unknown" mean exactly that.
- Signals are keyword matches on the company's own pages. Check the quoted sentence before relying on one.
- Managing directors come from the public legal notice. They are personal data: keep them only as long as needed.
- Map data © OpenStreetMap contributors (ODbL). The public tile server is for light use, not for a product with many users.
