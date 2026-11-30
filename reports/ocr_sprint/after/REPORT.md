# Printout group — real handwriting on printed templates

**Separate from the synthetic results; never averaged with them.** n = **28 cheques** (no duplicate page confirmed, none excluded).

- capture: Adobe Scan for Android, auto-crop + enhancement, ~130–170 DPI, few writers
- date plausibility window while reading: **off** (writers used arbitrary dates)
- mode: presenting · decision clock: real calendar date 2026-11-30 (not derived from any ground-truth date)
- writers: 2 (writer_id in labels.csv) — small n, few writers: treat every percentage as indicative only

## Fields

`confident share` = share marked *confident*; `acc@confident` = accuracy among those; `silent error` = confident but wrong, as a share of all cheques with that field.

| field | n | exact match | confident share | acc@confident | silent error |
|---|---:|---:|---:|---:|---:|
| bank_block (text) | 28 | 3.6% | 0.0% | n/a | n/a |
| ifsc (text) | 28 | 50.0% | 46.4% | 84.6% | n/a |
| account_number (text) | 28 | 100.0% | 100.0% | 100.0% | 0.0% |
| payee (text) | 28 | 17.9% | 0.0% | n/a | 0.0% |
| amount_words (text) | 28 | 14.3% | 25.0% | 28.6% | n/a |
| amount_figures (text) | 28 | 3.6% | 10.7% | 0.0% | n/a |
| date (text) | 28 | 32.1% | 0.0% | n/a | n/a |
| micr_line (text) | 28 | 14.3% | 14.3% | 100.0% | n/a |
| **amount_paise@amount_words** | 28 | **42.9%** | 25.0% | 100.0% | 0.0% |
| **amount_paise@amount_figures** | 28 | **25.0%** | 10.7% | 100.0% | 0.0% |
| **date_iso** | 27 | **33.3%** | 0.0% | n/a | 0.0% |
| **cheque_number** | 28 | **17.9%** | 14.3% | 100.0% | 0.0% |

Cheques with ≥1 silent critical error: **0.0%**

Text exact match compares the raw transcription (e.g. `Ten thousand only` vs `Rupees Ten Thousand Only` differ); amounts and dates are judged on the normalised value (`amount_paise@…`, `date_iso`).

## Decisions (presenting mode)

- system: {'NEEDS_REVIEW': 28} · deciding rules: {'RL-01': 9, 'EX-01': 18, 'field:payee': 1}
- oracle (same rules on the ground-truth values, same clock): {'REJECTED': 12, 'ON_HOLD': 15, 'NEEDS_REVIEW': 1}
- automation rate **0.0%** (0 cheques) · wrong automatic decisions **0**
- the oracle is dominated by RL-01 / RL-02 because the written dates are arbitrary relative to the clock; dates are never auto-confident (thresholds: date = null), so the system routes those cheques to review.

## Per cheque (ground truth vs prediction · state)

✓ = predicted value equals ground truth (normalised); state in brackets.

| page | tpl | words GT | words pred | figures GT | figures pred | payee GT | payee pred | date GT | date pred | decision |
|---|---|---|---|---|---|---|---|---|---|---|
| 01 | 14 | ₹14,00,000 | ₹14,00,000 ✓ (confident) | ₹14,00,000 | ₹1,40,000 (uncertain) | K. RAM NARAYANAN | K. RAM NARAYAN (uncertain) | 2014-04-12 | 2014-04-12 ✓ (uncertain) | NEEDS_REVIEW (EX-01) |
| 02 | 25 | ₹18,92,000 | — (uncertain) | ₹18,92,000 | ₹1,81,92,000 (uncertain) | L. MANASA DEVI | LIPPONAUGA . DEUX (uncertain) | 2050-12-22 | 2057-12-22 (uncertain) | NEEDS_REVIEW (EX-01) |
| 03 | 23 | ₹14,000 | ₹14,000 ✓ (confident) | ₹14,000 | ₹14,000 ✓ (confident) | M. KIRAN | M.I. KI. VAN (uncertain) | 2047-07-09 | 2047-07-09 ✓ (uncertain) | NEEDS_REVIEW (field:payee) |
| 04 | 27 | ₹42,39,000 | — (uncertain) | ₹42,39,000 | — (uncertain) | N. SHARANYA | IJL. SHARANGA (uncertain) | 2040-04-04 | 2067-04-06 (uncertain) | NEEDS_REVIEW (EX-01) |
| 05 | 29 | ₹17,00,000 | ₹17,00,000 ✓ (uncertain) | ₹17,00,000 | ₹1,10,000 (uncertain) | H. SHARANYA | H. STARRAYA (uncertain) | 2040-10-21 | 2042-10-21 (uncertain) | NEEDS_REVIEW (EX-01) |
| 06 | 24 | ₹20,32,000 | — (uncertain) | ₹20,32,000 | ₹2,03,20,004 (uncertain) | M. KISHORE | MCKISPHERE (uncertain) | 2032-11-19 | 2032-11-17 (uncertain) | NEEDS_REVIEW (EX-01) |
| 07 | 22 | ₹42,84,000 | — (uncertain) | ₹42,84,000 | ₹42,21,000 (uncertain) | K. SANDEEP | K. SANDEEP ✓ (uncertain) | 2015-10-03 | 2015-10-02 (uncertain) | NEEDS_REVIEW (RL-01) |
| 08 | 26 | ₹20,30,000 | — (uncertain) | ₹20,30,000 | ₹3,30,000 (uncertain) | V. SUKUMAR | V. SOUKUMAN (uncertain) | 2030-03-03 | — (uncertain) | NEEDS_REVIEW (EX-01) |
| 09 | 28 | ₹42,96,000 | ₹42,96,000 ✓ (uncertain) | ₹42,96,000 | ₹42,96,000 ✓ (uncertain) | K. NAVDEEP | K. NAVDEEP ✓ (uncertain) | 2060-02-02 | — (uncertain) | NEEDS_REVIEW (RL-01) |
| 10 | 21 | ₹56,64,000 | — (uncertain) | ₹56,64,000 | ₹5,66,10,004 (uncertain) | L. CHINMAYI | LE CHINANGUI (uncertain) | 2022-10-16 | 2022-10-16 ✓ (uncertain) | NEEDS_REVIEW (RL-01) |
| 11 | 19 | ₹74,86,000 | — (uncertain) | ₹74,86,000 | ₹7,48,400 (uncertain) | S. DAMAYANTHI | S. DAMAYANTHI ✓ (uncertain) | 2040-04-03 | 2047-06-02 (uncertain) | NEEDS_REVIEW (EX-01) |
| 12 | 17 | ₹76,94,000 | — (uncertain) | ₹76,94,000 | — (uncertain) | J. SUKUMAR | TO SEPTEMBER (uncertain) | 31042046 (invalid date) | — (uncertain) | NEEDS_REVIEW (EX-01) |
| 13 | 15 | ₹76,92,000 | — (uncertain) | ₹76,92,000 | ₹76,92,000 ✓ (uncertain) | J. SATHISH | I SATHESH (uncertain) | 2028-08-17 | 2028-08-17 ✓ (uncertain) | NEEDS_REVIEW (EX-01) |
| 14 | 05 | ₹97,00,000 | ₹97,00,000 ✓ (uncertain) | ₹97,00,000 | ₹9,10,00,001 (uncertain) | K. ARUNA | K. ARENA (uncertain) | 2050-01-29 | 2050-01-29 ✓ (uncertain) | NEEDS_REVIEW (EX-01) |
| 15 | 03 | ₹1,00,000 | ₹1,00,000 ✓ (confident) | ₹1,00,000 | ₹1,00,000 ✓ (confident) | N. SURESH | NY. SPREGH (uncertain) | 2019-09-11 | 2019-09-11 ✓ (uncertain) | NEEDS_REVIEW (RL-01) |
| 16 | 01 | ₹90,000 | — (uncertain) | ₹90,000 | ₹90,000 ✓ (uncertain) | V. SUMATHI | VISPERING THE (uncertain) | 2004-08-15 | 2064-08-15 (uncertain) | NEEDS_REVIEW (EX-01) |
| 17 | 04 | ₹7,00,000 | ₹7,00,000 ✓ (confident) | ₹7,00,000 | ₹10,00,000.10 (uncertain) | V. CHITRA | WCHETRA (uncertain) | 2034-05-25 | — (uncertain) | NEEDS_REVIEW (EX-01) |
| 18 | 00 | ₹10,000 | ₹10,000 ✓ (confident) | ₹10,000 | ₹10,000 ✓ (confident) | N. RAJESH | N. RAJESH ✓ (uncertain) | 2005-12-30 | — (uncertain) | NEEDS_REVIEW (RL-01) |
| 19 | 13 | ₹84,00,000 | — (uncertain) | ₹84,00,000 | ₹84,000 (uncertain) | K. RAMANA | K. RAMAYA (uncertain) | 2012-11-22 | 2012-11-22 ✓ (uncertain) | NEEDS_REVIEW (RL-01) |
| 20 | 11 | ₹74,90,000 | — (uncertain) | ₹74,90,000 | ₹7,41,90,000 (uncertain) | E. RENUKA | E. RENUKA ✓ (uncertain) | 2040-03-14 | 2047-03-14 (uncertain) | NEEDS_REVIEW (EX-01) |
| 21 | 09 | ₹46,79,000 | ₹46,79,000 ✓ (confident) | ₹46,79,000 | ₹4,619.02 (uncertain) | C. NATRAJ | C. NATURAL (uncertain) | 2020-10-11 | — (uncertain) | NEEDS_REVIEW (EX-01) |
| 22 | 07 | ₹76,000 | — (uncertain) | ₹76,000 | ₹1,60,001 (uncertain) | V. SUVERCHALA | U. SOUVERNAGH (uncertain) | 2001-11-10 | 2001-11-15 (uncertain) | NEEDS_REVIEW (RL-01) |
| 23 | 12 | ₹96,000 | ₹96,000 ✓ (uncertain) | ₹96,000 | ₹9,61,001 (uncertain) | J. VASUDEV | I. VASUDEV (uncertain) | 2010-01-11 | 2011-01-17 (uncertain) | NEEDS_REVIEW (EX-01) |
| 24 | 08 | ₹17,00,000 | ₹17,00,000 ✓ (confident) | ₹17,00,000 | ₹17,00,084 (uncertain) | B. SURAJ | B. SORAJ (uncertain) | 2025-12-14 | 2025-12-14 ✓ (uncertain) | NEEDS_REVIEW (EX-01) |
| 25 | 06 | ₹39,00,000 | ₹39,00,000 ✓ (uncertain) | ₹39,00,000 | — (uncertain) | M. ANUMITHA | PTI. ANGMITHA (uncertain) | 2027-10-09 | 2021-10-09 (uncertain) | NEEDS_REVIEW (RL-01) |
| 26 | 20 | ₹42,79,000 | — (uncertain) | ₹42,79,000 | — (uncertain) | Y. ANANYA | TO AVANGA (uncertain) | 2019-09-09 | 2019-09-09 ✓ (uncertain) | NEEDS_REVIEW (RL-01) |
| 27 | 18 | ₹66,82,000 | — (uncertain) | ₹66,82,000 | ₹66,82,000 ✓ (uncertain) | G. VENUGOPAL | GAVENGOPAL (uncertain) | 2041-09-06 | — (uncertain) | NEEDS_REVIEW (EX-01) |
| 28 | 16 | ₹22,96,000 | ₹72,96,000 (uncertain) | ₹22,96,000 | ₹2,296 (uncertain) | S. VINODINI | SETTLINGLING (uncertain) | 2032-03-28 | 2032-02-28 (uncertain) | NEEDS_REVIEW (EX-01) |

## Labeller notes (kept verbatim; items marked CHECK were uncertain when labelling)

- page_07.jpg: verified: 'two' and 'lakh' run together ('toolakh'); the actual text is two lakh
- page_09.jpg: verified: figures written without commas; additionally the comma overlapping 2 in 4296000 makes it look like a 4
- page_12.jpg: verified: payee spelling; date as written is 31/04 = INVALID calendar date
- page_13.jpg: verified: payee initial (I) and first date digit; the date is (17/08/2028)
- page_14.jpg: struck-out letter before 'Ninety'; ignore it
- page_16.jpg: verified: payee spelling - V. Sumathi
- page_18.jpg: blurry scan
- page_20.jpg: verified: stray mark/overwrite before 'lakh'; th was written and then corrected to l
- page_25.jpg: verified: first date digit (partly covered); it is 0
- page_27.jpg: faint/low-contrast scan
- page_28.jpg: verified: 'Ninety' is misspelt as 'Ninty'

Invalid written dates (kept as text GT, excluded from `date_iso` scoring; oracle treats the date as unreadable): page_12.jpg invalid_calendar_date:31042046
