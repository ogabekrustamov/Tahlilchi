from datetime import timedelta
from pathlib import Path

from core import seed_data
from core.db import MemoryRepository
from core.normalize import SYSTEM_PROMPT
from core.prices import cheaper_option, overcharge_flag
from db.make_seed import render


def test_seed_sql_is_generated_from_seed_data():
    on_disk = Path("db/seed.sql").read_text(encoding="utf-8")
    assert on_disk == render(), "run: python -m db.make_seed"


def test_seed_covers_spec_minimum():
    rows = seed_data.observations()
    assert len(rows) >= 50
    assert len({store for _, _, store, _ in rows}) >= 4
    assert all(isinstance(p, int) and p > 0 for *_, p in rows)


def test_normalizer_knows_seed_names():
    for name in seed_data.SEED_PRODUCTS:
        assert f'"{name}"' in SYSTEM_PROMPT


async def test_memory_repo_seed_drives_price_check():
    repo = MemoryRepository()
    repo.load_seed()
    banana = next(pid for key, pid in repo.products.items() if key[0] == "banan")
    obs = (await repo.price_observations([banana], seed_data.OBSERVED_AT - timedelta(days=1)))[banana]
    assert len(obs) == 6

    assert overcharge_flag(0, "Banan", 30000, obs, threshold=1.30, min_obs=3) is not None
    assert overcharge_flag(0, "Banan", 20890, obs, threshold=1.30, min_obs=3) is None
    option = cheaper_option(0, 20890, None, obs)
    assert option is not None and option.store_name == "Korzinka" and option.unit_price == 19490
