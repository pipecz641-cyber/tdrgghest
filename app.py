import asyncio
import json
import logging
import os
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, KeyboardButton, LabeledPrice,
                           Message, PreCheckoutQuery, ReplyKeyboardMarkup,
                           ReplyKeyboardRemove)

# ===================== НАСТРОЙКИ =====================
OWNER_ID = 8889698658          # @ssd_03
ADMIN_CAN_WITHDRAW = True      # False = админы видят только баланс бота

# Значения по умолчанию. Цены и названия можно менять прямо в боте
# (меню владельца -> «⚙️ Цены и названия»), то, что изменено в боте, главнее.
VIDEOS = {
    1: {"title": "Видео 1", "price": 10},
    2: {"title": "Видео 2", "price": 20},
    3: {"title": "Видео 3", "price": 20},
    4: {"title": "Видео 4", "price": 20},
    5: {"title": "Видео 5", "price": 20},
    6: {"title": "Видео 6", "price": 20},
    7: {"title": "Видео 7", "price": 20},
}

TOPUP_AMOUNTS = [20, 50, 100, 250]   # суммы пополнения личного баланса (⭐)

WELCOME = "Привет! 👋 Купить видео можно у нас, выбирай что хочешь:"
# =====================================================

BASE = Path(__file__).resolve().parent
DATA_FILE = BASE / "data.json"
dp = Dispatcher()


def get_token() -> str:
    # 1) переменная окружения BOT_TOKEN (вкладка Environment / Startup на хостинге)
    token = os.getenv("BOT_TOKEN", "").strip()
    # 2) файл .env рядом с app.py (строка BOT_TOKEN=...)
    env_file = BASE / ".env"
    if not token and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("BOT_TOKEN="):
                token = line.split("=", 1)[1].strip().strip('"').strip("'")
                break
    # 3) token.txt (для запуска на ПК через start.bat)
    if not token and (BASE / "token.txt").exists():
        token = (BASE / "token.txt").read_text(encoding="utf-8").strip()
    return token


class AddAdmin(StatesGroup):
    waiting_id = State()


class EditVideo(StatesGroup):
    waiting = State()


def load() -> dict:
    d = {"admins": [], "sales": 0, "stars": 0, "file_ids": {}, "balances": {}, "videos": {}}
    if DATA_FILE.exists():
        try:
            d.update(json.loads(DATA_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    for k, v in list(d["file_ids"].items()):   # старый формат: одно видео -> список
        if isinstance(v, dict):
            d["file_ids"][k] = [v]
    return d


def save(d: dict) -> None:
    DATA_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def get_video(n: int, d: dict | None = None) -> dict:
    d = d or load()
    base, ov = VIDEOS[n], d["videos"].get(str(n), {})
    return {"title": ov.get("title", base["title"]), "price": int(ov.get("price", base["price"]))}


def get_bal(uid: int) -> int:
    return int(load()["balances"].get(str(uid), 0))


def is_owner(uid: int) -> bool:
    return uid == OWNER_ID


def is_staff(uid: int) -> bool:
    return is_owner(uid) or uid in load()["admins"]


def can_withdraw(uid: int) -> bool:
    return is_owner(uid) or (ADMIN_CAN_WITHDRAW and uid in load()["admins"])


# ---------- клавиатуры ----------
def shop_kb(uid: int) -> InlineKeyboardMarkup:
    d = load()
    rows = [[InlineKeyboardButton(text=get_video(n, d)["title"], callback_data=f"v:{n}")]
            for n in VIDEOS]
    rows.append([InlineKeyboardButton(text="💰 Мой баланс", callback_data="bal")])
    if is_staff(uid):  # обычные покупатели этой кнопки не видят
        rows.append([InlineKeyboardButton(text="🔧 В админку", callback_data="to_admin")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def staff_kb(uid: int) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(text="💰 Мой баланс"), KeyboardButton(text="🏦 Баланс бота")]]
    if can_withdraw(uid):
        rows.append([KeyboardButton(text="🎁 Вывести подарком")])
    row = [KeyboardButton(text="🎞 Видео")]
    if is_owner(uid):
        row.append(KeyboardButton(text="⚙️ Цены и названия"))
    rows.append(row)
    if is_owner(uid):
        rows.append([KeyboardButton(text="➕ Добавить админа")])
    rows.append([KeyboardButton(text="👤 Режим покупателя")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def staff_greeting(uid: int) -> str:
    return "Здравствуй, владелец! Что пожелаешь?" if is_owner(uid) else "Здравствуй, админ! Что пожелаешь?"


def get_media(d: dict, n: int) -> list:
    return d["file_ids"].get(str(n), [])


async def send_all(bot: Bot, chat_id: int, n: int, items: list) -> None:
    title = get_video(n)["title"]
    failed = 0
    for i, media in enumerate(items):
        cap = title if len(items) == 1 else f"{title} — {i + 1}/{len(items)}"
        try:
            if media["kind"] == "document":
                await bot.send_document(chat_id, media["id"], caption=cap, protect_content=True)
            else:
                await bot.send_video(chat_id, media["id"], caption=cap, protect_content=True)
        except Exception:
            failed += 1
            logging.exception("send failed")
        if i < len(items) - 1:
            await asyncio.sleep(0.4)
    if failed:
        await bot.send_message(chat_id, f"Не удалось отправить {failed} из {len(items)} видео. Напишите владельцу.")
        try:
            await bot.send_message(OWNER_ID, f"⚠️ Набор {n}: не отправилось {failed} из {len(items)} (покупатель {chat_id}).")
        except Exception:
            pass


# ---------- /start и режим покупателя ----------
@dp.message(CommandStart())
async def start(m: Message, state: FSMContext):
    await state.clear()
    uid = m.from_user.id
    if is_staff(uid):
        await m.answer(staff_greeting(uid), reply_markup=staff_kb(uid))
    else:
        await m.answer(WELCOME, reply_markup=shop_kb(uid))


@dp.message(Command("shop"))
@dp.message(F.text == "👤 Режим покупателя")
@dp.message(F.text == "🛍 Магазин (тест)")
async def buyer_mode(m: Message):
    uid = m.from_user.id
    if is_staff(uid):
        await m.answer(
            "👤 Режим покупателя: так бот выглядит для обычного человека. "
            "Можно покупать и пополнять баланс. Назад — кнопка «🔧 В админку».",
            reply_markup=ReplyKeyboardRemove(),
        )
    await m.answer(WELCOME, reply_markup=shop_kb(uid))


@dp.callback_query(F.data == "to_admin")
async def to_admin(c: CallbackQuery):
    uid = c.from_user.id
    if not is_staff(uid):
        await c.answer()
        return
    await c.message.answer(staff_greeting(uid), reply_markup=staff_kb(uid))
    await c.answer()


# ---------- личный баланс ----------
def balance_text(uid: int) -> str:
    return (f"💰 Ваш баланс: {get_bal(uid)} ⭐\n"
            "Его можно тратить на видео. Пополнить баланс можно звёздами.")


def balance_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Пополнить", callback_data="topup_menu")],
        [InlineKeyboardButton(text="🛍 В магазин", callback_data="back")],
    ])


@dp.message(F.text == "💰 Мой баланс")
async def my_balance_msg(m: Message):
    await m.answer(balance_text(m.from_user.id), reply_markup=balance_kb())


@dp.callback_query(F.data == "bal")
async def my_balance_cb(c: CallbackQuery):
    await c.message.answer(balance_text(c.from_user.id), reply_markup=balance_kb())
    await c.answer()


@dp.callback_query(F.data == "topup_menu")
async def topup_menu(c: CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"+{a} ⭐", callback_data=f"topup:{a}")]
        for a in TOPUP_AMOUNTS
    ])
    await c.message.answer("На сколько пополнить баланс?", reply_markup=kb)
    await c.answer()


@dp.callback_query(F.data.startswith("topup:"))
async def topup(c: CallbackQuery, bot: Bot):
    a = int(c.data.split(":")[1])
    if a not in TOPUP_AMOUNTS:
        await c.answer()
        return
    await bot.send_invoice(
        chat_id=c.from_user.id,
        title="Пополнение баланса",
        description=f"+{a} ⭐ на ваш баланс в боте",
        payload=f"topup:{a}",
        currency="XTR",
        prices=[LabeledPrice(label="Пополнение", amount=a)],
    )
    await c.answer()


# ---------- покупка ----------
@dp.callback_query(F.data.startswith("v:"))
async def choose_video(c: CallbackQuery):
    n = int(c.data.split(":")[1])
    v = get_video(n)
    bal = get_bal(c.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"💳 Оплатить {v['price']} ⭐", callback_data=f"pay:{n}")],
        [InlineKeyboardButton(text=f"💰 С баланса (у вас {bal} ⭐)", callback_data=f"bpay:{n}")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="back")],
    ])
    await c.message.answer(
        f"Вы выбрали: {v['title']}\nОплатите выбранное видео, с вас {v['price']} ⭐",
        reply_markup=kb,
    )
    await c.answer()


@dp.callback_query(F.data == "back")
async def back(c: CallbackQuery):
    await c.message.answer(WELCOME, reply_markup=shop_kb(c.from_user.id))
    await c.answer()


@dp.callback_query(F.data.startswith("pay:"))
async def pay(c: CallbackQuery, bot: Bot):
    n = int(c.data.split(":")[1])
    d = load()
    v = get_video(n, d)
    if not get_media(d, n):
        await c.answer("Это видео пока недоступно", show_alert=True)
        return
    await bot.send_invoice(
        chat_id=c.from_user.id,
        title=v["title"],
        description=f"Оплата: {v['title']}",
        payload=f"video:{n}",
        currency="XTR",
        prices=[LabeledPrice(label=v["title"], amount=v["price"])],
    )
    await c.answer()


@dp.callback_query(F.data.startswith("bpay:"))
async def pay_from_balance(c: CallbackQuery, bot: Bot):
    n = int(c.data.split(":")[1])
    uid = c.from_user.id
    d = load()
    v = get_video(n, d)
    media = get_media(d, n)
    if not media:
        await c.answer("Это видео пока недоступно", show_alert=True)
        return
    bal = int(d["balances"].get(str(uid), 0))
    if bal < v["price"]:
        await c.answer(f"Не хватает звёзд: у вас {bal} ⭐, нужно {v['price']} ⭐. Пополните баланс.",
                       show_alert=True)
        return
    d["balances"][str(uid)] = bal - v["price"]
    d["sales"] += 1
    save(d)
    await c.answer()
    await c.message.answer(f"Успешно! Вот ваше видео\nОстаток на балансе: {bal - v['price']} ⭐")
    await send_all(bot, c.message.chat.id, n, media)


@dp.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    await q.answer(ok=True)


@dp.message(F.successful_payment)
async def paid(m: Message, bot: Bot):
    sp = m.successful_payment
    kind, val = sp.invoice_payload.split(":")
    val = int(val)
    uid = m.from_user.id

    # пополнение баланса
    if kind == "topup":
        d = load()
        d["stars"] += sp.total_amount
        d["balances"][str(uid)] = int(d["balances"].get(str(uid), 0)) + val
        save(d)
        await m.answer(f"✅ Баланс пополнен на {val} ⭐\n💰 Сейчас на балансе: {d['balances'][str(uid)]} ⭐",
                       reply_markup=balance_kb())
        return

    # покупка видео напрямую звёздами
    n = val
    d = load()
    d["sales"] += 1
    d["stars"] += sp.total_amount
    save(d)

    media = get_media(d, n)
    if not media:
        try:
            await bot.refund_star_payment(
                user_id=uid,
                telegram_payment_charge_id=sp.telegram_payment_charge_id,
            )
            await m.answer("Не удалось выдать видео, звёзды возвращены. Попробуйте позже.")
        except Exception:
            await m.answer("Не удалось выдать видео. Напишите владельцу.")
        try:
            await bot.send_message(OWNER_ID, f"⚠️ Видео {n} не загружено — покупка не выдана.")
        except Exception:
            pass
        return

    await m.answer("Успешно! Вот ваше видео")
    await send_all(bot, m.chat.id, n, media)


# ---------- загрузка видео (можно несколько в один набор) ----------
MAX_PER_SET = 20
ALBUM_N: dict = {}       # media_group_id -> номер набора
ALBUM_ADDED: dict = {}   # media_group_id -> сколько добавлено
ALBUM_TASKS: dict = {}


async def _album_done(m: Message, gid: str, n: int):
    await asyncio.sleep(1.5)
    added = ALBUM_ADDED.pop(gid, 0)
    ALBUM_N.pop(gid, None)
    ALBUM_TASKS.pop(gid, None)
    total = len(get_media(load(), n))
    await m.answer(f"✅ Набор {n}: добавлено {added}, всего видео в наборе: {total}")


def add_media(d: dict, n: int, file_id: str, unique_id: str, kind: str) -> str:
    items = d["file_ids"].setdefault(str(n), [])
    if any(x.get("u") and x.get("u") == unique_id for x in items):
        return "dup"
    if len(items) >= MAX_PER_SET:
        return "full"
    items.append({"id": file_id, "u": unique_id, "kind": kind})
    return "ok"


@dp.message(F.video | F.document)
async def upload_video(m: Message):
    if not is_staff(m.from_user.id):
        return
    if m.video:
        obj, kind = m.video, "video"
    elif m.document and (m.document.mime_type or "").startswith("video/"):
        obj, kind = m.document, "document"
    else:
        return
    gid = m.media_group_id
    cap = (m.caption or "").strip()
    if cap.isdigit() and int(cap) in VIDEOS:
        n = int(cap)
    elif gid and gid in ALBUM_N:
        n = ALBUM_N[gid]
    else:
        await m.answer("Подпиши видео цифрой от 1 до 7 (например: 3). "
                       "Если шлёшь сразу несколько, подпись пиши на первом видео.")
        return
    d = load()
    res = add_media(d, n, obj.file_id, obj.file_unique_id, kind)
    save(d)
    if gid:  # несколько видео сразу: один общий ответ
        ALBUM_N[gid] = n
        if res == "ok":
            ALBUM_ADDED[gid] = ALBUM_ADDED.get(gid, 0) + 1
        old = ALBUM_TASKS.get(gid)
        if old:
            old.cancel()
        ALBUM_TASKS[gid] = asyncio.create_task(_album_done(m, gid, n))
        return
    if res == "dup":
        await m.answer(f"Это видео уже есть в наборе {n}.")
    elif res == "full":
        await m.answer(f"В наборе {n} уже максимум ({MAX_PER_SET}) видео.")
    else:
        await m.answer(f"✅ Добавлено в набор {n}. Всего видео в наборе: {len(get_media(d, n))}")


@dp.message(F.text == "🎞 Видео")
async def videos_status(m: Message):
    if not is_staff(m.from_user.id):
        return
    d = load()
    lines, rows = [], []
    for n in VIDEOS:
        v, k = get_video(n, d), len(get_media(d, n))
        lines.append(f"{n}: {v['title']} — {v['price']} ⭐ — " + (f"✅ {k} шт." if k else "❌ нет файла"))
        if k:
            rows.append([InlineKeyboardButton(text=f"🗑 Очистить набор {n} ({k})", callback_data=f"clr:{n}")])
    await m.answer(
        "Видео в магазине:\n" + "\n".join(lines) +
        "\n\nПокупатель получает ВСЕ видео набора."
        "\nДобавить: отправь видео (можно несколько сразу) и в подписи на первом напиши цифру 1–7.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows) if rows else None,
    )


@dp.callback_query(F.data.startswith("clr:"))
async def clear_ask(c: CallbackQuery):
    if not is_staff(c.from_user.id):
        await c.answer("Нет доступа", show_alert=True)
        return
    n = int(c.data.split(":")[1])
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Да, удалить", callback_data=f"clry:{n}"),
        InlineKeyboardButton(text="Отмена", callback_data="clrn"),
    ]])
    await c.message.answer(f"Удалить все видео из набора {n}?", reply_markup=kb)
    await c.answer()


@dp.callback_query(F.data.startswith("clry:"))
async def clear_do(c: CallbackQuery):
    if not is_staff(c.from_user.id):
        await c.answer("Нет доступа", show_alert=True)
        return
    n = int(c.data.split(":")[1])
    d = load()
    d["file_ids"].pop(str(n), None)
    save(d)
    await c.message.answer(f"🗑 Набор {n} очищен. Загрузи новые видео с подписью {n}.")
    await c.answer()


@dp.callback_query(F.data == "clrn")
async def clear_cancel(c: CallbackQuery):
    await c.message.answer("Отменено.")
    await c.answer()


# ---------- редактор цен и названий (только владелец) ----------
def edit_list_kb() -> InlineKeyboardMarkup:
    d = load()
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"{n}: {get_video(n, d)['title']} — {get_video(n, d)['price']} ⭐",
                              callback_data=f"ed:{n}")]
        for n in VIDEOS
    ])


@dp.message(F.text == "⚙️ Цены и названия")
async def edit_menu(m: Message):
    if not is_owner(m.from_user.id):
        return
    await m.answer("Выбери видео, которое хочешь изменить:", reply_markup=edit_list_kb())


@dp.callback_query(F.data == "ed_list")
async def edit_list(c: CallbackQuery):
    if not is_owner(c.from_user.id):
        await c.answer("Нет доступа", show_alert=True)
        return
    await c.message.answer("Выбери видео, которое хочешь изменить:", reply_markup=edit_list_kb())
    await c.answer()


@dp.callback_query(F.data.startswith("ed:"))
async def edit_pick(c: CallbackQuery):
    if not is_owner(c.from_user.id):
        await c.answer("Нет доступа", show_alert=True)
        return
    n = int(c.data.split(":")[1])
    v = get_video(n)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Название", callback_data=f"edt:{n}:title"),
         InlineKeyboardButton(text="💲 Цена", callback_data=f"edt:{n}:price")],
        [InlineKeyboardButton(text="⬅️ К списку", callback_data="ed_list")],
    ])
    await c.message.answer(f"Видео {n}: «{v['title']}» — {v['price']} ⭐", reply_markup=kb)
    await c.answer()


@dp.callback_query(F.data.startswith("edt:"))
async def edit_field(c: CallbackQuery, state: FSMContext):
    if not is_owner(c.from_user.id):
        await c.answer("Нет доступа", show_alert=True)
        return
    _, n, field = c.data.split(":")
    await state.set_state(EditVideo.waiting)
    await state.update_data(n=int(n), field=field)
    if field == "title":
        prompt = "Отправь новое название (до 32 символов)."
    else:
        prompt = "Отправь новую цену числом (в звёздах, от 1 до 10000)."
    await c.message.answer(prompt + "\nОтмена — /start")
    await c.answer()


@dp.message(EditVideo.waiting)
async def edit_value(m: Message, state: FSMContext):
    if not is_owner(m.from_user.id):
        return
    data = await state.get_data()
    n, field = data["n"], data["field"]
    txt = (m.text or "").strip()
    if field == "price":
        if not txt.isdigit() or not (1 <= int(txt) <= 10000):
            await m.answer("Нужно число от 1 до 10000. Попробуй ещё раз или /start для отмены.")
            return
        val = int(txt)
    else:
        if not txt or len(txt) > 32:
            await m.answer("Название — от 1 до 32 символов. Попробуй ещё раз или /start для отмены.")
            return
        val = txt
    d = load()
    d["videos"].setdefault(str(n), {})[field] = val
    save(d)
    await state.clear()
    v = get_video(n)
    await m.answer(f"✅ Готово: видео {n} — «{v['title']}», {v['price']} ⭐", reply_markup=edit_list_kb())


# ---------- меню владельца/админов ----------
@dp.message(F.text == "🏦 Баланс бота")
async def bot_balance(m: Message, bot: Bot):
    if not is_staff(m.from_user.id):
        return
    d = load()
    try:
        amount = (await bot.get_my_star_balance()).amount
        text = f"🏦 Баланс бота: {amount} ⭐"
    except Exception:
        text = f"🏦 Получено звёзд (по учёту бота): {d['stars']} ⭐"
    held = sum(int(x) for x in d["balances"].values())
    await m.answer(f"{text}\n🛒 Продаж: {d['sales']}\n👥 На личных балансах пользователей: {held} ⭐")


@dp.message(F.text == "🎁 Вывести подарком")
async def withdraw(m: Message, bot: Bot):
    if not can_withdraw(m.from_user.id):
        return
    try:
        gifts = (await bot.get_available_gifts()).gifts
    except Exception as e:
        await m.answer(f"Не удалось получить список подарков: {e}")
        return
    gifts = sorted(gifts, key=lambda g: g.star_count)[:12]
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"{(g.sticker.emoji if g.sticker else None) or '🎁'} {g.star_count} ⭐",
            callback_data=f"gift:{g.id}")]
        for g in gifts
    ])
    await m.answer("Выбери подарок (сначала самые дешёвые):", reply_markup=kb)


@dp.callback_query(F.data.startswith("gift:"))
async def send_gift(c: CallbackQuery, bot: Bot):
    if not can_withdraw(c.from_user.id):
        await c.answer("Нет доступа", show_alert=True)
        return
    gift_id = c.data.split(":", 1)[1]
    try:
        await bot.send_gift(user_id=c.from_user.id, gift_id=gift_id)
        await c.message.answer("✅ Подарок отправлен тебе!")
    except Exception as e:
        await c.message.answer(f"❌ Не получилось отправить подарок (возможно, не хватает звёзд на балансе):\n{e}")
    await c.answer()


@dp.message(F.text == "➕ Добавить админа")
async def add_admin_start(m: Message, state: FSMContext):
    if not is_owner(m.from_user.id):
        return
    await state.set_state(AddAdmin.waiting_id)
    await m.answer("Отправь Telegram ID нового админа (числом). Для отмены — /start")


@dp.message(AddAdmin.waiting_id)
async def add_admin_id(m: Message, state: FSMContext):
    if not is_owner(m.from_user.id):
        return
    txt = (m.text or "").strip()
    if not txt.isdigit():
        await m.answer("Нужен числовой ID. Попробуй ещё раз или /start для отмены.")
        return
    uid = int(txt)
    d = load()
    if uid == OWNER_ID or uid in d["admins"]:
        await m.answer("Он уже есть в списке.")
    else:
        d["admins"].append(uid)
        save(d)
        await m.answer(f"✅ Админ {uid} добавлен.")
    await state.clear()


async def main():
    logging.basicConfig(level=logging.WARNING)
    token = get_token()
    if not token:
        raise SystemExit("BOT_TOKEN не задан: добавь переменную BOT_TOKEN на хостинге (Startup/Environment) или файл .env со строкой BOT_TOKEN=...")
    bot = Bot(token)
    await bot.delete_webhook(drop_pending_updates=True)
    print("Bot is running...", flush=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
