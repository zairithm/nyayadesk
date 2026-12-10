# Contributing

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pre-commit install
streamlit run app.py
```

## Before you open a pull request

```bash
ruff check .        # lint, security, complexity ≤ 10, docstrings, annotations
mypy                # strict typing
pytest --cov=nyaya --cov=ui --cov-fail-under=85
```

CI runs the same three commands on every push.

## Conventions

- `nyaya/` is the engine and must not import Streamlit. `ui/` only renders. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
- Every function has a type-annotated signature and a docstring; public functions document Args and Returns.
- Tuning numbers are named module constants with a comment, never inline literals.
- Domain values use the enums in `nyaya/models.py` (`Action`, `Admission`, `Ruling`, …), not raw strings.
- A behaviour change comes with a test. Guard changes need a test in `tests/test_guard.py`, and any new
  Attack Lab item must keep the Attack Lab at 6/6 (`test_attack_lab_all_defended`).
- Never commit secrets: `.env` and `.streamlit/secrets.toml` are git-ignored; use `.env.example` as the template.
