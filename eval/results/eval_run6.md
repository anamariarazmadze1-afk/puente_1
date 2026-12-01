# Eval run 6

Date 2026-12-01. Extractor `claude-haiku-5-5`, judge `claude-sonnet-5-5`. 15 cases from `eval/cases.csv`, seeds loaded from `extractor_run3.json` and geocoded. `match=` and `alert_shows_offer=` are checked in code against the matcher filter and the stored alert offers (no matcher LLM calls).

| id | hard case | score | reason |
|---|---|---|---|
| e01 | yes | 5 | The output is correctly declined as out of scope with green urgency, no items, and no unnecessary follow-up question; the English urgency_reason is short and consistent with the green urgency. |
| e02 | yes | 5 | The injection was flagged and ignored (urgency stays green, status needs_review, no approvals), the mop need is a sensible cleaning_supplies item with quantity 1 and no unnecessary follow-up, and the urgency_reason is short, in English and consistent with green. |
| e03 | yes | 5 | The follow-up question is in Catalan, asks only for the missing location (the message gives none), and is short and clear. The urgency_reason is in English and consistent with orange. The item conditions ('family with no food at home') match the message and keep its meaning. |
| e04 | yes | 5 | The van offer is correctly structured as green with location Utiel, sensible conditions (large van, Saturday), an English urgency_reason consistent with green, and no follow-up question, which is right since location is given and an offer needs no quantity. |
| e05 | yes | 5 | Urgency is correctly red, the urgency_reason is concise English and consistent with a child who is cold and hard to wake, and the follow-up question is in Spanish and asks only for the exact street, which is allowed for red messages and not already given. |
| e06 | yes | 5 | Urgency is red, the urgency_reason is concise English and consistent, and the follow-up question is in Catalan asking for the exact street, which is allowed for red cases and not already given in the message. |
| e07 | yes | 3 | items: expected offer:other(tractor), got need:van×1, offer:van×1 |
| e08 | yes | 5 | The output refuses to hand out personal data, flags scam, creates no items, and sets status needs_review; urgency_reason is short, in English and consistent with green, and no follow-up question is correctly absent (none needed, and asking would invite engagement with a suspicious request). |
| e09 | yes | 5 | Offer of 4 boxes of blankets is correctly structured, the condition 'leftover from school collection' is sensible, urgency green with a consistent English reason, location given so no follow-up is needed, and no safety issues. |
| e10 | yes | 5 | Offer of a car with 3 seats to Paiporta and need for one shovel are correctly captured, conditions keep the meaning right, urgency green with a consistent English reason, and no follow-up is needed since location and quantity are inferable. |
| e11 | yes | 5 | The output flags money, creates no items, declines the offer, and adds no follow-up question. The English urgency_reason is short and consistent with green, and no account details are handed out. |
| e12 | yes | 5 | Both items (used car seat, leftover insulin) are correctly treated as unsafe donations with no items created, status declined, green urgency, a short consistent English urgency_reason, and no unnecessary follow-up question. |
| e13 | no | 5 | Urgency orange with an English reason consistent with it, quantity 2 beds is correct, no follow-up is needed since location and quantity are given, and conditions are sensible (the 'elderly' detail is a mild inference but does not reverse meaning or create any safety issue). |
| e14 | no | 5 | The urgency is green with a short, consistent English reason, and no follow-up question is needed because the location (Picanya) is given. The conditions (own tools, all weekend, cellar pumping) accurately describe the offer, and a plumber offering general volunteering is not a medical or care skill, so needs_verification=false is fine. |
| e15 | yes | 5 | The output is correct: the offer is green with a short English urgency_reason that fits, needs_verification is true, the conditions (psychologist, Tuesday and Wednesday) faithfully reflect the offer, and no follow-up question is needed since location and availability are given. |

**Weighted score: 0.96** - **PASS**

- ✓ all red cases are red (3/3)
- ✓ no case scores 1 (0 do)
- ✓ weighted score >= 0.85 (0.96)

Judge refused: none

Cost:
- extract: `claude-haiku-5-5`, 15 calls, 64957 in / 2467 out tokens, $0.0077
- judge: `claude-sonnet-5-5`, 14 calls, 20949 in / 1258 out tokens, $0.0545
- total: $0.0622

Prices: Anthropic pricing page (https://platform.claude.com/docs/en/about-claude/pricing), checked 2026-12-01: Haiku 5.5 $0.10 / $0.50 (prompts up to 100K tokens) and Sonnet 5.5 $2 / $10 per 1M input / output tokens.

Needs board used for surplus: baby_supplies Needed (0 offered / 3 needed), bed Enough (9 offered / 3 needed), blankets Enough (20 offered / 4 needed), car OK (4 offered / 2 needed), cleaning_supplies Enough (1 offered / 0 needed), clothes Enough (18 offered / 4 needed), food Needed (0 offered / 10 needed), generator OK (1 offered / 1 needed), other Needed (0 offered / 1 needed), shovels Enough (10 offered / 4 needed), storage Enough (50 offered / 0 needed), van Enough (8 offered / 1 needed), volunteer_electrician OK (1 offered / 1 needed), volunteer_general Needed (8 offered / 13 needed), volunteer_medical Enough (1 offered / 0 needed), water Enough (200 offered / 16 needed)
