
import re

class WeirdFilter:
    def __init__(self):
        # 1. Funny / interesting words (clean list)
        self.funny_keywords = [
            "ZOMBIE", "ALIEN", "NINJA", "UNICORN", "MAGIC", "WIZARD",
            "MEME", "DOGE", "CRYPTO", "HODL", "MOON", "LAMBO",
            "BEER", "VODKA", "WHISKEY", "Tequila", "WINE",  # Drink names tend to be funny
            "TOILET", "POOP", "FART", # Childish humor
            "WTF", "OMG", "LOL", "LMAO", "YOLO", 
            "DUDE", "BRO", "GUY", "CHICK",
            "HATE", "LOVE", "KISS", "MARRY", "DIVORCE",
            "DEAD", "ALIVE", "GHOST", "MONSTER",
            "LAZY", "CRAZY", "STUPID", "IDIOT", "GENIUS",
            "CAT", "DOG", "MONKEY", "APE" # Animals (Bored Ape etc.)
        ]
        
        # 2. Blocked words (political / NSFW / hate)
        self.block_keywords = [
            "FUCK", "SHIT", "BITCH", "ASSHOLE", "CUNT", "DICK", "PUSSY", "SEX", "PORN",
            "TRUMP", "BIDEN", "OBAMA", "HARRIS", "REPUBLICAN", "DEMOCRAT", "MAGA",
            "NAZI", "HITLER", "KKK", "TERROR", "JIHAD", "KILL", "MURDER", "RAPE"
        ]

    def check_weirdness(self, mark_name: str, goods: str) -> dict:
        """
        Analyze the mark and return a 'weirdness score'.
        Return: {is_weird: bool, score: int, reason: str}
        """
        score = 0
        reason = []
        mark_upper = mark_name.upper()
        
        # 0. Safety check (block list)
        for bad_word in self.block_keywords:
            if re.search(r'\b' + re.escape(bad_word) + r'\b', mark_upper):
                return {"is_weird": False, "score": -100, "reason": "Blocked Content"}

        # 1. Keyword match
        for word in self.funny_keywords:
            if re.search(r'\b' + re.escape(word) + r'\b', mark_upper):
                score += 30
                reason.append(f"Keyword: {word}")

        # 2. Long slogan check (funny phrases tend to be long)
        # E.g. "I CAME HERE TO DRINK MILK AND KICK ASS" -> 10 words
        word_count = len(mark_upper.split())
        if word_count > 6:
            score += 20
            reason.append("Long Slogan")
            
        # 3. Punctuation marks (! or ?)
        if "!" in mark_upper or "?" in mark_upper:
            score += 15
            reason.append("Punctuation")

        # 4. Repeated letters (e.g. WOOOOOW)
        if re.search(r'(.)\1{2,}', mark_upper): # same letter 3 times
            score += 15
            reason.append("Repeated Chars")

        # Decision
        is_weird = score >= 40 # Score threshold (needs at least 1 keyword + 1 trait)
        
        return {
            "is_weird": is_weird,
            "score": score,
            "reason": ", ".join(reason)
        }
