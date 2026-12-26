import requests
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
import os
import json
import time
import re
import logging
from datetime import datetime
from main_v2 import post_tweet, get_x_client, KNOWN_TICKERS

# --- CONFIG ---
SEC_RSS_URL = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=D&output=atom"
USER_AGENT = "FilingWatch Bot (bot@filingwatch.com)" # SEC requires this!
STATE_FILE = "sec_state.json"
MIN_AMOUNT = 20_000_000 # $20 Million Whale Filter

# --- LOGGING ---
logging.basicConfig(
    filename='sec_bot.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger()
console = logging.StreamHandler()
console.setLevel(logging.INFO)
logger.addHandler(console)

class SECMonitor:
    def __init__(self):
        self.headers = {'User-Agent': USER_AGENT}
        self.last_link = self.load_state()

    def load_state(self):
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, 'r') as f:
                    data = json.load(f)
                    return data.get('last_link')
            except:
                pass
        return None

    def save_state(self, link):
        try:
            with open(STATE_FILE, 'w') as f:
                json.dump({'last_link': link, 'updated_at': datetime.now().isoformat()}, f)
        except Exception as e:
            logger.error(f"State save error: {e}")

    def get_filings(self):
        """Fetches the latest forms from the RSS feed"""
        try:
            resp = requests.get(SEC_RSS_URL, headers=self.headers, timeout=20)
            if resp.status_code != 200:
                logger.error(f"SEC RSS Error: {resp.status_code}")
                return []
            
            # Atom Feed Parsing
            # To avoid XML namespace issues, plain string handling or feedparser could be used
            # Here we go with ElementTree and handle the namespace
            root = ET.fromstring(resp.content)
            entries = []
            
            # Atom namespace usually: {http://www.w3.org/2005/Atom}
            # Simply look for 'entry' in the tags
            for child in root:
                if 'entry' in child.tag:
                    entries.append(child)
                    
            filings = []
            for entry in entries:
                f = {}
                for node in entry:
                    if 'title' in node.tag: f['title'] = node.text
                    if 'link' in node.tag: f['link'] = node.attrib.get('href')
                    if 'summary' in node.tag: f['summary'] = node.text
                    if 'updated' in node.tag: f['date'] = node.text
                
                # Form D only (the URL already filters, but double-check)
                if 'D' in f.get('title', ''):
                    filings.append(f)
            
            return filings # Oldest to newest or the reverse. RSS usually gives newest -> oldest.
            
        except Exception as e:
            logger.error(f"RSS Parse Error: {e}")
            return []

    def get_details(self, filing_link):
        """Opens the detail page and extracts the amount"""
        # filing_link looks like this: https://www.sec.gov/Archives/edgar/data/123/000123...-index.htm
        # What we actually need is the XML/HTML document.
        # We scrape the index page and take the first link from the "Primary Document" table.
        
        try:
            # 1. Index page
            resp = requests.get(filing_link, headers=self.headers, timeout=10)
            soup = BeautifulSoup(resp.content, 'html.parser')
            
            # Find the Primary Document link
            # Table class="tableFile"
            doc_link = None
            for row in soup.find_all('tr'):
                cols = row.find_all('td')
                if len(cols) > 3:
                    # Column 3 = Document (index 2), Column 4 = Type (index 3)
                    doc_type = cols[3].get_text().strip()
                    if doc_type == 'D':
                        # Link index 2
                        a_tag = cols[2].find('a')
                        if a_tag:
                            href = a_tag['href']
                            # Prefer XML, otherwise HTML
                            current_link = "https://www.sec.gov" + href
                            if not doc_link or href.endswith('.xml'):
                                doc_link = current_link
                                if href.endswith('.xml'): 
                                    break # Found the XML, done
            
            if not doc_link:
                return None, 0

            # 2. Fetch the document
            time.sleep(0.2) # Rate limit courtesy
            resp_doc = requests.get(doc_link, headers=self.headers, timeout=10)
            content = resp_doc.text
            
            # 3. Find "Total Amount Sold" via regex
            # XML pattern: <totalAmountSold>1000000</totalAmountSold>
            # HTML pattern: "Total Amount Sold" ... "$ 1,000,000"
            
            amount = 0
            
            # Pattern 1: XML
            m_xml = re.search(r'<totalAmountSold>[^<]*\$?([0-9,]+)[^<]*</totalAmountSold>', content, re.IGNORECASE)
            if m_xml:
                clean_str = m_xml.group(1).replace(',', '')
                try: amount = float(clean_str)
                except: pass
            
            # Pattern 2: Text Search (Fallback)
            if amount == 0:
                # Find the "Total Amount Sold" text
                idx = content.find("Total Amount Sold")
                if idx != -1:
                    snippet = content[idx:idx+200]
                    # "$ 350,000" or "350000"
                    # Simple regex: $ and digits
                    nums = re.findall(r'\$?\s?([0-9,]{4,})', snippet)
                    if nums:
                        try: amount = float(nums[0].replace(',', ''))
                        except: pass

            return doc_link, amount

        except Exception as e:
            logger.error(f"Details Parse Error: {e}")
            return None, 0

    def format_amount(self, amount):
        if amount >= 1_000_000_000:
            return f"${amount/1_000_000_000:.1f} Billion"
        elif amount >= 1_000_000:
            return f"${amount/1_000_000:.1f} Million"
        else:
            return f"${amount:,.0f}"

    def run(self):
        logger.info("SEC Bot taraması başladı...")
        filings = self.get_filings()
        
        # Comes newest -> oldest. Reverse it so we tweet oldest to newest (chronological)
        filings.reverse()
        
        new_last_link = self.last_link
        processed_count = 0
        
        # On the first run, don't tweet everything; just mark the latest one
        if not self.last_link and filings:
            self.save_state(filings[-1]['link'])
            logger.info("İlk kurulum: State kaydedildi, tweet atılmadı.")
            return

        for f in filings:
            link = f['link']
            title = f['title'] # E.g. "Form D - OPENAI INC (000...)"
            
            # State check: skip this link if it was already processed (or is older than that)
            # Simple logic: stop when the link matches (we were heading towards newer... actually we reversed it)
            # Logic: We process everything NEWER than last_link.
            # RSS links act like unique ids.
            
            # Still, finding last_link in the RSS list and taking what follows is safer.
            # Put simply: if link == last_link, everything up to this point is already processed (in the reversed list).
            # No, in the reversed list: [Old .... Last ... New ... New]
            # Use flag-based logic instead.
            pass 
        
        # More robust logic:
        # Use the RSS order (newest -> oldest). Collect entries until we hit last_link.
        # Then reverse the collected (new) entries and tweet them.
        
        filings = self.get_filings() # Fetch again (newest -> oldest)
        new_entries = []
        
        for f in filings:
            if f['link'] == self.last_link:
                break
            new_entries.append(f)
            
        if not new_entries:
            logger.info("Yeni SEC bildirimi yok.")
            return

        logger.info(f"{len(new_entries)} yeni bildirim var. Detaylar çekiliyor...")
        
        # Process oldest to newest
        for f in reversed(new_entries):
            # Extract the company name: "D - Company Name (CIK)" -> "Company Name"
            # Title format: "D - OpenAI, Inc. (0001956665) (Filer)"
            company_name = "Unknown Company"
            try:
                parts = f['title'].split('-')
                if len(parts) > 1:
                    raw_name = parts[1].strip()
                    # Strip the parentheses (CIK code etc.)
                    company_name = re.sub(r'\s*\(.*?\)', '', raw_name).strip()
            except:
                pass
                
            doc_link, amount = self.get_details(f['link'])
            
            if amount < MIN_AMOUNT:
                logger.info(f"Skipped {company_name}: ${amount:,.0f} < ${MIN_AMOUNT:,.0f}")
                new_last_link = f['link'] # Advance anyway
                continue
                
            # WHALE ALERT! 🐋
            emoji = "💰"
            if amount >= 100_000_000:
                emoji = "🐋"

            # Dynamic Headers (Human/Conversational Style)
            import random
            headers = [
                "Fresh capital detected. This one looks interesting:",
                "Another massive check just got signed:",
                "Just spotted this significant raise:",
                "Big money moves detected in the filings:"
            ]
            header = random.choice(headers)

            tweet = f"{emoji} {header}\n\n🏢 {company_name}\n💵 {self.format_amount(amount)} Raised\n\n📄 Form D (Private Placement)\n🔗 {doc_link}"
            
            # Ticker check?
            # Private companies have no ticker, but check anyway
            
            logger.info(f"Yayınlanıyor: {company_name} - {amount}")
            try:
                post_tweet(tweet)
                time.sleep(5) # Don't flood
            except Exception as e:
                logger.error(f"Tweet error: {e}")
                
            new_last_link = f['link']
            
        # Save the last processed link
        self.save_state(new_last_link)
        logger.info("SEC taraması tamamlandı.")

if __name__ == "__main__":
    bot = SECMonitor()
    bot.run()
