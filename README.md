# Hotel autopilot

A Python program that runs a small hotel through its REST API: it assigns rooms to arriving guests, schedules cleaners and the repair person, and replies to guest messages.

## Run

    pip install requests
    export HOTEL_KEY=your_key_here        # Windows: set "HOTEL_KEY=your_key_here"
    python hotel_bot.py

Optional flags: `--resume` skips old events, `--block 102,202` blocks rooms for the day.
Optional: set `ANTHROPIC_API_KEY` to let an AI model read comments and messages (keyword rules are used otherwise).

## How it works

- Polls events, rooms and all pages of the booking report.
- Picks a free, clean, big-enough room; step-free guests go on floor 1; comments adjust the choice.
- Cleans dirty rooms (2 cleaners), arriving guests' rooms first.
- Classifies each message into topics, escalates refunds and safety issues, never promises money back, and queues repairs.
- Reads the mid-day notice and blocks and empties the rooms it names.

## Known limits

Comment wording is matched with keyword rules, so phrasings like "top half of the building" can be missed.
