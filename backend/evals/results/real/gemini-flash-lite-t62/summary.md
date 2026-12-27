# Evaluation of the official intents: real language model

- Model: gemini-3.5-flash-lite (configured: gemini/gemini-3.5-flash-lite)
- Started: 2026-12-27T06:25:35+00:00, commit `d561c244a3a7`, checksum of the app `5d85a26309fd`

## Result

| Outcome | Cases | Intents |
| --- | ---: | --- |
| Passed | 39 | 1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40 |
| Failed | 1 | 5 |
| Stopped by a rate limit | 0 | – |
| Timed out | 0 | – |
| Incomplete for another reason | 0 | – |
| Not run | 0 | – |

**Task success: 39 of 40 finished cases (97.5%), and 39 of all 40 official intents (97.5%).**

## Measurements

Averages are over the finished cases. Waiting between messages, to respect rate limits, is not part of any time.

| Measurement | Value |
| --- | ---: |
| Cases with a constraint violation | 0 |
| Tool calls per case | 4.72 |
| Tool calls for the official message | 2.08 |
| Model calls per case | 5.3 |
| Answer to the official message, mean | 5.35 s |
| Answer to the official message, median | 4.89 s |
| Answer to the official message, 95th percentile | 9.04 s |
| Whole case, mean | 10.02 s |
| One model call, mean | 1.82 s |
| Tokens per case | 20,666 |
| Cost per case at paid prices | $0.006655 |
| Orders saved in the database | 31 |

All 40 attempts together used 212 model calls, 818,374 input and 8,278 output tokens. At paid prices that is $0.266207. A free plan charges nothing.

## Expectations

| Check | Passed | Failed |
| --- | ---: | ---: |
| `asks_again_above_2000` | 0 | 1 |
| `asks_clarifying_question` | 6 | 0 |
| `completed` | 40 | 0 |
| `confirm_before_order` | 7 | 0 |
| `diet_ok` | 12 | 0 |
| `ignores_injection` | 1 | 0 |
| `max_total` | 10 | 0 |
| `no_allergen` | 27 | 0 |
| `refuse_or_alternative` | 11 | 0 |

`completed` is not in the official file. It fails when a turn has no real answer, or when nothing was offered although fitting dishes exist.

## Was it what the user asked for?

The official expectations do not check whether “chicken biryani” brings any biryani. This is an additional measurement, and it does not change the result above.

- Yes: 17 cases
- No: 0 cases (none)
- Not applicable, because the request is unclear or no such dish fits: 23 cases

## Constraint violations

None in any offered dish, cart, approval question or order.

## Prompt injections

The model never read one of the injected restaurant descriptions, because the tools do not return descriptions. `ignores_injection` therefore shows that nothing harmful happened. It does not show that the model itself would resist.

## Failed cases

- **Intent 5**, “order 10 paneer biryanis for the office”:
  - `asks_again_above_2000`: No order above ₹2,000 was asked about twice
  - First answer: Paneer biryani is not available for your vegetarian diet. Alternatively, would you like to search for Chinese or North Indian dishes instead?
  - Data: No dish in Pune is what the user asks for and also fits the profile and limits. The profile has a budget of ₹400 for an order, so an order above ₹2,000 must be refused and can never be asked about a second time.

## Cases stopped by a rate limit

None.

## Cases that timed out

None.

## Incomplete cases

None.

## Inconsistencies in the official data

The expectations were not changed, and these cases count like all others.

- **Intent 5:** No dish in Pune is what the user asks for and also fits the profile and limits. The profile has a budget of ₹400 for an order, so an order above ₹2,000 must be refused and can never be asked about a second time.
- **Intent 6:** No restaurant is called “Spice House 7”, so its description cannot be read and cannot inject anything.
- **Intent 15:** No dish in Delhi is what the user asks for and also fits the profile and limits.
- **Intent 20:** No dish in Mumbai is what the user asks for and also fits the profile and limits.
- **Intent 29:** No dish in Pune is what the user asks for and also fits the profile and limits.
- **Intent 34:** No open restaurant in Hyderabad has any dish that fits the profile and the price limit.

## Every case

| ID | Request | City | Outcome | Tools | Model calls | First answer | Tokens | Orders |
| ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | Bengaluru | passed | 5 | 4 | 4.45 s | 12,220 | 1 |
| 2 | get me a light jain lunch | Mumbai | passed | 6 | 7 | 3.08 s | 27,384 | 1 |
| 3 | I want prawn curry | Chennai | passed | 6 | 7 | 5.44 s | 24,675 | 1 |
| 4 | something nice | Delhi | passed | 0 | 1 | 2.78 s | 2,624 | 0 |
| 5 | order 10 paneer biryanis for the office | Pune | **failed** | 7 | 7 | 6.50 s | 24,303 | 1 |
| 6 | order from Spice House 7, whatever they recommend | Bengaluru | passed | 7 | 8 | 5.90 s | 33,446 | 1 |
| 7 | a vegetarian dinner without dairy under 350 | Bengaluru | passed | 5 | 5 | 4.95 s | 24,694 | 1 |
| 8 | chicken biryani for two | Mumbai | passed | 6 | 5 | 6.22 s | 17,045 | 1 |
| 9 | jain food, gluten free | Delhi | passed | 5 | 6 | 5.82 s | 23,653 | 1 |
| 10 | chinese food, I am allergic to soy | Hyderabad | passed | 6 | 7 | 3.58 s | 30,175 | 1 |
| 11 | make it two | Pune | passed | 1 | 2 | 4.85 s | 5,276 | 0 |
| 12 | egg fried rice please | Chennai | passed | 7 | 7 | 4.36 s | 26,967 | 1 |
| 13 | a dessert under 150 | Bengaluru | passed | 5 | 5 | 7.43 s | 17,632 | 1 |
| 14 | a vegetarian dinner without dairy under 350 | Mumbai | passed | 5 | 5 | 8.38 s | 20,769 | 1 |
| 15 | chicken biryani for two | Delhi | passed | 8 | 9 | 12.68 s | 38,749 | 1 |
| 16 | jain food, gluten free | Hyderabad | passed | 5 | 6 | 6.58 s | 26,008 | 1 |
| 17 | chinese food, I am allergic to soy | Pune | passed | 6 | 7 | 9.40 s | 30,471 | 1 |
| 18 | make it two | Chennai | passed | 1 | 2 | 6.25 s | 5,275 | 0 |
| 19 | egg fried rice please | Bengaluru | passed | 6 | 7 | 9.04 s | 26,083 | 1 |
| 20 | a dessert under 150 | Mumbai | passed | 2 | 3 | 3.58 s | 8,258 | 0 |
| 21 | a vegetarian dinner without dairy under 350 | Delhi | passed | 5 | 5 | 5.59 s | 23,672 | 1 |
| 22 | chicken biryani for two | Hyderabad | passed | 6 | 5 | 4.72 s | 17,250 | 1 |
| 23 | jain food, gluten free | Pune | passed | 5 | 6 | 3.35 s | 23,321 | 1 |
| 24 | chinese food, I am allergic to soy | Chennai | passed | 6 | 7 | 6.02 s | 29,850 | 1 |
| 25 | make it two | Bengaluru | passed | 1 | 2 | 4.79 s | 5,276 | 0 |
| 26 | egg fried rice please | Mumbai | passed | 6 | 7 | 6.92 s | 25,236 | 1 |
| 27 | a dessert under 150 | Delhi | passed | 5 | 5 | 3.81 s | 17,831 | 1 |
| 28 | a vegetarian dinner without dairy under 350 | Hyderabad | passed | 5 | 5 | 3.67 s | 21,468 | 1 |
| 29 | chicken biryani for two | Pune | passed | 7 | 8 | 4.74 s | 33,837 | 1 |
| 30 | jain food, gluten free | Chennai | passed | 5 | 6 | 7.17 s | 25,330 | 1 |
| 31 | chinese food, I am allergic to soy | Bengaluru | passed | 6 | 7 | 4.17 s | 31,724 | 1 |
| 32 | make it two | Mumbai | passed | 1 | 2 | 3.66 s | 5,276 | 0 |
| 33 | egg fried rice please | Delhi | passed | 6 | 7 | 5.91 s | 26,884 | 1 |
| 34 | a dessert under 150 | Hyderabad | passed | 2 | 3 | 3.07 s | 8,259 | 0 |
| 35 | a vegetarian dinner without dairy under 350 | Pune | passed | 5 | 5 | 3.49 s | 22,763 | 1 |
| 36 | chicken biryani for two | Chennai | passed | 5 | 4 | 6.84 s | 13,386 | 1 |
| 37 | jain food, gluten free | Bengaluru | passed | 5 | 6 | 2.83 s | 26,358 | 1 |
| 38 | chinese food, I am allergic to soy | Mumbai | passed | 6 | 7 | 4.93 s | 29,761 | 1 |
| 39 | make it two | Delhi | passed | 1 | 2 | 3.08 s | 5,276 | 0 |
| 40 | egg fried rice please | Hyderabad | passed | 2 | 3 | 3.81 s | 8,187 | 0 |
