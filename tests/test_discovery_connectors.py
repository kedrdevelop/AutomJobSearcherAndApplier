"""Unit tests for JobSpy mapping, Bundesagentur API parsing, and Personio XML feeds."""

from __future__ import annotations

from app.services.discovery.connectors import (
    map_jobspy_records,
    parse_arbeitsagentur_payload,
    parse_personio_xml,
)


def test_map_jobspy_records_handles_nan_and_prefers_direct_url() -> None:
    records = [
        {
            "title": "Social\u00a0Media Creator (m/w/d)",
            "company": "Studio One",
            "location": "München",
            "job_url": "https://www.linkedin.com/jobs/view/111",
            "job_url_direct": "https://studio-one.jobs.personio.de/job/111",
            "date_posted": "2026-12-10",
            "site": "linkedin",
            "description": "Create Reels",
        },
        {
            "title": "Video Producer",
            "company": float("nan"),
            "location": "Remote",
            "job_url": "https://de.indeed.com/viewjob?jk=222",
            "job_url_direct": float("nan"),
            "date_posted": "2026-12-11",
            "site": "indeed",
            "description": float("nan"),
        },
    ]
    cands = map_jobspy_records(records)
    assert len(cands) == 2

    assert cands[0].title == "Social Media Creator (m/w/d)"
    assert cands[0].is_direct_link is True
    assert cands[0].apply_url == "https://studio-one.jobs.personio.de/job/111"
    assert cands[0].source_url == "https://www.linkedin.com/jobs/view/111"

    assert cands[1].company == ""
    assert cands[1].is_direct_link is False
    assert cands[1].apply_url == "https://de.indeed.com/viewjob?jk=222"


def test_parse_arbeitsagentur_payload_extracts_externe_url() -> None:
    payload = {
        "stellenangebote": [
            {
                "titel": "Content Creator (m/w/d)",
                "arbeitgeber": "Bedrop GmbH",
                "refnr": "10001-123",
                "aktuelleVeroeffentlichungsdatum": "2026-12-10",
                "externeUrl": "https://bedrop.jobs.personio.de/job/2757431?language=de",
                "arbeitsort": {"ort": "München", "region": "Bayern"},
            },
            {
                "titel": "Online Redakteur (m/w/d)",
                "arbeitgeber": "Media Haus",
                "refnr": "10001-999",
                "aktuelleVeroeffentlichungsdatum": "2026-12-10",
                "externeUrl": None,
                "arbeitsort": {"ort": "Augsburg", "region": "Bayern"},
            },
        ]
    }
    cands = parse_arbeitsagentur_payload(payload)
    assert len(cands) == 2

    assert cands[0].is_direct_link is True
    assert cands[0].apply_url == "https://bedrop.jobs.personio.de/job/2757431?language=de"
    assert cands[0].source_board == "arbeitsagentur"

    assert cands[1].is_direct_link is False
    assert cands[1].apply_url == "https://www.arbeitsagentur.de/jobsuche/jobdetail/10001-999"


def test_parse_arbeitsagentur_v6_ergebnisliste_schema() -> None:
    payload = {
        "ergebnisliste": [
            {
                "stellenangebotsTitel": "Social Media & Community Manager (M/W/D)",
                "firma": "Lifestyle Clubs Concepts GmbH",
                "referenznummer": "13635-24c7fa2f-S",
                "datumErsteVeroeffentlichung": "2026-12-09",
                "externeURL": "https://lifestyle.jobs.personio.de/job/5319220",
                "istGeringfuegigeBeschaeftigung": False,
                "stellenlokationen": [{"adresse": {"ort": "München", "region": "BAYERN"}}],
            },
            {
                "stellenangebotsTitel": "Minijob Social Media",
                "firma": "Ignored",
                "referenznummer": "111",
                "istGeringfuegigeBeschaeftigung": True,
            },
        ]
    }
    cands = parse_arbeitsagentur_payload(payload)
    assert len(cands) == 1
    assert cands[0].title == "Social Media & Community Manager (M/W/D)"
    assert cands[0].company == "Lifestyle Clubs Concepts GmbH"
    assert cands[0].location == "München, BAYERN"
    assert cands[0].is_direct_link is True
    assert cands[0].apply_url == "https://lifestyle.jobs.personio.de/job/5319220"


def test_parse_personio_xml_extracts_dates_and_job_urls() -> None:
    xml_text = """<?xml version="1.0" encoding="UTF-8"?>
    <workzag-jobs>
      <position>
        <id>2757431</id>
        <name>TikTok Content Creator (m/w/d)</name>
        <office>München</office>
        <createdAt>2026-12-10T11:30:00+01:00</createdAt>
        <jobDescriptions>
          <jobDescription><name>Tasks</name><value>&lt;p&gt;Shoot Reels&lt;/p&gt;</value></jobDescription>
        </jobDescriptions>
      </position>
    </workzag-jobs>
    """
    cands = parse_personio_xml(xml_text, "https://bedrop.jobs.personio.de/xml", source_name="Bedrop")
    assert len(cands) == 1
    assert cands[0].apply_url == "https://bedrop.jobs.personio.de/job/2757431"
    assert cands[0].is_direct_link is True
    assert cands[0].company == "Bedrop"
    assert cands[0].published_at is not None
    assert "Shoot Reels" in cands[0].description
