from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scraper.plugins import (
    CoOpLiveScraper,
    EventCardVenueScraper,
    FirstDirectArenaScraper,
    MotorpointArenaScraper,
    StandardEventsWhatsOnScraper,
    TottenhamHotspurScraper,
)
from scraper.registry import get_scraper_for_venue


def test_zero_count_venues_use_rendered_plugins():
    assert isinstance(
        get_scraper_for_venue("Co - op Live, Manchester", "https://www.cooplive.com/events"),
        CoOpLiveScraper,
    )
    assert isinstance(
        get_scraper_for_venue(
            "Tottenham Hotspur Stadium, London",
            "https://www.tottenhamhotspurstadium.com/events",
        ),
        StandardEventsWhatsOnScraper,
    )


def test_motorpoint_schedule_links_are_extracted():
    scraper = MotorpointArenaScraper(
        "Motorpoint Arena Nottingham",
        "https://www.motorpointarenanottingham.com/whats-on/",
    )
    html = """
    <a href="https://tickets.motorpointarenanottingham.com/shows/show.aspx?sh=ANDRERMP26">
      ANDRÉ RIEU Wed 16 September 2026 INFO &amp; TICKETS André Rieu
    </a>
    """
    events = scraper.parse_events(html, scraper.source_url)
    assert [(event["title"], event["date"]) for event in events] == [("ANDRÉ RIEU", "2026-09-16")]
    assert scraper.should_use_js(scraper.source_url)


def test_coop_schedule_links_are_extracted():
    scraper = CoOpLiveScraper("Co - op Live, Manchester", "https://www.cooplive.com/events")
    html = """
    <a href="/events/spiritbox-617b">SPIRITBOX TSUNAMI SEA TOUR Wed 16 Sep 2026 Multiple times</a>
    """
    events = scraper.parse_events(html, scraper.source_url)
    assert [(event["title"], event["date"]) for event in events] == [("SPIRITBOX TSUNAMI SEA TOUR", "2026-09-16")]


def test_event_card_plugin_reads_date_from_surrounding_card():
    scraper = EventCardVenueScraper("The O2 Belfast", "https://theo2belfast.com/events")
    html = """
    <article><a href="/events/duran-duran">Duran Duran</a><p>Sun 18 Oct 2026</p></article>
    """
    events = scraper.parse_events(html, scraper.source_url)
    assert [(event["title"], event["date"]) for event in events] == [("Duran Duran", "2026-10-18")]


def test_low_count_venues_use_specialized_plugins():
    assert isinstance(
        get_scraper_for_venue(
            "First Direct Arena, Leeds",
            "https://www.firstdirectbankarena.com/events/",
        ),
        StandardEventsWhatsOnScraper,
    )
    assert isinstance(
        get_scraper_for_venue(
            "Utilita Arena Sheffield",
            "https://www.utilitaarenasheffield.co.uk/events/",
        ),
        EventCardVenueScraper,
    )


def test_resilient_plugin_extracts_rendered_event_card():
    scraper = StandardEventsWhatsOnScraper(
        "First Direct Arena, Leeds",
        "https://www.firstdirectbankarena.com/events/",
    )
    html = """
    <article class="event-card">
      <a href="/events/detail/example-show"><h3>Example Show</h3></a>
      <p class="event-date">8 Sep, 2026</p>
      <p>Doors 19:30</p>
    </article>
    """

    events = scraper.parse_events(html, scraper.source_url)

    assert [(event["title"], event["date"], event["time"]) for event in events] == [
        ("Example Show", "2026-09-08", "19:30")
    ]


def test_rendered_plugins_build_root_relative_candidates():
    scraper = CoOpLiveScraper("Co - op Live, Manchester", "https://www.cooplive.com/events")

    assert scraper.candidate_urls() == [
        "https://www.cooplive.com/events",
        "https://www.cooplive.com/events?itemsPerPage=27",
        "https://www.cooplive.com/events?page=2",
        "https://www.cooplive.com/events?page=3",
        "https://www.cooplive.com/whats-on",
    ]
    assert scraper.should_use_js(scraper.source_url)


def test_co_op_plugin_extracts_live_agenda_markup():
        scraper = CoOpLiveScraper("Co - op Live, Manchester", "https://www.cooplive.com/events")
        html = """
        <ul>
            <li>
                <a href="/events/the-neighbourhood-4dd3">
                    <h3>The Neighbourhood</h3>
                    <span>THE WOURLD TOUR, plus special guests</span>
                    <span>Tue 1 Sep 2026 Multiple times</span>
                </a>
                <a href="/events/the-neighbourhood-4dd3">Book now</a>
            </li>
        </ul>
        """

        events = scraper.parse_events(html, scraper.source_url)

        assert [(event["title"], event["date"], event["link"]) for event in events] == [
                (
                        "The Neighbourhood",
                        "2026-09-01",
                        "https://www.cooplive.com/events/the-neighbourhood-4dd3",
                )
        ]