"""Bot flows with mocked Telegram objects and the in-memory repository (no network).

Covers: album grouping, "Add another receipt", auto-suggest Yes, Unlink, Edit total,
Complaint, /stats, /narx, /delete, /dashboard and the card texts.
"""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

import core.db
from bot import linking
from bot.card import render_card
from bot.handlers import callbacks, commands, edit, photo
from bot.keyboards import DeleteMeCb, LinkCb, ReceiptCb
from core.complaint import ComplaintOutcome
from core.config import Settings
from core.db import MemoryRepository
from core.models import CheaperOption, Flag, FlagType, ReceiptResult, ResultStatus
from core.validate import TASHKENT
from tests.test_purchases import ITEMS, MILK, WHEN, save

TG_ID = 77


@pytest.fixture
def repo(monkeypatch):
    repo = MemoryRepository()
    monkeypatch.setattr(core.db, "_repo", repo)
    linking.pending_links.clear(TG_ID)
    yield repo
    linking.pending_links.clear(TG_ID)


async def make_user(repo):
    user, _ = await repo.get_or_create_user(TG_ID)
    await repo.set_language(TG_ID, "en")
    return user["id"]


class Chat:
    """Collects everything the bot sends."""

    def __init__(self):
        self.sent: list[tuple[str, object]] = []

    def message(self, media_group_id=None, text=None):
        async def answer(text, reply_markup=None, **_):
            self.sent.append((text, reply_markup))
            return SimpleNamespace(edit_text=edit_text)

        async def edit_text(text, reply_markup=None, **_):
            self.sent.append((text, reply_markup))

        async def edit_reply_markup(reply_markup=None):
            pass

        return SimpleNamespace(
            from_user=SimpleNamespace(id=TG_ID), chat=SimpleNamespace(id=TG_ID),
            media_group_id=media_group_id, text=text,
            answer=answer, edit_text=edit_text, edit_reply_markup=edit_reply_markup,
            photo=[SimpleNamespace(file_id="f")],
        )

    def callback(self):
        return SimpleNamespace(from_user=SimpleNamespace(id=TG_ID), message=self.message(), answer=AsyncMock())

    def texts(self) -> list[str]:
        return [text for text, _ in self.sent]

    def buttons(self) -> list[str]:
        out = []
        for _, markup in self.sent:
            for row in getattr(markup, "inline_keyboard", []) or []:
                out += [b.text for b in row]
        return out


def fake_pipeline(monkeypatch, repo, receipts):
    """process_receipt that saves the next prepared receipt into the repo."""
    queue = list(receipts)

    async def process(image_bytes, telegram_id):
        user, _ = await repo.get_or_create_user(telegram_id)
        kwargs = queue.pop(0)
        rid = await save(repo, user["id"], **kwargs)
        return await repo.get_receipt(user["id"], rid)

    monkeypatch.setattr(photo, "process_receipt", process)
    monkeypatch.setattr(photo, "_download", AsyncMock(return_value=b"img"))


def state() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=TG_ID, user_id=TG_ID))


# --- grouping ---------------------------------------------------------------------

async def test_album_becomes_one_purchase_with_crosscheck_card(repo, monkeypatch):
    await make_user(repo)
    monkeypatch.setattr(linking.albums, "wait_s", 0.05)
    changed = [{**ITEMS[0], "unit_price": 12500, "line_total": 25000}, ITEMS[1]]
    fake_pipeline(monkeypatch, repo, [dict(items=ITEMS, total=28000), dict(items=changed, total=29000)])
    chat = Chat()

    await photo.on_photo(chat.message(media_group_id="g1"), bot=SimpleNamespace())
    await photo.on_photo(chat.message(media_group_id="g1"), bot=SimpleNamespace())
    await asyncio.sleep(0.3)

    assert len(repo.purchases) == 1
    assert next(iter(repo.purchases.values()))["link_method"] == "album"
    card = chat.texts()[-1]
    assert "2 receipts compared" in card
    assert "12 000 so'm vs 12 500 so'm" in card
    assert "Totals differ by 1 000 so'm" in card
    assert "📝 Complaint" in chat.buttons()


async def test_add_another_receipt_button_links_next_photo(repo, monkeypatch):
    uid = await make_user(repo)
    first = await save(repo, uid, items=ITEMS, total=28000)
    fake_pipeline(monkeypatch, repo, [dict(items=[], total=28000, kind="card_slip")])
    chat = Chat()

    await callbacks.on_receipt_action(chat.callback(), ReceiptCb(action="add", receipt_id=first), state())
    assert "within 10 minutes" in chat.texts()[-1]
    await photo.on_photo(chat.message(), bot=SimpleNamespace())

    purchase = next(iter(repo.purchases.values()))
    assert purchase["link_method"] == "manual"
    assert "2 receipts compared" in chat.texts()[-1]


async def test_auto_suggest_asks_and_links_only_on_yes(repo, monkeypatch):
    uid = await make_user(repo)
    first = await save(repo, uid, items=ITEMS, total=28000)
    fake_pipeline(monkeypatch, repo, [dict(items=[], total=28000, kind="card_slip",
                                           when=WHEN + timedelta(minutes=2))])
    chat = Chat()

    await photo.on_photo(chat.message(), bot=SimpleNamespace())
    assert "Is this the same purchase as Korzinka" in chat.texts()[-1]
    assert repo.purchases == {}  # never linked silently

    new_id = max(repo.receipts)
    await callbacks.on_link_answer(chat.callback(), LinkCb(answer="yes", existing_id=first, new_id=new_id))
    assert next(iter(repo.purchases.values()))["link_method"] == "auto"
    assert "Compared on totals only" in chat.texts()[-1]


async def test_unlink_button_dissolves_two_receipt_purchase(repo):
    uid = await make_user(repo)
    from core.purchases import link_receipts
    a = await save(repo, uid, items=ITEMS, total=28000)
    b = await save(repo, uid, items=ITEMS, total=28000)
    await link_receipts(repo, uid, [a, b], "album")
    chat = Chat()
    await callbacks.on_receipt_action(chat.callback(), ReceiptCb(action="unlink", receipt_id=b), state())
    assert repo.purchases == {}
    assert any("unlinked" in text for text in chat.texts())


# --- edit total, complaint ------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("125000", 125000), ("125 000", 125000), ("125.000", 125000), ("125 000,00 so'm", 125000),
    ("jami 31500", 31500), ("abc", None), ("0", None),
])
def test_parse_total_input(text, expected):
    assert edit.parse_total_input(text) == expected


async def test_edit_total_flow_updates_and_revalidates(repo):
    uid = await make_user(repo)
    rid = await save(repo, uid, items=ITEMS, total=99000, flags=[Flag(type=FlagType.MATH, detail={
        "check": "sum", "items_sum": 28000, "total": 99000, "diff": -71000})])
    chat, fsm = Chat(), state()

    await callbacks.on_receipt_action(chat.callback(), ReceiptCb(action="edit", receipt_id=rid), fsm)
    await edit.on_new_total(chat.message(text="oops"), fsm)
    assert "doesn't look like an amount" in chat.texts()[-1]
    await edit.on_new_total(chat.message(text="28 000"), fsm)

    assert repo.receipts[rid]["total"] == 28000
    assert all(f["type"] != "math" for f in repo.flags[rid])
    assert await fsm.get_state() is None
    assert "28 000 so'm" in chat.texts()[-1]


async def test_complaint_button_sends_draft_and_where_to_file(repo, monkeypatch):
    uid = await make_user(repo)
    rid = await save(repo, uid, items=ITEMS, total=28000, flags=[Flag(type=FlagType.FISCAL, detail={"reason": "no_qr"})])
    draft = AsyncMock(return_value=ComplaintOutcome(text="Hurmatli <agentlik>, ..."))
    monkeypatch.setattr(callbacks, "draft_complaint", draft)
    chat = Chat()

    await callbacks.on_receipt_action(chat.callback(), ReceiptCb(action="complaint", receipt_id=rid), state())

    assert draft.await_args.args[2] == "en"
    assert "<pre>Hurmatli &lt;agentlik&gt;, ...</pre>" in chat.texts()
    assert "never sends anything" in chat.texts()[-1]


# --- commands ---------------------------------------------------------------------------

async def test_stats_command(repo):
    uid = await make_user(repo)
    await save(repo, uid, items=ITEMS, total=28000, when=datetime.now(TASHKENT))
    chat = Chat()
    await commands.cmd_stats(chat.message())
    assert "Total: 28 000 so'm in 1 purchases" in chat.texts()[-1]
    assert "Food: 28 000 so'm" in chat.texts()[-1]


async def test_narx_lists_cheapest_stores(repo):
    await make_user(repo)
    milk = await repo.get_or_create_product(MILK)
    for n, price in enumerate([13000, 11000, 12000], 1):
        repo.stores[100 + n] = {"id": 100 + n, "name": f"Store {n}", "name_latin": None, "tax_id": None}
        await repo.add_price_observations([{"product_id": milk, "store_id": 100 + n, "unit_price": price,
                                            "observed_at": datetime.now(TASHKENT), "source": "seed"}])
    chat = Chat()
    await commands.cmd_narx(chat.message(), SimpleNamespace(args="Сут"), state())
    text = chat.texts()[-1]
    assert "sut (1 l)" in text
    assert text.index("Store 2") < text.index("Store 3") < text.index("Store 1")

    await commands.cmd_narx(chat.message(), SimpleNamespace(args="xyzxyz"), state())
    assert "No prices found" in chat.texts()[-1]



async def test_narx_button_asks_then_answers(repo):
    await make_user(repo)
    milk = await repo.get_or_create_product(MILK)
    repo.stores[101] = {"id": 101, "name": "Store 1", "name_latin": None, "tax_id": None}
    await repo.add_price_observations([{"product_id": milk, "store_id": 101, "unit_price": 12000,
                                        "observed_at": datetime.now(TASHKENT), "source": "seed"}])
    chat, fsm = Chat(), state()
    await commands.btn_narx(chat.message(), fsm)
    assert "Which product?" in chat.texts()[-1]
    assert await fsm.get_state() == commands.NarxQuery.waiting.state
    await commands.on_narx_query(chat.message(text="sut"), fsm)
    assert "Store 1" in chat.texts()[-1] and await fsm.get_state() is None


def test_menu_has_every_action_in_every_language():
    from bot.i18n import LANGUAGES
    from bot.menu import MENU_ROWS, all_button_texts, main_menu

    keys = [k for row in MENU_ROWS for k in row]
    assert len(all_button_texts()) == len(keys) * len(LANGUAGES)   # no missing or shared labels
    for lang in LANGUAGES:
        assert len([b for row in main_menu(lang).keyboard for b in row]) == len(keys)


async def test_delete_command_removes_user_data(repo):
    uid = await make_user(repo)
    await save(repo, uid, items=ITEMS, total=28000)
    repo.images[f"{TG_ID}/abc.jpg"] = b"x"
    chat = Chat()
    await commands.cmd_delete(chat.message())
    await commands.on_delete_me(chat.callback(), DeleteMeCb(answer="yes"), state())
    assert repo.users == {} and repo.receipts == {} and repo.images == {}
    assert "deleted" in chat.texts()[-1]


async def test_dashboard_link(repo, monkeypatch):
    await make_user(repo)
    monkeypatch.setattr(commands, "get_settings",
                        lambda: Settings(_env_file=None, dashboard_url="https://dash.example/"))
    chat = Chat()
    await commands.cmd_dashboard(chat.message())
    button = chat.sent[-1][1].inline_keyboard[0][0]
    url = button.web_app.url  # https: opens inside Telegram as a Mini App
    token = url.split("t=")[1]
    assert url.startswith("https://dash.example/me?t=") and button.url is None
    assert repo.dashboard_tokens[token]["expires_at"] > datetime.now(TASHKENT)


async def test_dashboard_link_local_http_is_a_plain_link(repo, monkeypatch):
    await make_user(repo)
    monkeypatch.setattr(commands, "get_settings",
                        lambda: Settings(_env_file=None, dashboard_url="http://localhost:3000"))
    chat = Chat()
    await commands.cmd_dashboard(chat.message())
    button = chat.sent[-1][1].inline_keyboard[0][0]
    assert button.url.startswith("http://localhost:3000/me?t=") and button.web_app is None


# --- card texts -----------------------------------------------------------------------

def test_card_explains_flags_and_cheaper_store():
    from tests.test_extract import SAMPLE
    result = ReceiptResult(
        status=ResultStatus.OK, receipt_id=1, receipt=SAMPLE,
        flags=[Flag(type=FlagType.OVERCHARGE, detail={"item_index": 0, "name": "Сут 1л", "price": 12000,
                                                     "median": 9000, "percent_above": 33})],
        cheaper=[CheaperOption(item_index=0, store_id=2, store_name="Makro", unit_price=9500, saving=2500)],
    )
    card = render_card(result, "en")
    assert "⚠️ Сут 1л" in card
    assert "33% above the usual price (9 000 so'm)" in card
    assert "Сут 1л: 9 500 so'm at Makro (−2 500 so'm)" in card
