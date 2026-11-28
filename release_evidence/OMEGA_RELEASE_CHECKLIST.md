# Operation Omega — Release Checklist

## Automated & Technical Gates (Verified on `release/omega`, HEAD `b4297ff`)
- [x] Backend `pytest -q -W error::sqlalchemy.exc.SAWarning`: **165 passed** (`21.56s`, `0` SAWarnings, `0` Alembic deprecation warnings).
- [x] Frontend `npm run typecheck`: **0 errors**.
- [x] Frontend `npx vitest run`: **15 files, 102/102 passed**.
- [x] Frontend `npm run build`: **succeeded** (`3.41s`).
- [x] Dependency audits: `pip-audit` (`0` vulnerabilities), `npm audit` / `npm audit --omit=dev` (`0` vulnerabilities), `pip check` (`No broken requirements found`).
- [x] Model integrity: `scripts/setup_models.py --verify-only` (**6/6 `[OK]`**).
- [x] Cross-browser Playwright E2E + Axe WCAG 2.2 AA (`127.0.0.1:8000` live `uvicorn`): Chromium open (`3 passed, 1 skipped`), Chromium protected demo (`1 passed, 1 skipped`), Edge (`3 passed, 1 skipped`), WebKit (`3 passed, 1 skipped`), `0` Axe violations, `0` 320px overflow.
- [x] Docker Compose reproducibility: `config`, `--profile local-llm config`, `build`, `up -d` (`/health`, `/ready`, `/`, `/manifest.webmanifest`), `restart backend` persistence, and `down -v` cleanup.
- [x] SQLite WAL backup/verify/restore: `scripts/backup_db.py` (`restore_status="ok"`).
- [x] Live LFM3 + `faster-whisper-small` benchmarks & concurrency health (`235/235` HTTP `200` during inference/STT).
- [x] Documentation & 12 `release_evidence/OMEGA_*` files reconciled with verified outputs.

## Physical & Human QA Gates (Pending Team Execution)
- [ ] Record 30 genuine human audio clips (`tests/fixtures/human_speech_manifest.json`) and run `scripts/eval_human_speech.py`.
- [ ] Author & run Aryan's 50-case blind unseen QA evaluation (`tests/fixtures/unseen_eval_template.json`).
- [ ] Execute physical Wispr Flow desktop dictation test (`docs/HUMAN_QA_CHECKLIST.md` #3).
- [ ] Execute physical browser microphone allow/deny/cancel test (`docs/HUMAN_QA_CHECKLIST.md` #2).
- [ ] Execute physical NVDA (Windows) and VoiceOver (macOS) screen-reader checks (`docs/HUMAN_QA_CHECKLIST.md` #7, #8).
- [ ] Verify physical mobile/desktop PWA install (`beforeinstallprompt` / standalone mode).
- [ ] Validate native ARM64 VM Docker build/runtime if deploying to OCI Ampere A1.
