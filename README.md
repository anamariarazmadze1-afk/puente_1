# Puente - crisis help matcher

Puente helps NGO coordinators during a flood: people send short, messy messages offering help ("I have a van") or asking for it ("my grandma is trapped").
An LLM turns each message into structured data, puts it on a map and proposes matches between offers and needs, each with a one-line reason; a coordinator approves every match.
Life-threatening messages skip the queue: the sender is told to call 112 and the coordinator gets a red alert. (Esade university project; the demo is a fictional Valencia flood drill with fake people and phone numbers.)

![Coordinator dashboard: map with need-to-offer lines and the match queue](docs/screenshots/dashboard.jpg)

**Live app:** _link coming after the Streamlit Community Cloud deploy_

- Coordinator dashboard: `/` (needs the coordinator PIN)
- Public message form (mobile): `/send_message`
- Confirm page for the simulated notifications: `/confirm?t=<token>` (links appear on approved match cards after "Notify both sides")

## Run it locally (Windows PowerShell)

Needs Python 3.12 (tested with 3.12.10).

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in:

```
ANTHROPIC_API_KEY=...        # your Anthropic API key
COORDINATOR_PIN=...          # any PIN for the dashboard
PUBLIC_BASE_URL=http://localhost:8501
```

Then start the app and open http://localhost:8501:

```powershell
streamlit run app.py
```

If PowerShell blocks `activate`, call the venv's Python directly: `.venv\Scripts\python.exe -m streamlit run app.py`.

In the dashboard, press **Load seed messages** (40 demo messages, no API calls), then **Run matcher** (a few cents of API calls at most).

On Streamlit Community Cloud, put the same three values in the app's secrets instead of `.env`. The database is rebuilt on every restart: press **Load seed messages** again.

## Tests and eval

```powershell
python tests/test_store_matches.py      # offline checks of the store, matcher filter and notifications (no API calls)
python tests/test_extractor_tool.py     # offline checks of the geocode tool loop and the red-first form path
python scripts/test_api.py              # one small API call to check the key works
python eval/run_eval.py --run 7         # full eval: extractor + judge on eval/cases.csv, saves eval/results/eval_run7.*
python eval/run_eval.py --rescore 6     # re-score a saved run, no API calls
```

The eval uses 15 new cases (not the seeds) and the rubric in [eval/rubric.md](eval/rubric.md). The latest run (run 7, with the v1.5 geocode tool) scored 0.93 weighted and passed; results are in [eval/results/](eval/results/).

## Folder structure

```
app.py                  coordinator dashboard (Streamlit UI only)
pages/
  send_message.py       public message form (mobile)
  confirm.py            public confirm page for simulated notifications
puente/
  config.py             constants: demo clock, towns, match radius, models, item list
  settings.py           secrets: Streamlit secrets first, .env locally
  extractor.py          LLM: message -> structured data (schema-checked), with the geocode tool loop
  matcher.py            code filter + LLM ranking of candidate offers, run summary
  guardrails.py         input wrapping, red keyword safety net, code-set flags
  store.py              SQLite: messages, items, matches, events, tokens, LLM calls
  intake.py             public form pipeline (extract, geocode, store)
  replies.py            on-screen replies in ES/CA/EN
  notify.py             simulated notification texts and confirm tokens
  seed.py               load the seed extraction into the database
  tools/geocode.py      OpenStreetMap Nominatim with a local cache, haversine distance
  tools/geocode_tool.py the geocode_location tool the extractor model can call
prompts/                prompt text (markdown), loaded at runtime
data/                   seed messages and the geocode cache
eval/                   cases, rubric, eval runner and results
scripts/                API check and seed/matcher runs
tests/                  offline tests
docs/                   agent log, known limitations, screenshots
.streamlit/config.toml  theme, hidden page links
```

## More

- [AGENTS.md](AGENTS.md) - full spec and rules (also the instructions for the coding agent)
- [docs/agent-log.md](docs/agent-log.md) - how we used the coding agent, task by task
- [docs/known-limitations.md](docs/known-limitations.md) - what Puente does not do (yet)
