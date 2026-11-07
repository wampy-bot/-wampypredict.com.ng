# Football Predictor (fpred)

Predicts football match markets as probabilities: 1X2, double chance (1X / X2),
over/under 1.5 and 2.5 goals, both teams to score, corners, fouls, red cards and
woodwork hits.

The design and roadmap are in [docs/architecture.md](docs/architecture.md).

## Setup (Windows, PowerShell)

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync          # create .venv and install dependencies
uv run pytest    # run the tests
```

## Rules

- Predictions use only data available before kickoff.
- API keys live in `.env` (never committed). `.env.example` lists the keys with empty values.
- Only use data sources whose terms allow it. No scraping of sites that forbid it.
- Predictions are probabilities, not guarantees.
