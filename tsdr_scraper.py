"""
USPTO trademark data through the official TSDR API.

The API needs a free key (https://account.uspto.gov/api-manager/), read from
the USPTO_API_KEY environment variable. Up to 25 serial numbers are fetched
per request, and requests are spaced out to stay under the documented limit
of 60 requests per minute.
"""

import json
import logging
import os
import time
from datetime import datetime
from typing import Dict, List, Optional

import requests

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

API_BASE_URL = "https://tsdrapi.uspto.gov/ts/cd"
API_KEY_ENV = "USPTO_API_KEY"
BATCH_SIZE = 25             # the API accepts at most 25 serial numbers per request
MIN_REQUEST_INTERVAL = 1.1  # seconds; keeps the bot under 60 requests per minute
SERIES_SIZE = 1_000_000     # serial number = two-digit series code + six digits
# When a series fills up USPTO continues in another one: series 99 was
# followed by series 50 in July 2026.
NEXT_SERIES = {99: 50}

STATE_FILE = "scraper_state.json"
DEFAULT_SERIAL = 99530000


class TSDRError(Exception):
    """The API refused the request (missing or invalid key, or an unexpected answer)."""


class TSDRScraper:
    """Reads new trademark applications from the TSDR API."""

    def __init__(self, rate_limit_delay: float = MIN_REQUEST_INTERVAL, api_key: Optional[str] = None):
        self.rate_limit_delay = max(rate_limit_delay, MIN_REQUEST_INTERVAL)
        self.last_request_time = 0.0
        self.api_key = api_key or os.environ.get(API_KEY_ENV, "")
        self.session = requests.Session()
        self.session.headers.update({"USPTO-API-KEY": self.api_key, "Accept": "application/json"})
        self.state = self._load_state()

    # ----- state -----

    def _load_state(self) -> dict:
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, 'r') as f:
                    return json.load(f)
            except (OSError, ValueError):
                pass
        return {
            "last_serial": DEFAULT_SERIAL,
            "highest_valid_serial": DEFAULT_SERIAL,
            "last_scan_time": None,
        }

    def _save_state(self):
        with open(STATE_FILE, 'w') as f:
            json.dump(self.state, f, indent=2)

    # ----- HTTP -----

    def _rate_limit(self):
        elapsed = time.time() - self.last_request_time
        if elapsed < self.rate_limit_delay:
            time.sleep(self.rate_limit_delay - elapsed)
        self.last_request_time = time.time()

    def _get(self, path: str, retries: int = 3) -> Optional[requests.Response]:
        """GET with rate limiting. Returns None for 'not found' and after repeated failures."""
        if not self.api_key:
            raise TSDRError(f"{API_KEY_ENV} is not set")

        url = f"{API_BASE_URL}/{path}"
        for attempt in range(retries + 1):
            self._rate_limit()
            try:
                response = self.session.get(url, timeout=30)
            except requests.RequestException as e:
                logger.error(f"Request failed (attempt {attempt + 1}): {e}")
                time.sleep((attempt + 1) * 2)
                continue

            if response.status_code == 200:
                return response
            if response.status_code in (204, 404):
                return None
            if response.status_code in (401, 403):
                raise TSDRError(f"The TSDR API refused the key (HTTP {response.status_code})")
            if response.status_code == 429:
                wait_time = (attempt + 1) * 30
                logger.warning(f"Rate limit reached (429). Waiting {wait_time}s...")
                time.sleep(wait_time)
                continue
            if response.status_code >= 500:
                time.sleep((attempt + 1) * 5)
                continue
            raise TSDRError(f"Unexpected HTTP {response.status_code}: {response.text[:200]}")
        return None

    def fetch_batch(self, serials: List[int]) -> List[Dict]:
        """Fetch up to 25 serial numbers in one request. Unknown serials are left out."""
        if not serials:
            return []
        if len(serials) > BATCH_SIZE:
            raise ValueError(f"At most {BATCH_SIZE} serial numbers per request")

        response = self._get("caseMultiStatus/sn?ids=" + ",".join(str(s) for s in serials))
        if response is None:
            return []
        try:
            payload = response.json()
        except ValueError:
            logger.error("The API answer was not JSON")
            return []

        trademarks = []
        for transaction in payload.get("transactionList") or []:
            for case in transaction.get("trademarks") or []:
                tm = self._parse_case(case)
                if tm:
                    trademarks.append(tm)
        trademarks.sort(key=lambda tm: int(tm["serial_number"]))
        return trademarks

    def fetch_trademark(self, serial: int) -> Optional[Dict]:
        """Fetch a single trademark, or None if the serial number is unknown."""
        found = self.fetch_batch([serial])
        return found[0] if found else None

    # ----- parsing -----

    def _parse_case(self, case: Dict) -> Optional[Dict]:
        status = case.get("status") or {}
        serial = status.get("serialNumber")
        mark_name = (status.get("markElement") or "").strip()
        if not serial or not mark_name:
            return None  # design-only marks have no text to post

        goods = [g.get("description") or "" for g in case.get("gsList") or []]
        goods_text = "; ".join(g.strip() for g in goods if g.strip())[:500]
        filing_date = status.get("filingDate")

        return {
            "serial_number": str(serial),
            "mark_name": mark_name,
            "filing_date": filing_date,
            "filing_date_raw": self._display_date(filing_date),
            "status": (status.get("extStatusDesc") or "").strip() or None,
            "status_date": status.get("statusDate"),
            "mark_type": self._mark_type(status),
            "owner": self._owner_name(case.get("parties") or {}),
            "goods_services": goods_text or None,
            "international_class": self._first_class(case.get("gsList") or []),
            "drawing_type": status.get("markDrawingCd"),
            "image_url": f"{API_BASE_URL}/rawImage/{serial}",
            "tsdr_url": f"https://tsdr.uspto.gov/caseviewer/SNUM/{serial}",
            "scraped_at": datetime.now().isoformat(),
        }

    @staticmethod
    def _display_date(iso_date: Optional[str]) -> Optional[str]:
        """'2026-07-18' -> 'Jul. 18, 2026' (the format the tweets use)."""
        if not iso_date:
            return None
        try:
            return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%b. %d, %Y")
        except ValueError:
            return iso_date

    @staticmethod
    def _mark_type(status: Dict) -> Optional[str]:
        if status.get("trademark"):
            return "Trademark"
        if status.get("serviceMark"):
            return "Service Mark"
        return None

    @staticmethod
    def _owner_name(parties: Dict) -> Optional[str]:
        """Name of the most recent owner.

        Owners are grouped by party type (10 = original applicant,
        20 = owner at publication, 30 = original registrant, ...); the
        highest group is the latest one.
        """
        groups = parties.get("ownerGroups") or {}
        for key in sorted(groups, key=lambda k: int(k) if str(k).isdigit() else -1, reverse=True):
            for party in groups[key] or []:
                name = (party.get("name") or "").strip()
                if name:
                    return name
        return None

    @staticmethod
    def _first_class(gs_list: List[Dict]) -> Optional[str]:
        for item in gs_list:
            code = item.get("primeClassCode")
            if code:
                return str(code)
            for cls in item.get("internationalClasses") or []:
                if cls.get("code"):
                    return str(cls["code"])
        return None

    # ----- images -----

    def download_image(self, url: str, serial: str) -> Optional[str]:
        """Download the mark drawing and return the local file name."""
        if not url:
            return None
        self._rate_limit()
        try:
            response = self.session.get(url, timeout=20)
            if response.status_code == 200 and response.content:
                filename = f"temp_{serial}.jpg"
                with open(filename, 'wb') as f:
                    f.write(response.content)
                return filename
        except requests.RequestException as e:
            logger.error(f"Image download error {serial}: {e}")
        return None

    # ----- discovery -----

    def _highest_in_window(self, start: int) -> Optional[int]:
        """Highest known serial among the 25 numbers starting at `start`."""
        series_end = (start // SERIES_SIZE + 1) * SERIES_SIZE - 1
        serials = [s for s in range(start, start + BATCH_SIZE) if s <= series_end]
        found = self.fetch_batch(serials)
        return max(int(tm["serial_number"]) for tm in found) if found else None

    def find_latest_serial(self) -> int:
        """Find the newest serial number, starting from the last one seen."""
        logger.info("Looking for the latest serial number...")
        low = int(self.state.get("highest_valid_serial", DEFAULT_SERIAL))

        # Move on to the next series if the current one is finished.
        next_series = NEXT_SERIES.get(low // SERIES_SIZE)
        if next_series is not None and self._highest_in_window(next_series * SERIES_SIZE + 1) is not None:
            logger.info(f"Serial numbers continue in series {next_series}")
            low = next_series * SERIES_SIZE + 1

        # Grow the step until nothing is found, then narrow down.
        step = 1000
        while self._highest_in_window(low + step) is not None:
            low += step
            step *= 2
        high = low + step
        while high - low > BATCH_SIZE:
            mid = (low + high) // 2
            if self._highest_in_window(mid) is not None:
                low = mid
            else:
                high = mid
        latest = self._highest_in_window(low) or low

        logger.info(f"Latest serial: {latest}")
        self.state["highest_valid_serial"] = latest
        self._save_state()
        return latest

    def scan_range(self, start: int, end: int, workers: int = 1) -> List[Dict]:
        """Fetch every trademark between two serial numbers (inclusive).

        `workers` is kept for compatibility; requests are sequential because
        the API allows a limited number of requests per minute.
        """
        logger.info(f"Scanning {start} - {end}")
        started = time.time()
        trademarks: List[Dict] = []
        serials = list(range(start, end + 1))
        for i in range(0, len(serials), BATCH_SIZE):
            trademarks.extend(self.fetch_batch(serials[i:i + BATCH_SIZE]))
        trademarks.sort(key=lambda tm: int(tm["serial_number"]))
        logger.info(f"Done: {len(trademarks)} trademarks in {time.time() - started:.1f}s")
        return trademarks

    def scan_new_trademarks(self, count: int = 100) -> List[Dict]:
        """Fetch the latest `count` serial numbers."""
        latest = self.find_latest_serial()
        trademarks = self.scan_range(latest - count + 1, latest)
        self.state["last_scan_time"] = datetime.now().isoformat()
        self._save_state()
        return trademarks

    def get_trademarks_since_last_scan(self) -> List[Dict]:
        """Fetch what was filed since the previous call."""
        last_serial = int(self.state.get("last_serial", DEFAULT_SERIAL))
        latest = self.find_latest_serial()
        if latest // SERIES_SIZE == last_serial // SERIES_SIZE and latest <= last_serial:
            logger.info("No new trademarks")
            return []
        if latest // SERIES_SIZE != last_serial // SERIES_SIZE:
            last_serial = (latest // SERIES_SIZE) * SERIES_SIZE
        trademarks = self.scan_range(last_serial + 1, latest)
        self.state["last_serial"] = latest
        self._save_state()
        return trademarks


# Filtering functions
class TrademarkFilter:
    """Trademark filtering class"""
    
    # Interesting companies
    INTERESTING_OWNERS = [
        "apple", "google", "meta", "microsoft", "amazon", "nvidia", "tesla",
        "openai", "anthropic", "alphabet", "facebook", "instagram", "whatsapp",
        "netflix", "disney", "warner", "sony", "samsung", "huawei", "xiaomi",
        "tiktok", "bytedance", "twitter", "spacex", "uber", "airbnb", "stripe",
        "coinbase", "binance", "palantir", "snowflake", "databricks", "figma"
    ]
    
    # Interesting keywords (matched as whole words)
    INTERESTING_KEYWORDS = [
        " ai ", " ai", "ai ", "-ai", "ai-",  # AI terms
        "gpt", "llm", "neural", "quantum", "blockchain", "crypto", "nft",
        "metaverse", "robot", "autonomous", "drone",
        "chatbot", "copilot", "autopilot", "self-driving", "machine learning",
        "deep learning", "generative", "virtual reality", "augmented reality",
        "artificial intelligence", "smart", "bot", "assistant", "vision pro"
    ]
    
    # Major international classes (tech/software)
    INTERESTING_CLASSES = ["009", "035", "042", "038", "041"]  # Software, business, tech
    
    @classmethod
    def is_interesting(cls, trademark: Dict) -> tuple[bool, str]:
        """Check whether a trademark is interesting and return the reason why"""
        
        mark_name = (trademark.get("mark_name") or "").lower()
        owner = (trademark.get("owner") or "").lower()
        goods = (trademark.get("goods_services") or "").lower()
        int_class = trademark.get("international_class") or ""
        
        # Owner check
        for company in cls.INTERESTING_OWNERS:
            if company in owner:
                return True, f"🏢 {company.title()} şirketinden"
        
        # Keyword check (in the mark name)
        for keyword in cls.INTERESTING_KEYWORDS:
            if keyword in mark_name:
                return True, f"🔑 '{keyword}' keyword'ü içeriyor"
        
        # Keyword check (in goods/services)
        for keyword in cls.INTERESTING_KEYWORDS:
            if keyword in goods:
                return True, f"📦 '{keyword}' ürün/hizmetinde"
        
        # Class check
        if int_class in cls.INTERESTING_CLASSES:
            # The class alone is not enough; at least one more interesting trait is required
            if len(mark_name) <= 3 or any(c.isdigit() for c in mark_name):
                return True, f"🏷️ Tech class ({int_class}) + kısa/unique isim"
        
        return False, ""
    
    @classmethod
    def filter_interesting(cls, trademarks: List[Dict]) -> List[Dict]:
        """Filter the interesting trademarks"""
        interesting = []
        for tm in trademarks:
            is_interesting, reason = cls.is_interesting(tm)
            if is_interesting:
                tm["interest_reason"] = reason
                interesting.append(tm)
        return interesting


if __name__ == "__main__":
    scraper = TSDRScraper()
    for tm in scraper.scan_new_trademarks(count=25):
        print(f"{tm['serial_number']}  {tm['mark_name']}  ({tm['owner']})")
