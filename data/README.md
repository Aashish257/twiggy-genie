# Dataset

The raw dataset is kept out of Git. Only this README is tracked.

## Setup

1. Put the supplied archive in `data/raw/`.
2. Extract it inside `data/raw/`. Do not rename files or edit their contents.

## Expected contents

| Entity      | Records |
| ----------- | ------: |
| Restaurants |     120 |
| Dishes      |   3,000 |
| Intents     |      40 |

## Rules

- Treat raw files as read-only.
- Preserve the original IDs. Do not renumber or regenerate them.
- Write any cleaned or derived data to a separate directory, not over the raw files.
