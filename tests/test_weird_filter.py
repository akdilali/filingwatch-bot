from weird_filter import WeirdFilter


def check(mark):
    return WeirdFilter().check_weirdness(mark, "")


def test_plain_name_is_not_weird():
    result = check("ACME TOOLS")
    assert result["is_weird"] is False
    assert result["score"] == 0


def test_single_keyword_is_below_threshold():
    result = check("ZOMBIE")
    assert result["score"] == 30
    assert result["is_weird"] is False


def test_keyword_with_punctuation_is_weird():
    result = check("ZOMBIE COFFEE!")
    assert result["score"] == 45
    assert result["is_weird"] is True
    assert "Keyword: ZOMBIE" in result["reason"]
    assert "Punctuation" in result["reason"]


def test_two_keywords_are_weird():
    assert check("NINJA UNICORN")["is_weird"] is True


def test_long_slogan_adds_points():
    result = check("I CAME HERE TO DRINK MILK TODAY")
    assert "Long Slogan" in result["reason"]
    assert result["score"] == 20


def test_repeated_characters_add_points():
    assert "Repeated Chars" in check("WOOOOW")["reason"]


def test_keyword_must_be_a_whole_word():
    # "CAT" is a keyword, "CATALOG" is not
    assert check("CATALOG")["score"] == 0


def test_blocked_word_is_never_weird():
    result = check("ZOMBIE NAZI!")
    assert result["is_weird"] is False
    assert result["score"] == -100
    assert result["reason"] == "Blocked Content"
