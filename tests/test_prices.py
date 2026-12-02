from datetime import datetime, timedelta

from core.models import FlagType
from core.prices import (
    Observation, cheaper_option, cheapest_store, median_price, overcharge_flag, recent, unit_price_for,
)

NOW = datetime(2026, 12, 2, 12, 0)


def obs(price, store=1, days_ago=1, receipt_id=None, name=None):
    return Observation(product_id=1, store_id=store, store_name=name or f"Store {store}", unit_price=price,
                       observed_at=NOW - timedelta(days=days_ago), receipt_id=receipt_id)


MILK = [obs(11000, 1), obs(12000, 2), obs(12500, 3), obs(13000, 4)]  # median 12250


def test_median():
    assert median_price(MILK) == 12250
    assert median_price([]) is None


def test_recent_drops_old_and_own_receipt():
    data = [obs(1, days_ago=5), obs(2, days_ago=31), obs(3, receipt_id=9)]
    assert [o.unit_price for o in recent(data, NOW, exclude_receipt_id=9)] == [1]


def test_price_just_under_threshold_not_flagged():
    assert overcharge_flag(0, "Sut", 15925, MILK, threshold=1.3, min_obs=3) is None  # exactly 1.3 x


def test_inflated_price_flagged():
    flag = overcharge_flag(2, "Sut", 18000, MILK, threshold=1.3, min_obs=3)
    assert flag.type is FlagType.OVERCHARGE
    assert flag.detail == {"item_index": 2, "name": "Sut", "price": 18000, "median": 12250,
                           "percent_above": 47, "observations": 4}


def test_too_few_observations_not_flagged():
    assert overcharge_flag(0, "Sut", 50000, MILK[:2], threshold=1.3, min_obs=3) is None


def test_cheapest_store_uses_store_median():
    data = [obs(9000, 1), obs(15000, 1), obs(11000, 2)]  # store 1 median 12000
    assert cheapest_store(data) == (2, "Store 2", 11000)


def test_cheaper_option_excludes_own_store_and_only_when_cheaper():
    opt = cheaper_option(0, 13000, store_id=4, observations=MILK)
    assert (opt.store_id, opt.unit_price, opt.saving) == (1, 11000, 2000)
    assert cheaper_option(0, 11000, store_id=4, observations=MILK) is None
    assert cheaper_option(0, 13000, store_id=1, observations=[obs(11000, 1)]) is None


def test_unit_price_fallback():
    assert unit_price_for(2, None, 24000) == 12000
    assert unit_price_for(1.5, 6000, 9000) == 6000
    assert unit_price_for(0, None, None) is None
