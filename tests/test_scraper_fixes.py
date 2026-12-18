from pathlib import Path
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import venue_list
from scraper.venue_list import _enrich_events_from_detail_pages
from venue_list import _is_junk_event, _format_date, _parse_structured_date, extract_event_details_from_html


def test_structured_event_graph_and_fallback_date():
    html = """
    <html><body>
      <script type="application/ld+json">
      {
        "@context": "https://schema.org",
        "@graph": [
          {
            "@type": "Event",
            "name": "Demo Show",
            "url": "https://example.com/show",
            "image": "https://example.com/image.jpg"
          }
        ]
      }
      </script>
      <div><a href="https://example.com/other">Another show</a><p>12 June 2026 7:30pm</p></div>
    </body></html>
    """

    events = extract_event_details_from_html(html, "Example Venue", "https://example.com")
    assert any(event["title"] == "Demo Show" for event in events)
    assert any(event["title"] == "Another show" and event["date"] == "2026-06-12" for event in events)


def test_known_navigation_and_app_store_candidates_are_junk():
    junk_titles = [
        "Events & Tickets",
        "Get Directions (Opens in new tab)",
        "Google Play",
        "Music/show",
        "The Stockholm Live app",
        "Venue Virtual Tours",
    ]

    for title in junk_titles:
        assert _is_junk_event(
            {
                "title": title,
                "date": "",
                "link": "https://example.com/events",
                "source_url": "https://example.com/events",
            }
        )


def test_undated_artist_candidate_is_not_rejected_as_junk():
    assert not _is_junk_event(
        {
            "title": "Kevin Bridges",
            "date": "",
            "link": "https://example.com/events/kevin-bridges",
            "source_url": "https://example.com/events",
        }
    )


def test_buy_tickets_anchor_title_is_normalized_to_event_name():
    html = """
    <div class="eventItem entry">
      <div class="info">
        <a href="/events/detail/beyond-van-gogh" title="More Info for Beyond Van Gogh">Buy Tickets for Beyond Van Gogh</a>
      </div>
    </div>
    """
    events = extract_event_details_from_html(html, "Utilita Arena Newcastle", "https://www.utilitaarena.co.uk/events")
    assert len(events) == 1
    assert events[0]["title"] == "Beyond Van Gogh"
    assert events[0]["link"] == "https://www.utilitaarena.co.uk/events/detail/beyond-van-gogh"


def test_format_date_infers_year_for_yearless_dates():
    assert not _format_date("11 July").startswith("1900")


def test_generic_cta_titles_are_not_extracted_as_events():
    html = """
    <div class="event-card">
      <a href="/events/demo-event">More info</a>
      <span>Friday 20 August 2026</span>
    </div>
    """
    events = extract_event_details_from_html(html, "Example Venue", "https://example.com")
    assert events == []


def test_generic_fallback_rejects_navigation_links_without_event_evidence():
        html = """
        <nav>
            <a href="/venue-info/accessibility">Accessibility</a>
            <a href="/contact">Contact Us</a>
            <a href="/privacy">Privacy Notice</a>
        </nav>
        """
        events = extract_event_details_from_html(html, "Example Venue", "https://example.com")
        assert events == []


def test_generic_fallback_keeps_undated_event_specific_links():
    html = """
    <main>
      <a href="/events/example-show">Example Show</a>
    </main>
    """
    events = extract_event_details_from_html(html, "Example Venue", "https://example.com")
    assert [(event["title"], event["link"]) for event in events] == [
        ("Example Show", "https://example.com/events/example-show")
    ]


def test_identified_event_is_enriched_from_detail_page_before_rejection():
    detail_html = """
    <script type="application/ld+json">
    {"@type":"Event","name":"Example Show","url":"https://example.com/events/example-show","startDate":"2026-09-20T19:30:00"}
    </script>
    """
    diagnostics = {"html_candidates": 0, "structured_candidates": 0, "rejected": 0, "deduped": 0, "fetch_errors": 0}
    with patch("scraper.venue_list.fetch_page", return_value=detail_html):
        enriched = _enrich_events_from_detail_pages(
            [{"title": "Example Show", "date": "", "time": "", "link": "https://example.com/events/example-show"}],
            "Example Venue",
            "https://example.com/events",
            5,
            None,
            diagnostics,
        )

    processed = venue_list._postprocess_events(enriched, "Example Venue", "https://example.com/events", diagnostics)
    assert [(event["title"], event["date"], event["time"]) for event in processed] == [
        ("Example Show", "2026-09-20", "19:30:00")
    ]
    assert diagnostics["detail_pages_enriched"] == 1


def test_detail_page_hero_header_provides_date_and_time():
    html = """
    <html><head><title>Paul Smith | Example Venue</title></head><body>
      <h1>Paul Smith</h1>
      <span class="hero-strip__sub-title">Thu 8 Oct 2026 - 6:30 pm</span>
    </body></html>
    """
    events = extract_event_details_from_html(
        html,
        "Example Venue",
        "https://example.com/events/paul-smith",
    )
    assert [(event["date"], event["time"]) for event in events] == [("2026-10-08", "18:30")]


def test_date_range_text_is_normalized_to_the_start_date():
    date_text, _ = _parse_structured_date("2026-08-01 to 2026-08-03")
    assert date_text == "2026-08-01"


def test_duplicate_events_with_normalized_titles_are_deduped():
    from venue_list import _postprocess_events

    events = [
        {"venue": "Example Venue", "title": "Summer Show!", "date": "2026-08-01", "time": "19:00", "link": "https://example.com/a", "image_url": "", "source_url": "https://example.com"},
        {"venue": "Example Venue", "title": "Summer Show", "date": "2026-08-01", "time": "19:00", "link": "https://example.com/b", "image_url": "", "source_url": "https://example.com"},
    ]
    deduped = _postprocess_events(events, "Example Venue", "https://example.com", {"rejected": 0, "deduped": 0, "html_candidates": 0, "structured_candidates": 0, "fetch_errors": 0})
    assert len(deduped) == 1


def test_extract_event_details_prefers_specific_selectors_over_generic_containers():
    from venue_list import extract_event_details_from_html

    html = """
    <html><body>
        <article>
            <a href="/events/other-show">Other Show</a>
        </article>
        <div class="event-card">
            <a href="/events/demo-show">Demo Show</a>
        </div>
    </body></html>
    """
    events = extract_event_details_from_html(html, "Example Venue", "https://example.com", diagnostics={"html_candidates": 0, "structured_candidates": 0, "rejected": 0, "deduped": 0, "fetch_errors": 0})
    titles = [event["title"] for event in events]
    assert "Demo Show" in titles
    assert "Other Show" not in titles


def test_parse_structured_date_handles_space_separated_datetime():
    date_text, time_text = _parse_structured_date("2026-08-01 19:00")
    assert date_text == "2026-08-01"
    assert time_text == "19:00"


def test_absolute_url_normalizes_protocol_relative_links():
    from venue_list import _absolute_url

    assert _absolute_url("//cdn.example.com/image.jpg", "https://example.com/events") == "https://cdn.example.com/image.jpg"
    assert _absolute_url("/events/detail/demo", "https://example.com/events") == "https://example.com/events/detail/demo"


def test_extract_pagination_links_finds_button_like_page_links():
    from venue_list import _extract_pagination_links

    html = """
    <div>
      <button data-page="2" data-url="/events?page=2">Next</button>
    </div>
    """
    links = _extract_pagination_links(html, "https://example.com/events")
    assert links == ["https://example.com/events?page=2"]


def test_o2_and_york_barbican_event_markup_is_extracted():
    o2_html = """
    <div class="eventItem entry">
      <div class="date divider-date"><span class="m-date__singleDate">
        <span class="m-date__day">23 </span><span class="m-date__month">July </span>
        <span class="m-date__year"> 2026</span>
      </span></div>
      <h3 class="title title-withTagline"><a href="/events/detail/james-taylor">James Taylor</a></h3>
      <div class="time"><span class="start">6:00 PM</span></div>
      <a href="https://www.axs.com/uk/events/1210854/james-taylor-tickets">Buy tickets</a>
    </div>
    """
    york_html = """
    <div class="event-list"><div class="section group">
      <div><h4>Wed 22 Jul 2026</h4></div>
      <h3><a href="/whats-on/lenny-pearce/">LENNY PEARCE - TODDLER RAVE WORLD TOUR PART 2</a></h3>
      <a href="https://www.axs.com/tickets">Buy Tickets</a>
    </div></div>
    """

    o2_events = extract_event_details_from_html(
        o2_html, "The O2, London", "https://www.theo2.co.uk/events"
    )
    york_events = extract_event_details_from_html(
        york_html, "York Barbican", "https://www.yorkbarbican.co.uk/whats-on/"
    )

    assert [(event["title"], event["date"]) for event in o2_events] == [
        ("James Taylor", "2026-07-23")
    ]
    assert [(event["title"], event["date"]) for event in york_events] == [
        ("LENNY PEARCE - TODDLER RAVE WORLD TOUR PART 2", "2026-07-22")
    ]


def test_3arena_ao_arena_and_connexin_markup_is_extracted():
    three_arena_html = """
    <article class="card-link card-link--reveal">
      <h3 class="card-link__heading"><a class="card-link__heading-link" href="/events/wolfe-tones">The Wolfe Tones</a></h3>
      <p class="card-link__sub-heading"><time datetime="2026-07-24T18:30">Fri 24 Jul 2026</time> &amp; <time datetime="2026-07-25T18:30">Sat 25 Jul 2026</time></p>
    </article>
    """
    ao_html = """
    <div class="eventItem entry"><div class="date"><span class="m-date__singleDate">
      <span class="m-date__day"> 1 </span><span class="m-date__month">Aug</span><span class="m-date__year">, 2026</span>
    </span></div><h3 class="title"><a href="/events/detail/arena-games">Arena Games</a></h3><a href="https://www.thearenagames.co.uk/">Buy Tickets</a></div>
    """
    connexin_html = """
    <a href="/whats-on/blippi-2026/" class="event">
      <img src="/images/event.jpg" alt="Be Like Blippi">
      <div class="event-name"><p>BLIPPI: BE LIKE BLIPPI TOUR</p><span class="date">SATURDAY, 25 JULY 2026</span></div>
    </a>
    """

    three_arena_events = extract_event_details_from_html(
        three_arena_html, "3Arena, Dublin", "https://3arena.ie/events"
    )
    ao_events = extract_event_details_from_html(
        ao_html, "AO Arena, Manchester", "https://www.ao-arena.com/events"
    )
    connexin_events = extract_event_details_from_html(
        connexin_html, "Connexin Live, Hull", "https://connexinlivehull.com/whats-on/"
    )

    assert (three_arena_events[0]["title"], three_arena_events[0]["date"]) == (
        "The Wolfe Tones",
        "2026-07-24",
    )
    assert (ao_events[0]["title"], ao_events[0]["date"]) == (
        "Arena Games",
        "2026-08-01",
    )
    assert (connexin_events[0]["title"], connexin_events[0]["date"]) == (
        "BLIPPI: BE LIKE BLIPPI TOUR",
        "2026-07-25",
    )


def test_additional_supplied_venue_markup_is_extracted():
    samples = [
        (
            "M&S Bank Arena Liverpool",
            "https://www.mandsbankarena.com/whats-on/",
            """<div itemscope itemtype="http://schema.org/Event"><meta itemprop="startDate" content="2026-07-24"><div class="name"><a href="/whats-on/liverpools-pride-opening-party/"><h3 itemprop="name">Liverpool's Pride Opening Party</h3></a></div><span class="date">24 July 2026</span></div>""",
            "Liverpool's Pride Opening Party",
            "2026-07-24",
        ),
        (
            "Royal Dublin Showground",
            "https://www.rds.ie/whats-on",
            """<a href="/whats-on/view/39155" class="events__item"><div class="events__title">Gallagher Dublin Horse Show <div class="events__extra-info"><span class="events__date">Wednesday August 5 - Sunday August 9 2026</span></div></div></a>""",
            "Gallagher Dublin Horse Show",
            "2026-08-05",
        ),
        (
            "OVO Arena Wembley",
            "https://www.ovoarena.co.uk/events",
            """<div class="eventItem"><div class="date"><span class="m-date__singleDate"><span class="m-date__day">15</span><span class="m-date__month"> Aug </span><span class="m-date__year">/ 2026</span></span></div><h3 class="title"><a href="/events/detail/stonebwoy">Stonebwoy</a></h3></div>""",
            "Stonebwoy",
            "2026-08-15",
        ),
        (
            "The O2 Belfast",
            "https://theo2belfast.com/events",
            """<li class="events__item"><p class="event-date">Fri 28 Aug 2026</p><h2><a href="/events/giants">Belfast Giants vs Herlev Eagles</a></h2></li>""",
            "Belfast Giants vs Herlev Eagles",
            "2026-08-28",
        ),
        (
            "Alexandra Palace, London",
            "https://www.alexandrapalace.com/whats-on/",
            """<div class="event_card_wrapper"><p class="dates"><strong>1 - 9 Aug 2026</strong></p><a href="/whats-on/upside-down-london/"><h3>Upside Down London</h3></a></div>""",
            "Upside Down London",
            "2026-08-01",
        ),
    ]

    for venue, source_url, html, title, date in samples:
        events = extract_event_details_from_html(html, venue, source_url)
        assert [(event["title"], event["date"]) for event in events] == [(title, date)]
