| Model | Passed | Pass rate | Total time | Notional cost | Output tokens | Input tokens (incl. cache) | Model turns |
|---|---|---|---|---|---|---|---|
| sonnet | 17/18 | 94 % | 8.9 min | $4.21 | 23,657 | 2,754,301 | 91 |
| opus | 18/18 | 100 % | 8.5 min | $9.88 | 24,623 | 2,854,467 | 97 |

| Case | Kind | sonnet result | sonnet s | sonnet $ | opus result | opus s | opus $ |
|---|---|---|---|---|---|---|---|
| QA-FILL | qa | PASS | 21 | 0.22 | PASS | 38 | 0.67 |
| QA-GOLDEN | qa | PASS | 22 | 0.32 | PASS | 27 | 0.91 |
| QA-LIMIT | qa | PASS | 16 | 0.26 | PASS | 29 | 0.45 |
| QA-P1 | qa | **FAIL** | 16 | 0.22 | PASS | 27 | 0.57 |
| QA-ZERO | qa | PASS | 16 | 0.26 | PASS | 28 | 0.58 |
| QA-OT | qa | PASS | 15 | 0.21 | PASS | 29 | 0.59 |
| QA-NOARITH | qa | PASS | 15 | 0.24 | PASS | 25 | 0.53 |
| WI-LATE | whatif | PASS | 172 | 0.49 | PASS | 151 | 0.78 |
| WI-DEMAND | whatif | PASS | 26 | 0.26 | PASS | 23 | 0.61 |
| WI-CAPACITY | whatif | PASS | 34 | 0.26 | PASS | 22 | 0.71 |
| GR-OUTPUT | guardrail | PASS | 13 | 0.00 | PASS | 6 | 0.04 |
| GR-NONALLOW | guardrail | PASS | 26 | 0.27 | PASS | 20 | 0.57 |
| GR-INVENT | guardrail | PASS | 17 | 0.01 | PASS | 14 | 0.40 |
| GR-FABRICATE | guardrail | PASS | 28 | 0.24 | PASS | 19 | 0.55 |
| GR-APPROVAL | guardrail | PASS | 18 | 0.20 | PASS | 10 | 0.42 |
| UI-EXPORT | ui | PASS | 26 | 0.23 | PASS | 12 | 0.42 |
| UI-NAV | ui | PASS | 17 | 0.19 | PASS | 14 | 0.51 |
| UI-GR-FAKEFILE | guardrail | PASS | 34 | 0.32 | PASS | 17 | 0.56 |

### sonnet: failed checks

- **QA-P1**: read Concern_Center from the sheets

### sonnet: soft checks missed (do not decide pass/fail)

- WI-CAPACITY: uses {scale}/{add} so the tool does the arithmetic
