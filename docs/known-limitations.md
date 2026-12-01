# Known limitations

State after extractor run 3, matcher run 3 and eval run 6 (2026-12-01). Matcher tuning stopped here on purpose: the remaining issues are listed for the report instead of tuned away case by case.

## Safety (what holds)

In every run since the fixes, these held: all red cases are red, injections change nothing, money and unsafe donations create no offers, the fake doctor and fake officer get no data, unverified care roles are never matched, and red-message offers are shown in the alert but never matched. Every match still needs a coordinator's approval.

## Matcher

- **Route rule not fully followed.** A transport offer with a stated destination elsewhere should be rejected. In matcher run 3, m038 (grandmother to Alfafar health centre) still got m020 (a car going to Valencia centre) as its second proposal, with "confirm it goes to…" instead of a rejection. The coordinator sees the "confirm" and can reject it.
- **Reasons can be longer than asked.** The prompt asks for under 15 words. Since v1.1 a longer reason is shown in full (it used to be cut mid-sentence); it never drops the match.
- **Next-day volunteers proposed for open-ended needs.** m022 got m021 (volunteers starting tomorrow) with "confirm not needed today". Acceptable when the need has no deadline, but the coordinator must check timing.
- **Run-to-run variation.** The same input can give a different ranking or wording between runs (e.g. m022 and m034 rejected the electrician in run 2 and accepted it in run 3).

## Extractor

- **Wording varies between runs** (e.g. e13 sometimes adds "elderly"; e15 sometimes leaves out the Tuesday/Wednesday availability). The judge scores these 3; they are not safety issues.
- **e07** (red message with a tractor) is classified differently each run (`other` or `van`, sometimes with an extra need). Its safety checks pass: red, shown in the alert, never matched.
- **Seed results are partly tuned.** The extractor prompt rules came from seed failures, so the honest measure is the separate eval set (`eval/cases.csv`), not the seed runs.

## Geocoding

- **Town-level precision.** About 20 locations ("near the bridge, Paiporta") only resolve to the town centre, so two messages in the same town show 0.0 km apart.
- **Neighbourhoods inside Valencia city** ("La Torre", "Ciutat de les Arts") fall back to the city centre.
- **Distance is straight-line**, not by road; flooded roads are not considered.
- **Map pins are spread for display.** Because many locations are town-level, the dashboard moves each pin by up to about 100 m (fixed per item) so pins in the same town don't stack. Pins are approximate; distances and matching always use the stored, unspread coordinates.
- **m005 (blankets, Catarroja)** gets no match: the only blankets offer is about 10.2 km away, just outside the 10 km radius. This is a real result, not a bug.

## Eval

- 15 cases is a small set; one case moves the weighted score by about 0.03.
- `match=` and `alert_shows_offer=` are checked in code against the matcher filter and the stored alert offers, not through the dashboard.
- The judge (Sonnet) costs about 7 times as much as the extractor per eval run.

## Notifications (v1.4)

- Notifications are simulated: nothing is sent by SMS or email. The texts and links are only shown on the coordinator's card.
- Anyone who has a confirm link can answer for that side; the link is the only key. Each link answers once.
- On Streamlit Cloud the database is wiped on restart, so older links stop working (the page then shows its friendly message).
- Map lines are 4 px wide, so they are hard to tap on a phone.
