import requests
from bs4 import BeautifulSoup
import logging
import sys
import os
# Import existing Twitter client
# Import existing Twitter client
from main_v2 import post_tweet, get_x_client
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()

# Config
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger('TechNews')

class TechNewsBot:
    def __init__(self):
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }

    def _generate_ai_hook(self, prompt_template: str, content: str) -> str:
        """Helper to call OpenAI"""
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key: return None
        
        try:
            client = OpenAI(api_key=api_key)
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt_template.format(content=content)}],
                max_tokens=100,
                temperature=0.8
            )
            return resp.choices[0].message.content.strip()
        except Exception as e:
            logger.error(f"AI Generation Error: {e}")
            return None

    def generate_ai_news_hook(self, title: str, description: str) -> str:
        """Sharp-tongued commentary for Techmeme"""
        prompt = """
        Act as a snarky tech gossip columnist (like a mix of TechCrunch and a Twitter influencer).
        Write a very short, catchy tweet intro (max 150 chars) for this tech news.
        Be opinionated. If it's big news, hype it. If it's boring, be sarcastic.
        Use 1 fitting emoji.
        
        News: "{content}"
        
        Output only the tweet text. No quotes.
        """
        content = f"{title}. {description[:200]}"
        return self._generate_ai_hook(prompt, content)

    def generate_ai_product_hook(self, title: str, description: str) -> str:
        """Analyst commentary for Product Hunt"""
        prompt = """
        Act as a plugged-in product analyst.
        Write a short tweet intro (max 150 chars) explaining WHY this product matters.
        Focus on the "Use Case" or the problem it solves. Don't just repeat features.
        Use 1 fitting emoji.
        
        Product: "{content}"
        
        Output only the tweet text. No quotes.
        """
        content = f"{title}: {description[:200]}"
        return self._generate_ai_hook(prompt, content)

    def scrape_techmeme(self):
        """Fetches the Techmeme top headline (via RSS)"""
        url = "https://www.techmeme.com/feed.xml"
        try:
            import xml.etree.ElementTree as ET
            resp = requests.get(url, headers=self.headers, timeout=10)
            root = ET.fromstring(resp.content)
            
            # The first item is always the headline
            item = root.find('./channel/item')
            if not item:
                logger.error("Techmeme RSS boş.")
                return None
            
            title = item.find('title').text
            link = item.find('link').text
            
            # The description contains HTML; extract the text
            description_html = item.find('description').text
            soup = BeautifulSoup(description_html, 'html.parser')
            clean_desc = soup.get_text().strip()
            
            # Format the tweet
            # AI Fallback Logic
            ai_hook = self.generate_ai_news_hook(title, clean_desc)
            if ai_hook:
                tweet = f"{ai_hook}\n\n📰 {title}\n\n🔗 {link}\n\n#TechNews"
            else:
                tweet = f"📰 TECHMEME MANŞET\n\n🚨 {title}\n\n{clean_desc[:100]}...\n\n🔗 {link}\n\n#TechNews #Breaking #Technology"
                
            logger.info(f"Techmeme bulundu: {title}")
            return tweet
            
        except Exception as e:
            logger.error(f"Techmeme Scrape Hatası: {e}")
            return None

    def scrape_producthunt(self):
        """Fetches the Product Hunt product of the day (via RSS)"""
        url = "https://www.producthunt.com/feed"
        try:
            import xml.etree.ElementTree as ET
            resp = requests.get(url, headers=self.headers, timeout=10)
            root = ET.fromstring(resp.content)
            
            # First item (most recent/popular)
            # The RSS may use a namespace; try a plain find
            item = root.find('./channel/item')
            if not item:
                logger.error("Product Hunt RSS boş.")
                return None
                
            title = item.find('title').text
            link = item.find('link').text
            description = item.find('description').text
            
            # Strip HTML tags (naively)
            soup = BeautifulSoup(description, 'html.parser')
            clean_desc = soup.get_text().strip()
            
            
            # AI Fallback Logic
            ai_hook = self.generate_ai_product_hook(title, clean_desc)
            if ai_hook:
                tweet = f"{ai_hook}\n\n🚀 {title}\n\n🔗 {link}\n\n#ProductHunt #Startup"
            else:
                tweet = f"🚀 PRODUCT HUNT GÜNÜN ÜRÜNÜ\n\n✨ {title}\n\n💡 {clean_desc[:120]}...\n\n🔗 {link}\n\n#ProductHunt #NewTool #Startup"

            logger.info(f"PH bulundu: {title}")
            return tweet
            
        except Exception as e:
            logger.error(f"Product Hunt Scrape Hatası: {e}")
            return None

    def scrape_github_trending(self):
        """Fetches the #1 GitHub Trending repo"""
        url = "https://github.com/trending"
        try:
            resp = requests.get(url, headers=self.headers, timeout=10)
            soup = BeautifulSoup(resp.content, 'html.parser')
            
            # First article (Box-row)
            article = soup.find('article', class_='Box-row')
            if not article:
                logger.error("GitHub Trending yapısı değişmiş.")
                return None
                
            # Repo Name (h2 > a) -> "user / repo"
            h2 = article.find('h2')
            if not h2: return None
            
            repo_link_tag = h2.find('a')
            repo_name = repo_link_tag.get_text().strip().replace('\n', '').replace(' ', '')
            repo_path = repo_link_tag['href']
            link = f"https://github.com{repo_path}"
            
            # Description (p)
            p = article.find('p')
            desc = p.get_text().strip() if p else "No description."
            
            # Stars today (the last span)
            # Structure: <span class="d-inline-block float-sm-right"> <svg>...</svg> 123 stars today </span>
            # Simply look for "stars today" in the text
            all_text = article.get_text()
            stars_today = "Unknown"
            if "stars today" in all_text:
                # Split into lines and find it
                for line in all_text.split('\n'):
                     if "stars today" in line:
                         stars_today = line.strip().replace(' stars today', '')
                         break
            
            # Tweet
            tweet = f"🔥 GITHUB TRENDING #1\n\n📦 {repo_name}\n⭐ {stars_today} stars today\n\n💡 {desc[:100]}...\n\n🔗 {link}\n\n#OpenSource"
            
            # Dynamic tags (based on content)
            desc_lower = desc.lower()
            if any(x in desc_lower for x in ['llm', 'gpt', 'ai ', 'artificial intelligence', 'model', 'neural']):
                tweet += " #AI"
            if 'game' in desc_lower:
                tweet += " #GameDev"
            if 'web' in desc_lower or 'css' in desc_lower or 'react' in desc_lower:
                 tweet += " #WebDev"
                
            logger.info(f"GitHub Trending bulundu: {repo_name}")
            return tweet
            
        except Exception as e:
            logger.error(f"GitHub Scrape Hatası: {e}")
            return None

    def run(self, source: str):
        logger.info(f"Bot çalışıyor... Kaynak: {source}")
        tweet_text = None
        
        if source == 'techmeme':
            tweet_text = self.scrape_techmeme()
        elif source == 'producthunt':
            tweet_text = self.scrape_producthunt()
        elif source == 'github':
            tweet_text = self.scrape_github_trending()
        else:
            logger.error("Geçersiz kaynak. Seçenekler: techmeme, producthunt, github")
            return

        if tweet_text:
            # Post the tweet
            try:
                # We call post_tweet from main_v2
                # Note: post_tweet has a 'print' inside, which is enough for logging.
                # Safe check for length
                if len(tweet_text) > 280:
                    tweet_text = tweet_text[:277] + "..."
                    
                logger.info(f"Tweetleniyor:\n{tweet_text}")
                post_tweet(tweet_text) # Real tweet
            except Exception as e:
                logger.error(f"Tweet atma hatası: {e}")
        else:
            logger.warning("İçerik bulunamadı, tweet atılmadı.")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Kullanım: python tech_news.py [techmeme|producthunt]")
        sys.exit(1)
        
    source_arg = sys.argv[1]
    bot = TechNewsBot()
    bot.run(source_arg)
