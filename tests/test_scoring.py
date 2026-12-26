from main_v2 import SCORE_RULES, calculate_importance_score


def tm(name, owner="Some Owner LLC", goods="", int_class="025"):
    return {
        "mark_name": name,
        "owner": owner,
        "goods_services": goods,
        "international_class": int_class,
    }


def test_missing_name_is_rejected():
    score, _ = calculate_importance_score(tm(""))
    assert score == -999


def test_plain_filing_scores_zero():
    score, reasons = calculate_importance_score(tm("Riverbend Outfitters"))
    assert score == 0
    assert reasons == []


def test_known_company_owner():
    score, reasons = calculate_importance_score(tm("Riverbend Outfitters", owner="Apple Inc."))
    assert score == SCORE_RULES["known_company"]
    assert any("Apple" in r for r in reasons)


def test_known_company_needs_a_whole_word():
    # "Intel" must not match "Intelligent"
    score, _ = calculate_importance_score(tm("Riverbend Outfitters", owner="Intelligent Widgets LLC"))
    assert score == 0


def test_ai_keyword_needs_a_whole_word():
    with_ai, _ = calculate_importance_score(tm("Riverbend AI Outfitters"))
    without_ai, _ = calculate_importance_score(tm("Riverbend Air Outfitters"))
    assert with_ai == SCORE_RULES["ai_keyword"]
    assert without_ai == 0


def test_tech_keyword_in_goods():
    score, _ = calculate_importance_score(tm("Riverbend Outfitters", goods="Blockchain based ledgers"))
    assert score == SCORE_RULES["tech_keyword"]


def test_tech_class():
    score, _ = calculate_importance_score(tm("Riverbend Outfitters", int_class="9"))
    assert score == SCORE_RULES["tech_class"]


def test_short_name():
    score, _ = calculate_importance_score(tm("Zorb"))
    assert score == SCORE_RULES["short_name"]


def test_boring_pattern_wins():
    score, _ = calculate_importance_score(tm("Riverbend Baptist Church"))
    assert score == SCORE_RULES["boring_match"]


def test_scores_add_up():
    score, _ = calculate_importance_score(
        tm("Riverbend AI Outfitters", owner="Google LLC", int_class="042")
    )
    assert score == (
        SCORE_RULES["known_company"] + SCORE_RULES["ai_keyword"] + SCORE_RULES["tech_class"]
    )
