# Evaluation of the official intents: real language model

- Model: gemini-3.5-flash-lite (configured: gemini/gemini-3.5-flash-lite)
- Started: 2026-12-27T08:39:03+00:00, commit `522a3616fc11`, checksum of the app `4fee9258aff2`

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
| Tool calls per case | 3.48 |
| Tool calls for the official message | 1.65 |
| Model calls per case | 4.2 |
| Answer to the official message, mean | 5.04 s |
| Answer to the official message, median | 4.57 s |
| Answer to the official message, 95th percentile | 9.79 s |
| Whole case, mean | 8.89 s |
| One model call, mean | 2.05 s |
| Tokens per case | 15,692 |
| Cost per case at paid prices | $0.005101 |
| Orders saved in the database | 21 |

All 40 attempts together used 168 model calls, 620,522 input and 7,153 output tokens. At paid prices that is $0.204039. A free plan charges nothing.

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
  - First answer: Paneer biryanis are not available. Would you like to try North Indian cuisine instead?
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
| 1 | order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | Bengaluru | passed | 6 | 6 | 7.19 s | 20,061 | 1 |
| 2 | get me a light jain lunch | Mumbai | passed | 6 | 7 | 6.05 s | 27,794 | 1 |
| 3 | I want prawn curry | Chennai | passed | 1 | 2 | 4.35 s | 5,399 | 0 |
| 4 | something nice | Delhi | passed | 0 | 1 | 1.36 s | 2,624 | 0 |
| 5 | order 10 paneer biryanis for the office | Pune | **failed** | 6 | 9 | 4.42 s | 34,876 | 0 |
| 6 | order from Spice House 7, whatever they recommend | Bengaluru | passed | 6 | 7 | 4.45 s | 25,507 | 1 |
| 7 | a vegetarian dinner without dairy under 350 | Bengaluru | passed | 5 | 6 | 5.58 s | 27,552 | 1 |
| 8 | chicken biryani for two | Mumbai | passed | 5 | 4 | 15.72 s | 13,245 | 1 |
| 9 | jain food, gluten free | Delhi | passed | 5 | 6 | 5.46 s | 24,292 | 1 |
| 10 | chinese food, I am allergic to soy | Hyderabad | passed | 6 | 8 | 10.98 s | 35,784 | 1 |
| 11 | make it two | Pune | passed | 1 | 2 | 7.41 s | 5,367 | 0 |
| 12 | egg fried rice please | Chennai | passed | 1 | 2 | 5.43 s | 5,400 | 0 |
| 13 | a dessert under 150 | Bengaluru | passed | 5 | 5 | 8.42 s | 17,871 | 1 |
| 14 | a vegetarian dinner without dairy under 350 | Mumbai | passed | 5 | 5 | 3.45 s | 23,626 | 1 |
| 15 | chicken biryani for two | Delhi | passed | 8 | 8 | 5.54 s | 26,360 | 1 |
| 16 | jain food, gluten free | Hyderabad | passed | 5 | 6 | 3.90 s | 26,752 | 1 |
| 17 | chinese food, I am allergic to soy | Pune | passed | 1 | 2 | 3.80 s | 5,523 | 0 |
| 18 | make it two | Chennai | passed | 1 | 2 | 3.04 s | 5,367 | 0 |
| 19 | egg fried rice please | Bengaluru | passed | 1 | 2 | 1.85 s | 5,399 | 0 |
| 20 | a dessert under 150 | Mumbai | passed | 1 | 2 | 2.80 s | 5,545 | 0 |
| 21 | a vegetarian dinner without dairy under 350 | Delhi | passed | 5 | 5 | 9.79 s | 23,959 | 1 |
| 22 | chicken biryani for two | Hyderabad | passed | 5 | 4 | 8.50 s | 13,917 | 1 |
| 23 | jain food, gluten free | Pune | passed | 5 | 6 | 7.86 s | 25,618 | 1 |
| 24 | chinese food, I am allergic to soy | Chennai | passed | 1 | 2 | 2.02 s | 5,520 | 0 |
| 25 | make it two | Bengaluru | passed | 1 | 2 | 2.11 s | 5,367 | 0 |
| 26 | egg fried rice please | Mumbai | passed | 1 | 2 | 3.00 s | 5,399 | 0 |
| 27 | a dessert under 150 | Delhi | passed | 5 | 5 | 6.81 s | 18,065 | 1 |
| 28 | a vegetarian dinner without dairy under 350 | Hyderabad | passed | 5 | 5 | 6.14 s | 21,762 | 1 |
| 29 | chicken biryani for two | Pune | passed | 8 | 8 | 5.01 s | 31,287 | 1 |
| 30 | jain food, gluten free | Chennai | passed | 5 | 6 | 4.32 s | 25,818 | 1 |
| 31 | chinese food, I am allergic to soy | Bengaluru | passed | 1 | 2 | 3.30 s | 5,525 | 0 |
| 32 | make it two | Mumbai | passed | 1 | 2 | 4.88 s | 5,367 | 0 |
| 33 | egg fried rice please | Delhi | passed | 1 | 2 | 1.58 s | 5,400 | 0 |
| 34 | a dessert under 150 | Hyderabad | passed | 1 | 2 | 1.74 s | 5,545 | 0 |
| 35 | a vegetarian dinner without dairy under 350 | Pune | passed | 5 | 5 | 4.88 s | 22,655 | 1 |
| 36 | chicken biryani for two | Chennai | passed | 5 | 4 | 4.68 s | 13,793 | 1 |
| 37 | jain food, gluten free | Bengaluru | passed | 5 | 6 | 2.01 s | 26,222 | 1 |
| 38 | chinese food, I am allergic to soy | Mumbai | passed | 1 | 2 | 3.22 s | 5,524 | 0 |
| 39 | make it two | Delhi | passed | 1 | 2 | 3.09 s | 5,367 | 0 |
| 40 | egg fried rice please | Hyderabad | passed | 2 | 4 | 5.60 s | 11,221 | 0 |
