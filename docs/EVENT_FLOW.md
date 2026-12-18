# Event Processing Flow

This document describes how one scrape run turns a venue listing into a stored event. Each numbered section can be made into a flowchart node. Decisions are written as `yes/no` branches.

## 1. Start a scrape run

1. The user runs `main.py` or the scheduled runner calls `run_once()`.
2. The scraper loads the venue catalogue from `venues_event_list.csv`.
3. An optional venue filter, timeout, and concurrency limit are applied.
4. The run attempts asynchronous scraping. If that fails, it retries with synchronous scraping.

**Decision:** did the scrape complete?

- **No:** save a failed scrape run with zero events and return a failed status.
- **Yes:** continue with the venue results.

## 2. Process each venue

1. Read the venue name and event-list URL.
2. Resolve the primary URL and any configured fallback URLs.
3. Select a venue plugin when one is registered; otherwise use the generic scraper.
4. Fetch the selected listing and follow discovered pagination links with a per-venue page limit. Avoid revisiting a URL.
5. Keep candidates from every visited page, then normalize and deduplicate them together.

**Decision:** was the page fetched successfully?

- **No:** record a fetch error for the venue and continue with other venues.
- **Yes:** parse the page content.

## 3. Extract candidate events

1. Look for schema.org or JSON-LD event records.
2. Look for venue-specific HTML selectors.
3. Use generic HTML extraction for remaining candidates.
4. Resolve relative links and image URLs against the source page.
5. If an identified event has a detail link but is missing date or time, fetch that detail page and enrich the event from its structured data or detail markup.

**Decision:** does a candidate have enough event information?

- **No:** if it has an event-specific detail link, enrich it from that page before deciding; otherwise reject it as an invalid or incomplete candidate.
- **Yes:** pass it to normalization.

## 4. Normalize and filter an event

1. Normalize the title, date, time, venue, and URLs.
2. Convert dates to `YYYY-MM-DD` where possible.
3. Remove navigation, ticket, calendar, and other junk phrases.
4. Generate an `event_id` from the normalized title, date, time, and link when the source does not provide one.
5. Deduplicate matching events.
6. Calculate the confidence score.

**Decision:** is the candidate a duplicate or junk item?

- **Yes:** discard it.
- **No:** keep it in the run payload.

## 5. Assign review status

1. Check SQLite for an existing event with the same `event_id`.
2. Preserve existing review status, reviewer details, corrections, and change log when found.
3. For a new event, compare its confidence score with the configured thresholds.

**Decision:** what is the confidence result?

- At or above the auto-approve threshold: set `review_status` to `approved`.
- Below the pending threshold: set `review_status` to `rejected`.
- Otherwise: set `review_status` to `pending`.

## 6. Store the scrape transaction

1. Ensure the output directory exists.
2. Replace the SQLite `events` snapshot with the current payload.
3. Build scrape metadata containing the run ID, counts, status, duration, aggregate errors, and per-venue candidate, pagination, rejection, deduplication, and accepted-event diagnostics.
4. Insert that metadata into the SQLite `scrape_runs` table.
5. Store the event evidence and scrape metadata in SQLite.

The database file is `data/venue_events.db`. SQLite is the authoritative store for events, review state, review history, and scrape runs.

## 7. Serve the review view

1. Serve `data/htmlview/index.html`, `styles.css`, and `app.js` from the API.
2. The browser requests events and health data from the API.
3. The browser displays pending events and offers Confirm or Declare wrong actions.
4. Review actions update the SQLite event row and append review history.

The HTML files contain presentation and behavior only; SQLite remains the sole event store.

## 8. Review an event

1. The API or another caller identifies an event by `event_id`.
2. Validate the action: approve, reject, correct, ignore, defer, or reopen.
3. Update the event status and optional reviewer, notes, and corrected fields.
4. Add field-level changes to `change_log`.
5. Update the event row in SQLite.
6. Insert the action into SQLite `review_history`.

**Decision:** was the event found?

- **No:** return `Review item not found`.
- **Yes:** return the updated event.

## 9. Serve an API request

1. Read events and the latest scrape run from SQLite.
2. Apply venue, date, search, confidence, and review-status filters.
3. Apply offset and limit pagination.
4. Return JSON with count headers.

Calendar endpoints use the same SQLite event snapshot and generate ICS at request time.

## SQLite tables

| Table | Purpose |
| --- | --- |
| `events` | Current normalized event snapshot, including review fields as JSON plus indexed identifiers and status. |
| `scrape_runs` | One metadata record for each completed persistence attempt. |
| `review_history` | Append-only record of review actions and corrections. |

## Suggested flowchart nodes

```mermaid
flowchart TD
    A[Start scrape] --> B[Load venue catalogue]
    B --> C[Scrape each venue]
    C --> D{Fetch succeeded?}
    D -- No --> E[Record venue error]
    D -- Yes --> F[Extract candidates]
    F --> G{Valid and not junk?}
    G -- No --> H[Discard candidate]
    G -- Yes --> I[Normalize and deduplicate]
    I --> J[Assign or preserve review status]
    J --> K[Replace events in SQLite]
    K --> L[Record scrape run]
    L --> M[Cache detail evidence and score reasons]
    M --> N[Build pending review queue]
    N --> O[Serve API or await review]
    O --> P[Update event and review history in SQLite]
```