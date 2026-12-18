# Database Maintenance

## Database location

The database path is:

```text
OUTPUT_DIR/venue_events.db
```

By default, `OUTPUT_DIR` is `data/`. Docker mounts the same database through the shared `venue_data` volume.

SQLite is created and managed by [scraper/database.py](scraper/database.py). The schema currently contains:

| Table | Contents |
| --- | --- |
| `events` | Current event snapshot and review fields stored as JSON. |
| `scrape_runs` | Metadata for each persisted scrape run. |
| `review_history` | Append-only review actions and corrections. |
| `page_cache` | Versioned detail-page HTML used for enrichment and recovery without repeated fetches. |

## Read-only inspection

If the SQLite command-line tool is installed:

```powershell
sqlite3 data/venue_events.db ".tables"
sqlite3 data/venue_events.db "SELECT count(*) AS events FROM events;"
sqlite3 data/venue_events.db "SELECT review_status, count(*) FROM events GROUP BY review_status;"
sqlite3 data/venue_events.db "SELECT run_id, created_at FROM scrape_runs ORDER BY created_at DESC LIMIT 5;"
sqlite3 data/venue_events.db "PRAGMA integrity_check;"
```

The same checks can be run with Python when `sqlite3.exe` is unavailable:

```powershell
python -c ".connimport sqlite3; c=sqlite3ect('data/venue_events.db'); print(c.execute('PRAGMA integrity_check').fetchone()[0]); print(c.execute('SELECT count(*) FROM events').fetchone()[0])"
```

## Backup

Stop writers before copying the database, especially the Docker scraper loop. A plain file copy is acceptable only when no process can write to it.

```powershell
docker compose stop scraper api
Copy-Item data\venue_events.db data\venue_events.db.bak
docker compose start scraper api
```

For a Docker volume, create a backup from a temporary container:

```powershell
docker run --rm -v venue_data:/data -v ${PWD}:/backup alpine cp /data/venue_events.db /backup/venue_events.db.bak
```

Keep the matching `htmlview/` files with the database backup when investigating a historical issue.

## Recovery

1. Stop the scraper and API.
2. Copy the current database to a separate file for investigation.
3. Run `PRAGMA integrity_check;`.
4. If the database is corrupt, restore the last known-good `.db` backup.
5. Start the services and run one manual scrape.
6. Check `/health` and compare event and review counts.

If no database backup exists, recovery requires a new scrape or a separately retained database backup. The HTML view contains no event data; it reads the database through the API.

## Schema changes

Schema changes belong in `initialize_database()` and must be backward-compatible with existing databases. Use `CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, or an explicit schema-version migration. Never assume a production database is empty.

Every schema change should include:

1. A migration test using a temporary database.
2. A rollback or backup instruction.
3. A check that old JSON exports still bootstrap correctly when applicable.
4. A focused test of reads, writes, and review actions.

## Avoiding write conflicts

Only the scraper should replace the full `events` snapshot. Review actions update individual event rows. Do not run two scraper instances against the same `OUTPUT_DIR`; the later snapshot can legitimately replace the earlier one.
