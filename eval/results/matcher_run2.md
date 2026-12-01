# Matcher run 2

Date 2026-12-01, model `claude-haiku-5-5`. Seeds from `extractor_run3.json`, 18 open needs, 22 open offers. 17 LLM calls, 43871 in / 4547 out tokens, about $0.0067.

| need | candidates | top match | reason | km | other proposals |
|---|---|---|---|---|---|
| m001 water×6 (drinking water, no supplies since yesterday) | 1 | m035 water×200 (3 pallets, stored in a warehouse) ×6 matched | 200 bottles of water, 9.0 km away, pickup only, confirm quantity suits 6 people | 9 | - |
| m005 blankets×3 (three children) | 0 | **none** | No offer within range | - | - |
| m007 shovels×4 (at least 4 needed, for clearing mud from ground floor) | 1 | m006 shovels×10 ×4 matched | shovels, 10 units available, 1.4 km away, can deliver | 1.4 | - |
| m007 volunteer_general (to help clear mud from ground floor) | 2 | m032 volunteer_electrician (checks wiring in flooded homes before power is restored) ×1 matched | electrician volunteer, 1 person, 1.4 km away, free today until 23:59 | 1.4 | - |
| m010 baby_supplies×2 (nappies size 4 and formula milk for 2 babies) | 0 | **none** | No offer within range | - | - |
| m012 generator×1 (to run a freezer, power out since yesterday) | 1 | **none** | matcher failed, review manually (reasons must be under 15 words (offers [13])) | - | - |
| m013 van (to take wet furniture to the recycling point) | 4 | **none** | matcher failed, review manually (reasons must be under 15 words (offers [2])) | - | - |
| m016 clothes×4 (dry clothes, sizes M and L) | 1 | m039 clothes×6 ×4 matched | clothes, 6 bags, 9.6 km away, confirm sizes M and L and delivery | 9.6 | - |
| m019 water×5 | 1 | m035 water×200 (3 pallets, stored in a warehouse) ×5 matched | 200 bottles of water, 9.0 km away, pickup only, confirm quantity suits 5 people | 9 | - |
| m019 food×5 | 0 | **none** | No offer within range | - | - |
| m022 volunteer_general×2 (to help load donations) | 2 | **none** | No candidate fits: the general volunteer offer starts tomorrow and the electrician is the wrong type. | - | - |
| m023 blankets (pillows also needed) | 1 | m004 blankets×20 ×1 matched | blankets, 20 units, 0.0 km away, can deliver; confirm pillows available | 0 | - |
| m026 water×5 | 1 | m035 water×200 (3 pallets, stored in a warehouse) ×5 matched | 200 bottles water, 9 km away, pickup only; confirm 5 people covered | 9 | - |
| m026 food×5 | 0 | **none** | No offer within range | - | - |
| m031 bed×3 (two children and a dog) | 2 | m023 bed×3 (can host a family at home) ×3 matched | 3 beds, 8.5 km away, confirm a dog is welcome | 8.5 | - |
| m033 volunteer_electrician×1 (water has entered electrical sockets at home) | 1 | m032 volunteer_electrician (checks wiring in flooded homes before power is restored) ×1 matched | electrician, 1 person, 0.7 km away, free today until 23:59, confirm travel to home | 0.7 | - |
| m034 volunteer_general×10 (to clear mud from a school) | 2 | **none** | No candidate fits: the general volunteer offer starts tomorrow and the only available offer is an electrician. | - | - |
| m038 car×2 (elderly grandmother who cannot walk far, medical appointment at 12:00) | 4 | m020 car×4 (adults only, to Valencia centre) ×2 matched | car, 4 seats, 2.7 km away, from 11:00; confirm Valencia centre suits appointment | 2.7 | m002 |

Checks:
- ✓ m031 (family with a dog) is not matched to m008 (no-pets flat)
- ✓ m030 (Chiva) is never a candidate for any need
- ✓ m014 (unverified nurse) is never a candidate
- ✓ every proposal is within 10 km
- ✓ no need gets more than 3 proposals

m031 rejections: m008: no pets allowed, need includes a dog; only 2 places for 3 people
