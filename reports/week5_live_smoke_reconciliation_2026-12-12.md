# Week 5 live-smoke evidence reconciliation (2026-12-12)

Three live-smoke JSON files are retained in `reports/`. They are sequential
runs of the same three questions, not three independent results.

| File | Q01 | Q09 | Q16 | Interpretation |
|---|---|---|---|---|
| `week5_live_smoke.json` | `blocked_unverified_claims` | `blocked_unverified_claims` | `refused_as_expected` | Historical pre-fix run. |
| `week5_live_smoke_postfix_2026-12-10.json` | `blocked_unverified_claims` | `passed` | `refused_as_expected` | Intermediate post-fix run; Q01 still blocked. |
| `week5_live_smoke_postfix_2026-12-10_144702.json` | `passed` | `passed` | `refused_as_expected` | Authoritative final run; all three outcomes as expected. |

The authoritative run is the timestamped file
`week5_live_smoke_postfix_2026-12-10_144702.json`. Earlier files are kept as
historical evidence and must not be cited as the final result.

## Q01 evidence

The final Q01 answer returns the two products supported by the retrieved local
texts:

- MELOX 15 mg (meloxicam, MEDOCHEMIE LTD)
- MELOX 7.5 mg (meloxicam, MEDOCHEMIE LTD)

Both emitted sentences were matched to their cited source sentences. The
question's broader expected answer also names suspension and suppository forms;
the local corpus does not support them, so they are not claimed.

## Q09 evidence

The final Q09 answer is the deterministic graph answer for the class-level
ibuprofen + ramipril (AINS + IEC) precaution. The ANSM passage and graph path
were verified. The answer does not assert the benchmark's additional acute
renal-failure claim because the matched passage does not state it.

## Q16 evidence

Q16 is refused as out of scope, as expected.

## Test counts

- Focused command
  `python -m unittest tests.test_week5_integration tests.test_rag_pipeline tests.test_citation_guard`
  ran **50 tests**, all passed on 2026-12-12.
- Full suite `python -m unittest discover -s tests -p "test_*.py"` ran
  **143 tests**, all passed on 2026-12-12.

The older summary figures (44 focused / 122 full) were stale.
