# Ships Open

On most cruises the casino and shops stay shut in port and open some time after the ship sails. Ships Open watches the ship's live position, estimates when that will be, and sends alerts to your phone.

Live site: https://shipsopen.com

![A ship leaving Miami, with the predicted path to the opening point and the estimated time](docs/desktop.jpg)

*Demo position, not a real fix. Map tiles © Esri.*

## How it works

1. **Position.** A background task listens to the [aisstream.io](https://aisstream.io) websocket for the regions where cruise ships sail and keeps only the ships people follow (`app/ais.py`).
2. **Path.** The ship is matched to one of 17 stored harbor exits. Off those, it steps seaward, picking the heading that gains the most distance from land (`app/planner.py`).
3. **Distance to land.** Geodesic distance to Natural Earth coastlines, with a finer coast around the ports, because the coarse one has no Miami Beach (`app/geo.py`).
4. **Time.** Path length and a speed profile give the estimate. Ports with an observed opening use that distance instead of the default 3 nautical miles (`app/calibration.py`, `app/predict.py`).
5. **Alerts.** A small state machine decides what is news: moving, 90 / 60 / 45 / 30 / 15 minutes left, open, or location lost (`app/worker.py`).

Most of the work, and most of the tests, went into step 5. A ship turning onto its berth looks like a ship leaving. A position that has not updated looks like a ship that has stopped. Each of those once sent a wrong alert, and now has a test.

## No accounts

Each browser makes a random id and sends it with every request; its ships belong to that id (`app/guard.py`). A `/#id=...` link moves the id to another device. A notification topic belongs to the first browser that uses it, so nobody can take over someone else's alerts by typing their topic.

All alerts leave from one server through [ntfy](https://ntfy.sh), a free service, so requests are rate limited, followed ships are capped, and failed sends back off from 30 seconds to 10 minutes.

## Run it

Python 3.11 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
export AISSTREAM_API_KEY=...   # free, from aisstream.io
.venv/bin/uvicorn app.main:app
```

Then open http://127.0.0.1:8000. Without a key the site runs, but no positions come in.

With Docker:

```bash
cp shipsopen.env.example shipsopen.env   # add your key
docker compose up --build
```

## Tests

```bash
.venv/bin/pytest -q
.venv/bin/ruff check .
```

They need no network. The browser tests are skipped unless you also run `pip install -e '.[browser]'` and `playwright install chromium`.

## Limits

- Times are estimates. The ship decides when to open, and local rules differ by port.
- AIS coverage has gaps offshore. The live site has a fallback position source that is not in this repo.
- `data/itineraries.json` holds four past sailings, kept as sample data for the tests.
- Not affiliated with any cruise line.

## Data

Coastlines are from [Natural Earth](https://www.naturalearthdata.com) (public domain). Map tiles are from Esri and load in the browser.

## License

MIT
