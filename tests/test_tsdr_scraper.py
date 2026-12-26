import pytest

import tsdr_scraper
from tsdr_scraper import TSDRError, TSDRScraper


def case(serial, mark="ACME", owner="Acme LLC", goods=("Software",), prime="009", filed="2026-07-18"):
    return {
        "status": {"serialNumber": serial, "markElement": mark, "filingDate": filed,
                   "extStatusDesc": "New application", "statusDate": filed,
                   "markDrawingCd": "4", "trademark": True},
        "parties": {"ownerGroups": {"10": [{"name": owner}]}},
        "gsList": [{"description": g, "primeClassCode": prime,
                    "internationalClasses": [{"code": prime}]} for g in goods],
    }


class FakeResponse:
    def __init__(self, status_code, payload=None, content=b""):
        self.status_code = status_code
        self._payload = payload
        self.content = content
        self.text = str(payload)

    def json(self):
        return self._payload


class FakeSession:
    """Answers caseMultiStatus requests from a set of existing serial numbers."""

    def __init__(self, existing=(), cases=None, statuses=None):
        self.existing = set(existing)
        self.cases = cases or {}
        self.statuses = list(statuses or [])
        self.headers = {}
        self.calls = []

    def get(self, url, timeout=None):
        self.calls.append(url)
        if self.statuses:
            return FakeResponse(self.statuses.pop(0))
        if "/rawImage/" in url:
            return FakeResponse(200, content=b"png-bytes")
        ids = [int(i) for i in url.split("ids=")[1].split(",")]
        found = [i for i in ids if i in self.existing or i in self.cases]
        if not found:
            return FakeResponse(404)
        return FakeResponse(200, {
            "transactionList": [{"trademarks": [self.cases.get(i) or case(i)]} for i in found],
            "missedElements": [str(i) for i in ids if i not in found],
        })


@pytest.fixture
def make_scraper(tmp_path, monkeypatch):
    monkeypatch.setattr(tsdr_scraper, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(tsdr_scraper.time, "sleep", lambda s: None)
    monkeypatch.chdir(tmp_path)

    def build(session, state=None, api_key="test-key"):
        scraper = TSDRScraper(api_key=api_key)
        scraper.session = session
        if state:
            scraper.state.update(state)
        return scraper

    return build


def test_missing_key_is_an_error(make_scraper, monkeypatch):
    monkeypatch.delenv("USPTO_API_KEY", raising=False)
    scraper = make_scraper(FakeSession(), api_key="")
    with pytest.raises(TSDRError):
        scraper.fetch_trademark(50000001)


def test_parses_a_case(make_scraper):
    session = FakeSession(cases={50000100: case(
        50000100, mark=" RIVERBEND ", owner="Riverbend Inc.",
        goods=("Downloadable software", "Consulting"), prime="009")})
    tm = make_scraper(session).fetch_trademark(50000100)
    assert tm["serial_number"] == "50000100"
    assert tm["mark_name"] == "RIVERBEND"
    assert tm["owner"] == "Riverbend Inc."
    assert tm["goods_services"] == "Downloadable software; Consulting"
    assert tm["international_class"] == "009"
    assert tm["filing_date"] == "2026-07-18"
    assert tm["filing_date_raw"] == "Jul. 18, 2026"
    assert tm["tsdr_url"] == "https://tsdr.uspto.gov/caseviewer/SNUM/50000100"
    assert tm["image_url"].endswith("/rawImage/50000100")


def test_latest_owner_group_wins(make_scraper):
    c = case(50000100)
    c["parties"]["ownerGroups"] = {"10": [{"name": "First Owner"}], "20": [{"name": "Later Owner"}]}
    assert make_scraper(FakeSession(cases={50000100: c})).fetch_trademark(50000100)["owner"] == "Later Owner"


def test_mark_without_text_is_skipped(make_scraper):
    session = FakeSession(cases={50000100: case(50000100, mark="")})
    assert make_scraper(session).fetch_trademark(50000100) is None


def test_unknown_serial_returns_none(make_scraper):
    assert make_scraper(FakeSession()).fetch_trademark(50000100) is None


def test_scan_range_uses_batches_of_25(make_scraper):
    session = FakeSession(existing=range(50000001, 50000061))
    found = make_scraper(session).scan_range(50000001, 50000060)
    assert [int(tm["serial_number"]) for tm in found] == list(range(50000001, 50000061))
    assert len(session.calls) == 3
    assert all(len(url.split("ids=")[1].split(",")) <= 25 for url in session.calls)


def test_more_than_25_serials_in_one_batch_is_rejected(make_scraper):
    with pytest.raises(ValueError):
        make_scraper(FakeSession()).fetch_batch(list(range(50000001, 50000030)))


def test_find_latest_serial(make_scraper):
    session = FakeSession(existing=range(50000001, 50123457))
    scraper = make_scraper(session, state={"highest_valid_serial": 50100000})
    assert scraper.find_latest_serial() == 50123456
    assert scraper.state["highest_valid_serial"] == 50123456
    assert len(session.calls) < 40


def test_find_latest_serial_moves_to_the_next_series(make_scraper):
    session = FakeSession(existing=list(range(99000001, 99946500)) + list(range(50000001, 50004322)))
    scraper = make_scraper(session, state={"highest_valid_serial": 99767322})
    assert scraper.find_latest_serial() == 50004321


def test_find_latest_serial_stays_when_next_series_is_empty(make_scraper):
    session = FakeSession(existing=range(99000001, 99800001))
    scraper = make_scraper(session, state={"highest_valid_serial": 99767322})
    assert scraper.find_latest_serial() == 99800000


def test_rate_limit_answer_is_retried(make_scraper):
    session = FakeSession(existing=[50000100], statuses=[429])
    assert make_scraper(session).fetch_trademark(50000100) is not None
    assert len(session.calls) == 2


def test_refused_key_stops_the_scan(make_scraper):
    with pytest.raises(TSDRError):
        make_scraper(FakeSession(statuses=[403])).fetch_trademark(50000100)


def test_download_image(make_scraper):
    scraper = make_scraper(FakeSession())
    assert scraper.download_image("https://tsdrapi.uspto.gov/ts/cd/rawImage/50000100", "50000100") == "temp_50000100.jpg"
