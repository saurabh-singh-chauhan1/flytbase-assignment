# CLAUDE.md

FlytBase campus assignment: a Drone Security Analyst Agent. Deadline 10 Dec 2026, 6 PM IST.
Read `docs/PROJECT_GUIDE.md` first. It has the problem, challenges, steps, layout and remaining checklist.

## Commands
- Run: `streamlit run app.py`
- Test: `python -m pytest -q` (29 tests, must stay green)
- Experiments: `python experiments/ablation_alert_noise.py`, `python experiments/vlm_consistency.py`, `python experiments/text_parser_vs_vlm.py` (offline; results in `experiments/RESULTS.md`)
- Report PDF: `bash docs/export_pdf.sh` (pandoc + Chrome)

## Rules
- Never commit API keys. Gemini key lives in `.streamlit/secrets.toml` (gitignored) / Streamlit Cloud secrets as `GEMINI_API_KEY`.
- `private/` holds the confidential assignment PDF. It is gitignored. Never commit or publish it.
- Alert rules stay deterministic Python. The LLM does perception (video) and open Q&A only.
- Keep every analyzer returning `drone_agent.analyzer.Detection`, so the tracker, rules and index stay unchanged.
- Deployed from `main` on Streamlit Community Cloud. A push to main redeploys.
