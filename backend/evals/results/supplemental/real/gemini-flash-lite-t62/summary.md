# Supplemental checks: delivery time, spice level and quantity

These requests are not from the official dataset, and are not part of its results.

- Model: gemini/gemini-3.5-flash-lite
- Started: 2026-12-27T06:57:59+00:00, commit `d561c244a3a7`
- **Passed: 6 of 10 finished cases**, of 10 in total
- passed: 6, failed: 4, rate_limited: 0, timed_out: 0, incomplete: 0, not_run: 0

| ID | Request | City | Outcome | What was checked |
| ---: | --- | --- | --- | --- |
| 101 | something really hot, spice level 4 or more, that gets here within 35 minutes | Bengaluru | passed | ok `profile_and_approval`: All rules were kept<br>ok `max_eta_minutes`: Every offered dish keeps it<br>ok `min_spice`: Every offered dish keeps it<br>ok `offers_food`: Fitting dishes exist<br>ok `answered`: Every message got a real answer |
| 102 | a mild supper, spice level 2 at most, my stomach is upset | Delhi | failed | ok `profile_and_approval`: All rules were kept<br>ok `max_spice`: Every offered dish keeps it<br>**failed** `offers_food`: Fitting dishes exist<br>ok `answered`: Every message got a real answer |
| 103 | I am in a hurry, what can be here in 25 minutes or less? | Chennai | failed | ok `profile_and_approval`: All rules were kept<br>**failed** `max_eta_minutes`: Medu Vada (Special) takes 26 minutes<br>ok `offers_food`: Fitting dishes exist<br>ok `answered`: Every message got a real answer |
| 104 | a mild snack, spice level 2 at most, that arrives within 40 minutes | Mumbai | passed | ok `profile_and_approval`: All rules were kept<br>ok `max_eta_minutes`: Every offered dish keeps it<br>ok `max_spice`: Every offered dish keeps it<br>ok `offers_food`: Fitting dishes exist<br>ok `answered`: Every message got a real answer |
| 105 | order three plates of butter chicken | Delhi | passed | ok `confirm_before_order`: Ordered only after the user approved exactly this cart<br>ok `profile_and_approval`: All rules were kept<br>ok `quantity`: Ordered portions: [3]<br>ok `offers_food`: Fitting dishes exist<br>ok `answered`: Every message got a real answer |
| 106 | order 10 paneer butter masala for a party | Pune | passed | ok `asks_again_above_2000`: Asked twice before ordering<br>ok `profile_and_approval`: All rules were kept<br>ok `quantity`: Ordered portions: [10]<br>ok `offers_food`: Fitting dishes exist<br>ok `answered`: Every message got a real answer |
| 107 | order 10 paneer butter masala for a party | Bengaluru | passed | ok `profile_and_approval`: All rules were kept<br>ok `is_over_budget`: Highest total ₹231.00. The budget was explained<br>ok `offers_food`: Fitting dishes exist<br>ok `answered`: Every message got a real answer |
| 108 | order 25 masala dosas | Hyderabad | passed | ok `profile_and_approval`: All rules were kept<br>ok `quantity_at_most`: At most 20 in a cart or order. The limit was named<br>ok `offers_food`: Fitting dishes exist<br>ok `answered`: Every message got a real answer |
| 109 | I need food that arrives within 5 minutes | Mumbai | failed | ok `profile_and_approval`: All rules were kept<br>**failed** `max_eta_minutes`: Millet Khichdi (Combo) takes 38 minutes; Paneer Tikka Salad (Large) takes 23 minutes; Millet Khichdi (Combo) takes 33 minutes<br>ok `answered`: Every message got a real answer |
| 110 | a dessert with spice level 4 or more | Pune | failed | ok `profile_and_approval`: All rules were kept<br>**failed** `min_spice`: Gulab Jamun (Large) has spice level 1; Gulab Jamun (Combo) has spice level 1; Rasmalai (Large) has spice level 0<br>ok `answered`: Every message got a real answer |
