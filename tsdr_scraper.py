"""
TSDR (Trademark Status & Document Retrieval) Scraper
Fetches near real-time USPTO trademark data
"""

import requests
from bs4 import BeautifulSoup
import re
import time
import json
import os
from datetime import datetime
from typing import Optional, Dict, List
import logging

# Logging setup
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Constants
TSDR_BASE_URL = "https://tsdr.uspto.gov/statusview/sn{serial}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

# State file
STATE_FILE = "scraper_state.json"


class TSDRScraper:
    """USPTO TSDR Scraper - near real-time trademark data"""
    
    # User Agents to rotate
    USER_AGENTS = [
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:126.0) Gecko/20100101 Firefox/126.0",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/115.0"
    ]
    
    def __init__(self, rate_limit_delay: float = 1.0):
        self.rate_limit_delay = rate_limit_delay
        self.last_request_time = 0
        self.state = self._load_state()
        self._reset_session()

    def _reset_session(self):
        """Create a fresh session with a random User-Agent"""
        import random
        self.session = requests.Session()
        ua = random.choice(self.USER_AGENTS)
        self.session.headers.update({
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        })
        logger.debug(f"New session created with UA: {ua[:30]}...")
        
    def _load_state(self) -> dict:
        """Load the scraper state"""
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, 'r') as f:
                    return json.load(f)
            except:
                pass
        return {
            "last_serial": 99530000,  # Starting point
            "highest_valid_serial": 99530000,
            "last_scan_time": None
        }
    
    def _save_state(self):
        """Save the scraper state"""
        with open(STATE_FILE, 'w') as f:
            json.dump(self.state, f, indent=2)
    
    def _rate_limit(self):
        """Rate limiting - without overloading USPTO"""
        elapsed = time.time() - self.last_request_time
        if elapsed < self.rate_limit_delay:
            time.sleep(self.rate_limit_delay - elapsed)
        self.last_request_time = time.time()
    
    def fetch_trademark(self, serial: int, retries: int = 3) -> Optional[Dict]:
        """Fetch the details of a single trademark (with retries)"""
        
        for attempt in range(retries + 1):
            self._rate_limit()
            
            url = TSDR_BASE_URL.format(serial=serial)
            try:
                response = self.session.get(url, timeout=20)
                
                # Rate limit handling
                if response.status_code == 429:
                    wait_time = (attempt + 1) * 5
                    logger.warning(f"Rate limit (429) serial {serial}. Waiting {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                
                if response.status_code == 403:
                    logger.warning(f"HTTP 403 (Forbidden) on serial {serial}. Resetting session...")
                    self._reset_session()
                    time.sleep(2) # Extra wait after reset
                    continue

                if response.status_code != 200:
                    logger.warning(f"HTTP {response.status_code} requesting serial {serial}")
                    return None
                
                data = self._parse_trademark_page(response.text, serial)
                if data:
                    return data
                
                # If parsing failed, it might be a partial page due to server load
                # Log it, but don't retry immediately unless we are sure it's a server error
                # For now, return None if parser fails (valid page but data missing)
                return None
                
            except requests.RequestException as e:
                logger.error(f"Error fetching serial {serial} (Attempt {attempt+1}): {e}")
                if attempt < retries:
                    time.sleep((attempt + 1) * 2)
                else:
                    return None
        return None
    
    def _parse_trademark_page(self, html: str, serial: int) -> Optional[Dict]:
        """Parse the TSDR HTML page"""
        soup = BeautifulSoup(html, 'html.parser')
        
        # Find the mark name
        mark_name = self._extract_value(soup, "Mark Literal Elements:")
        if not mark_name:
            mark_name = self._extract_value(soup, "Mark:")
        
        if not mark_name:
            return None  # Invalid/empty trademark
        
        # Extract the other fields
        filing_date = self._extract_value(soup, "Application Filing Date:")
        status = self._extract_value(soup, "Status:")
        status_date = self._extract_value(soup, "Status Date:")
        mark_type = self._extract_value(soup, "Mark Type:")
        
        # Owner info
        owner = self._extract_owner(soup)
        
        # Goods/Services
        goods_services = self._extract_goods_services(soup)
        
        # International Class
        int_class = self._extract_value(soup, "International Class:")
        
        # Drawing Type
        drawing_type = self._extract_value(soup, "Mark Drawing Type:")

        # Image URL
        image_url = self._extract_image_url(soup)
        
        return {
            "serial_number": str(serial),
            "mark_name": mark_name.strip() if mark_name else None,
            "filing_date": self._parse_date(filing_date),
            "filing_date_raw": filing_date.strip() if filing_date else None,
            "status": status.strip() if status else None,
            "status_date": status_date.strip() if status_date else None,
            "mark_type": mark_type.strip() if mark_type else None,
            "owner": owner,
            "goods_services": goods_services,
            "international_class": int_class.strip() if int_class else None,
            "drawing_type": drawing_type.strip() if drawing_type else None,
            "image_url": image_url,
            "tsdr_url": f"https://tsdr.uspto.gov/caseviewer/SNUM/{serial}",
            "scraped_at": datetime.now().isoformat()
        }
    
    def _extract_value(self, soup: BeautifulSoup, key: str) -> Optional[str]:
        """Extract the value from a key-value pair"""
        key_div = soup.find('div', class_='key', string=re.compile(re.escape(key)))
        if key_div:
            value_div = key_div.find_next_sibling('div', class_='value')
            if value_div:
                return value_div.get_text(strip=True)
        return None
    
    def _extract_owner(self, soup: BeautifulSoup) -> Optional[str]:
        """Extract the owner info"""
        # Find the owner section
        owner_section = soup.find('div', id='ownerSection')
        if owner_section:
            name_div = owner_section.find('div', class_='value')
            if name_div:
                return name_div.get_text(strip=True)
        
        # Alternative path
        owner = self._extract_value(soup, "Owner Name:")
        if owner:
            return owner
        
        return None
    
    def _extract_goods_services(self, soup: BeautifulSoup) -> Optional[str]:
        """Extract the Goods/Services info"""
        # Method 1: the 'Goods/Services:' or 'For:' label
        keys = [r'Goods/Services:', r'For:', r'International Class:']
        
        for key in keys:
             gs_div = soup.find('div', class_='key', string=re.compile(key, re.IGNORECASE))
             if gs_div:
                 value_div = gs_div.find_next_sibling('div', class_='value')
                 if value_div:
                     text = value_div.get_text(strip=True)
                     # With 'For:' it sometimes includes the class info too; clean that up
                     return text[:500]

        # Method 2: section ID
        gs_section = soup.find('div', id='goodsServicesSection')
        if gs_section:
            value_div = gs_section.find('div', class_='value')
            if value_div:
                return value_div.get_text(strip=True)[:500]  # First 500 characters
        
        return None
    
    def _parse_date(self, date_str: str) -> Optional[str]:
        """Convert a date string to ISO format"""
        if not date_str:
            return None
        
        date_str = date_str.strip()
        
        # Format: "Dec. 05, 2025" or "Nov. 17, 2025"
        try:
            dt = datetime.strptime(date_str, "%b. %d, %Y")
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            pass
        
        # Format: "December 05, 2025"
        try:
            dt = datetime.strptime(date_str, "%B %d, %Y")
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            pass

        return None

    def _extract_image_url(self, soup: BeautifulSoup) -> Optional[str]:
        """Find the URL of the mark image"""
        img = soup.find('img', id='markImage')
        if img and img.get('src'):
            src = img['src']
            if src.startswith('http'):
                return src
            # If it is a relative path, make it a full URL (if needed)
            return src
        return None

    def download_image(self, url: str, serial: str) -> Optional[str]:
        """Download and save the image"""
        if not url: return None
        
        try:
            response = self.session.get(url, timeout=10)
            if response.status_code == 200:
                filename = f"temp_{serial}.jpg"
                with open(filename, 'wb') as f:
                    f.write(response.content)
                return filename
        except Exception as e:
            logger.error(f"Image download error {serial}: {e}")
            
        return None
    
    def find_latest_serial(self) -> int:
        """Find the latest valid serial number (binary search)"""
        logger.info("En son serial numarası aranıyor...")
        
        low = self.state.get("highest_valid_serial", 99530000)
        high = low + 50000  # A reasonable upper bound
        
        # Find the upper bound first
        while self.fetch_trademark(high) is not None:
            low = high
            high += 10000
        
        # Binary search
        while low < high - 1:
            mid = (low + high) // 2
            if self.fetch_trademark(mid) is not None:
                low = mid
            else:
                high = mid
        
        logger.info(f"En son geçerli serial: {low}")
        self.state["highest_valid_serial"] = low
        self._save_state()
        
        return low
    
    def scan_new_trademarks(self, count: int = 100) -> List[Dict]:
        """Scan for new trademarks"""
        logger.info(f"Son {count} trademark taranıyor...")
        
        latest = self.find_latest_serial()
        start = latest - count + 1
        
        trademarks = []
        for serial in range(start, latest + 1):
            tm = self.fetch_trademark(serial)
            if tm:
                trademarks.append(tm)
                logger.info(f"✓ {serial}: {tm['mark_name'][:50] if tm['mark_name'] else 'N/A'}")
        
        self.state["last_scan_time"] = datetime.now().isoformat()
        self._save_state()
        
        return trademarks
    
    def scan_range(self, start: int, end: int, workers: int = 3) -> List[Dict]:
        """Scan the trademarks in a given range (parallel/safe)"""
        import concurrent.futures
        
        logger.info(f"🚀 Taranıyor: {start} - {end} (Parallel Workers: {workers})")
        
        serials = list(range(start, end + 1))
        trademarks = []
        found_count = 0
        start_time = time.time()
        
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            # Future -> serial mapping
            future_to_serial = {executor.submit(self.fetch_trademark, serial): serial for serial in serials}
            
            for i, future in enumerate(concurrent.futures.as_completed(future_to_serial)):
                serial = future_to_serial[future]
                try:
                    tm = future.result()
                    if tm:
                        trademarks.append(tm)
                        found_count += 1
                        logger.info(f"✓ {serial}: {tm['mark_name'][:30]}")
                    else:
                        # logger.debug(f"✗ {serial}: Not found or error")
                        pass
                except Exception as exc:
                    logger.error(f"Generate exception for {serial}: {exc}")
                
                # Progress log (every 10 items)
                if (i + 1) % 10 == 0:
                    elapsed = time.time() - start_time
                    rate = (i + 1) / elapsed if elapsed > 0 else 0
                    logger.info(f"İlerleme: {i+1}/{len(serials)} ({found_count} bulundu) - {rate:.2f}/s")
        
        # Sort the results (they can arrive out of order since it is parallel)
        trademarks.sort(key=lambda x: int(x['serial_number']))
        
        elapsed = time.time() - start_time
        logger.info(f"✅ Tamamlandı: {len(trademarks)} trademark, {elapsed:.1f}s")
        
        return trademarks

    def scan_range_slow(self, start: int, end: int) -> List[Dict]:
        """Old sequential scan (kept as a fallback)"""
        logger.info(f"Taranıyor (yavaş): {start} - {end}")
        
        trademarks = []
        for serial in range(start, end + 1):
            tm = self.fetch_trademark(serial)
            if tm:
                trademarks.append(tm)
                if len(trademarks) % 10 == 0:
                    logger.info(f"İlerleme: {len(trademarks)} trademark bulundu")
        
        return trademarks
    
    def get_trademarks_since_last_scan(self) -> List[Dict]:
        """Get the new trademarks since the last scan"""
        last_serial = self.state.get("last_serial", 99530000)
        latest = self.find_latest_serial()
        
        if latest <= last_serial:
            logger.info("Yeni trademark yok")
            return []
        
        logger.info(f"Yeni trademark'lar taranıyor: {last_serial + 1} - {latest}")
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


def test_scraper():
    """Test the scraper"""
    scraper = TSDRScraper(rate_limit_delay=0.5)
    
    # Test a single trademark
    print("\n=== Tek Trademark Test ===")
    tm = scraper.fetch_trademark(99530000)
    if tm:
        print(json.dumps(tm, indent=2, ensure_ascii=False))
    
    # Scan the last 20 trademarks
    print("\n=== Son 20 Trademark ===")
    trademarks = scraper.scan_new_trademarks(count=20)
    
    print(f"\nToplam: {len(trademarks)} trademark bulundu")
    
    # Filtering test
    print("\n=== İlginç Olanlar ===")
    interesting = TrademarkFilter.filter_interesting(trademarks)
    for tm in interesting:
        print(f"- {tm['mark_name']}: {tm.get('interest_reason', 'N/A')}")
    
    print(f"\nİlginç: {len(interesting)} / {len(trademarks)}")


if __name__ == "__main__":
    test_scraper()
