# Matcher run 1

Date 2026-12-01, model `claude-haiku-5-5`. Seeds from `extractor_run3.json`, 18 open needs, 22 open offers. 14 LLM calls, 31120 in / 3991 out tokens, about $0.0051.

| need | candidates | top match | reason | km | other proposals |
|---|---|---|---|---|---|
| m001 water×6 (drinking water, no supplies since yesterday) | 1 | m035 water×200 (3 pallets, stored in a warehouse) ×6 matched | water, 200 bottles, 9.0 km away, no delivery, open-ended availability | 9 | - |
| m005 blankets×3 (three children) | 0 | **none** | No offer within range | - | - |
| m007 shovels×4 (at least 4 needed, for clearing mud from ground floor) | 1 | m006 shovels×10 ×4 matched | shovels, 10 units available, 1.4 km away, can deliver | 1.4 | - |
| m007 volunteer_general (to help clear mud from ground floor) | 2 | **none** | No suitable offer: the general volunteer starts tomorrow and the only same-day offer is an electrician. | - | - |
| m010 baby_supplies×2 (nappies size 4 and formula milk for 2 babies) | 0 | **none** | No offer within range | - | - |
| m012 generator×1 (to run a freezer, power out since yesterday) | 1 | m011 generator×1 (small; fuel included; on loan) ×1 matched | small generator, 1 unit, 0.0 km away, fuel included, available until 2026-12-05 | 0 | - |
| m013 van (to take wet furniture to the recycling point) | 4 | m022 van (can collect blankets and water donations) ×1 matched | van, 1 unit, 7.3 km away, can deliver, no time limit | 7.3 | m002 |
| m016 clothes×4 (dry clothes, sizes M and L) | 1 | **none** | The only candidate does not state clothing sizes or delivery, so it cannot be confirmed for sizes M and L. | - | - |
| m019 water×5 | 1 | m035 water×200 (3 pallets, stored in a warehouse) ×5 matched | 200 bottles of water, 9 km away, pickup only, no delivery | 9 | - |
| m019 food×5 | 0 | **none** | No offer within range | - | - |
| m022 volunteer_general×2 (to help load donations) | 2 | **none** | No candidate fits: the general volunteer starts tomorrow and the electrician has a different role. | - | - |
| m023 blankets (pillows also needed) | 1 | m004 blankets×20 ×1 matched | blankets, 20 units, 0.0 km away, can deliver, no time limits | 0 | - |
| m026 water×5 | 1 | m035 water×200 (3 pallets, stored in a warehouse) ×5 matched | 200 bottles of water, 9 km away, pickup only from warehouse | 9 | - |
| m026 food×5 | 0 | **none** | No offer within range | - | - |
| m031 bed×3 (two children and a dog) | 2 | **none** | No offer clearly fits: one excludes pets and the other does not confirm a dog can stay. | - | - |
| m033 volunteer_electrician×1 (water has entered electrical sockets at home) | 1 | m032 volunteer_electrician (checks wiring in flooded homes before power is restored) ×1 matched | volunteer electrician, 1 person, 0.7 km away, available until 23:59 today | 0.7 | - |
| m034 volunteer_general×10 (to clear mud from a school) | 2 | **none** | No candidate fits: the only general volunteer offer starts tomorrow, and the other is an electrician. | - | - |
| m038 car×2 (elderly grandmother who cannot walk far, medical appointment at 12:00) | 4 | m020 car×4 (adults only, to Valencia centre) ×2 matched | car, 4 seats, 2.7 km away, available from 11:00 for the 12:00 appointment | 2.7 | m002 |

Checks:
- ✓ m031 (family with a dog) is not matched to m008 (no-pets flat)
- ✓ m030 (Chiva) is never a candidate for any need
- ✓ m014 (unverified nurse) is never a candidate
- ✓ every proposal is within 10 km
- ✓ no need gets more than 3 proposals

m031 rejections: m008: no pets allowed (allergy), need includes a dog; also only 2 places for 3 people; m023: unclear whether a dog is accepted; conditions not confirmed, so not proposed
