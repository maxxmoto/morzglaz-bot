#!/usr/bin/env python3
"""
🏡 Бот бронирования базы отдыха «Морской Глаз»
Telegram Bot + Админ-панель
"""

import os
import sqlite3
import logging
from datetime import datetime, timedelta, date
from typing import Optional

from telegram import (
    InlineKeyboardButton, InlineKeyboardMarkup, Update,
    InputMediaPhoto, ReplyKeyboardMarkup, ReplyKeyboardRemove
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, ConversationHandler,
    CallbackContext
)

# ============================================================
# КОНФИГУРАЦИЯ
# ============================================================
BOT_TOKEN = os.getenv("MORZGLAZ_BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
ADMIN_USER_IDS = [int(x) for x in os.getenv("MORZGLAZ_ADMIN_IDS", "123456789").split(",")]

DB_PATH = "morzglaz.db"

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ============================================================
# СОСТОЯНИЯ (FSM)
# ============================================================
# Пользователь
(SELECT_HOUSE, SELECT_CHECKIN, CONFIRM_CHECKIN, SELECT_CHECKOUT,
 CONFIRM_CHECKOUT, ENTER_NAME, ENTER_PHONE, ENTER_EMAIL,
 REVIEW_BOOKING) = range(9)

# Админ
ADMIN_SELECT_HOUSE, ADMIN_ADD_HOUSE_NAME, ADMIN_ADD_HOUSE_SUB = range(9, 12)
ADMIN_ADD_HOUSE_DESC, ADMIN_ADD_HOUSE_PRICE, ADMIN_ADD_HOUSE_GUESTS = range(12, 15)
ADMIN_ADD_HOUSE_BEDS, ADMIN_ADD_HOUSE_BATHS, ADMIN_ADD_HOUSE_TAGS = range(15, 18)
ADMIN_ADD_HOUSE_HOST, ADMIN_EDIT_HOUSE_FIELD = range(18, 20)
ADMIN_PRICE_MONTH, ADMIN_PRICE_DAY = range(20, 22)
ADMIN_DELETE_CONFIRM = range(22)

MONTH_NAMES = ['Январь','Февраль','Март','Апрель','Май','Июнь',
               'Июль','Август','Сентябрь','Октябрь','Ноябрь','Декабрь']
SHORT_MONTHS = ['Янв','Фев','Мар','Апр','Май','Июн','Июл','Авг','Сен','Окт','Ноя','Дек']

# ============================================================
# БАЗА ДАННЫХ
# ============================================================
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS houses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            sub TEXT DEFAULT '',
            description TEXT DEFAULT '',
            photo_url TEXT DEFAULT '',
            price INTEGER NOT NULL DEFAULT 5000,
            guests INTEGER DEFAULT 4,
            beds INTEGER DEFAULT 2,
            baths INTEGER DEFAULT 1,
            host TEXT DEFAULT 'Админ',
            tags TEXT DEFAULT '',
            rating REAL DEFAULT 4.8,
            reviews INTEGER DEFAULT 0,
            active INTEGER DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS prices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            house_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            price INTEGER NOT NULL,
            UNIQUE(house_id, date)
        );

        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            house_id INTEGER NOT NULL,
            house_name TEXT NOT NULL,
            guest_name TEXT NOT NULL,
            guest_phone TEXT NOT NULL,
            guest_email TEXT DEFAULT '',
            guest_count INTEGER DEFAULT 2,
            checkin TEXT NOT NULL,
            checkout TEXT NOT NULL,
            nights INTEGER NOT NULL,
            total_price INTEGER NOT NULL,
            status TEXT DEFAULT 'pending',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            user_id INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
    """)

    # Дефолтные дома если база пустая
    count = conn.execute("SELECT COUNT(*) FROM houses").fetchone()[0]
    if count == 0:
        defaults = [
            ('Дом «Озёрный»', 'Уютный дом с видом на озеро', 'Просторный двухэтажный дом с панорамными окнами на озеро. Первый этаж — гостиная с камином и полностью оборудованная кухня. Второй этаж — две уютные спальни.', 'https://images.unsplash.com/photo-1499793983394-e58fc2fbc5e1?w=800', 5000, 4, 2, 1, 'Алексей', 'Озеро,Баня,Семья', 4.9, 47),
            ('Дом «Лесной»', 'Скандинавский коттедж в лесу', 'Минималистичный коттедж в скандинавском стиле с большой террасой. Идеален для романтического getaway.', 'https://images.unsplash.com/photo-1510798831971-661eb04b3739?w=800', 4500, 3, 1, 1, 'Мария', 'Лес,Терраса', 4.8, 32),
            ('Дом «Горный»', 'Премиум шале с камином', 'Роскошное шале из натурального дерева с тремя спальнями. Панорамные окна, настоящий камин и джакузи на террасе.', 'https://images.unsplash.com/photo-1587061949409-02df41d5e562?w=800', 7000, 6, 3, 2, 'Дмитрий', 'Премиум,Баня,Семья,Джакузи', 5.0, 28),
            ('Дом «Сосновый»', 'A-frame дом у воды', 'Стильный A-frame дом с огромными панорамными окнами. Второй свет в гостиной создаёт ощущение простора.', 'https://images.unsplash.com/photo-1588880331179-bc9b93a8cb5e?w=800', 5500, 4, 2, 1, 'Елена', 'Озеро,Лес,Премиум', 4.9, 35),
            ('Дом «Прибрежный»', 'Двухэтажный дом с террасой', 'Просторный двухэтажный дом с огромной террасой и видом на озеро. Барбекю-зона, баня.', 'https://images.unsplash.com/photo-1518780664697-55e3ad937233?w=800', 6000, 5, 2, 2, 'Олег', 'Озеро,Баня,Семья,Премиум', 4.8, 41),
        ]
        for d in defaults:
            conn.execute("""
                INSERT INTO houses (name,sub,description,photo_url,price,guests,beds,baths,host,tags,rating,reviews)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """, d)

    # Инициализируем цены если пусто
    houses = conn.execute("SELECT id, price FROM houses").fetchall()
    today = date.today()
    for h in houses:
        for delta in range(0, 365):
            d = today + timedelta(days=delta)
            dk = d.strftime('%Y-%m-%d')
            dow = d.weekday()
            # Выходные +20%
            price = h[1] * 1.2 if dow >= 5 else h[1]
            conn.execute("INSERT OR IGNORE INTO prices (house_id, date, price) VALUES (?,?,?)",
                        (h[0], dk, int(price)))

    conn.commit()
    conn.close()

# ============================================================
# ХЕЛПЕРЫ
# ============================================================
def is_admin(user_id):
    return user_id in ADMIN_USER_IDS

def get_house(hid):
    conn = get_db()
    r = conn.execute("SELECT * FROM houses WHERE id=?", (hid,)).fetchone()
    conn.close()
    return r

def get_price(hid, dk):
    conn = get_db()
    r = conn.execute("SELECT price FROM prices WHERE house_id=? AND date=?", (hid, dk)).fetchone()
    conn.close()
    if r:
        return r[0]
    h = get_house(hid)
    return h[5] if h else 5000

def set_price(hid, dk, price):
    conn = get_db()
    conn.execute("INSERT INTO prices (house_id, date, price) VALUES (?,?,?) ON CONFLICT(house_id, date) DO UPDATE SET price=?",
                 (hid, dk, price, price))
    conn.commit()
    conn.close()

def is_booked(hid, dk):
    conn = get_db()
    r = conn.execute("""
        SELECT 1 FROM bookings
        WHERE house_id=? AND date(date) <= date(?) AND date(checkout) > date(?)
        AND status='confirmed'
    """, (hid, dk, dk)).fetchone()
    conn.close()
    return r is not None

def calc_total(hid, checkin, checkout):
    d1 = datetime.strptime(checkin, '%Y-%m-%d')
    d2 = datetime.strptime(checkout, '%Y-%m-%d')
    total = 0
    d = d1
    while d < d2:
        total += get_price(hid, d.strftime('%Y-%m-%d'))
        d += timedelta(days=1)
    return total, (d2 - d1).days

def fmt_price(p):
    return f"{p:,}".replace(',', ' ') + ' ₽'

def fmt_date(dk):
    d = datetime.strptime(dk, '%Y-%m-%d')
    return f"{d.day} {SHORT_MONTHS[d.month-1]} {d.year}"

# ============================================================
# КАЛЕНДАРЬ (INLINE KEYBOARD)
# ============================================================
def build_calendar(hid, month, year, mode='checkin', selected=None, blocked=None):
    """
    mode: 'checkin' | 'checkout'
    selected: дата для подсветки
    blocked: dict {date: 'booked'|'past'}
    """
    keyboard = []
    today = date.today()
    first = date(year, month, 1)
    last_day = (first.replace(month=month % 12 + 1, day=1) - timedelta(days=1)).day
    start_wd = (first.weekday())  # 0=Mon

    # Навигация
    nav = []
    pm = month - 1 if month > 1 else 12
    py = year if month > 1 else year - 1
    nm = month + 1 if month < 12 else 1
    ny = year if month < 12 else year + 1

    nav.append(InlineKeyboardButton(f"◀️ {SHORT_MONTHS[pm-1]}", callback_data=f"cal_pm|{hid}|{py}|{pm}|{mode}|{selected or ''}"))
    nav.append(InlineKeyboardButton(f"{MONTH_NAMES[month-1]} {year}", callback_data="noop"))
    nav.append(InlineKeyboardButton(f"{SHORT_MONTHS[nm-1]} ▶️", callback_data=f"cal_nm|{hid}|{ny}|{nm}|{mode}|{selected or ''}"))
    keyboard.append(nav)

    # Дни недели
    keyboard.append([InlineKeyboardButton(d, callback_data="noop") for d in ['Пн','Вт','Ср','Чт','Пт','Сб','Вс']])

    # Недели
    row = []
    for _ in range(start_wd):
        row.append(InlineKeyboardButton(" ", callback_data="noop"))

    for day in range(1, last_day + 1):
        dk = f"{year}-{month:02d}-{day:02d}"
        d_obj = date(year, month, day)
        is_past = d_obj < today
        is_bkd = is_booked(hid, dk) if not is_past else False
        is_sel = (selected == dk)

        if is_past:
            label = f"✖️{day}"
            cb = f"cal_past|{dk}"
        elif is_bkd:
            label = f"🔴{day}"
            cb = f"cal_booked|{dk}"
        elif is_sel:
            label = f"✅{day}"
            cb = f"cal_sel|{hid}|{dk}|{mode}"
        else:
            label = f" {day}"
            cb = f"cal_sel|{hid}|{dk}|{mode}"

        row.append(InlineKeyboardButton(label, callback_data=cb))

        if len(row) == 7:
            keyboard.append(row)
            row = []

    if row:
        while len(row) < 7:
            row.append(InlineKeyboardButton(" ", callback_data="noop"))
        keyboard.append(row)

    # Кнопка подтверждения если есть selected
    if selected:
        if mode == 'checkin':
            keyboard.append([InlineKeyboardButton(
                f"✅ Подтвердить заезд: {fmt_date(selected)}",
                callback_data=f"confirm_in|{hid}|{selected}"
            )])
        else:
            keyboard.append([InlineKeyboardButton(
                f"✅ Подтвердить выезд: {fmt_date(selected)}",
                callback_data=f"confirm_out|{hid}|{selected}"
            )])

    return InlineKeyboardMarkup(keyboard)

# ============================================================
# /start — ВЫБОР ДОМА
# ============================================================
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    # Регистрируем пользователя
    conn = get_db()
    conn.execute("INSERT OR IGNORE INTO users (id, username, first_name, last_name) VALUES (?,?,?,?)",
                 (user.id, user.username, user.first_name, user.last_name))
    conn.commit()
    conn.close()

    conn = get_db()
    houses = conn.execute("SELECT * FROM houses WHERE active=1").fetchall()
    conn.close()

    text = (
        f"👋 Добро пожаловать, {user.first_name or 'гость'}!\n\n"
        f"🏡 **База отдыха «Морской Глаз»**\n"
        f"📍 Сотнур, Республика Марий Эл\n\n"
        f"Выберите дом для бронирования:"
    )

    keyboard = []
    for h in houses:
        price = get_price(h[0], date.today().strftime('%Y-%m-%d'))
        keyboard.append([InlineKeyboardButton(
            f"🏠 {h[1]} — {fmt_price(price)}/ночь  ⭐{h[11]}",
            callback_data=f"house_{h[0]}"
        )])

    keyboard.append([InlineKeyboardButton("📞 Связаться с нами", url="https://t.me/+79271234567")])
    if is_admin(user.id):
        keyboard.append([InlineKeyboardButton("🔒 Админ-панель", callback_data="admin_main")])

    await update.message.reply_text(
        text, parse_mode='Markdown',
        reply_markup=InlineKeyboardMarkup(keyboard),
        disable_web_page_preview=True
    )
    return SELECT_HOUSE

async def house_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    hid = int(query.data.split('_')[1])
    context.user_data['house_id'] = hid

    conn = get_db()
    h = conn.execute("SELECT * FROM houses WHERE id=?", (hid,)).fetchone()
    conn.close()

    if not h:
        await query.edit_message_text("Дом не найден.")
        return SELECT_HOUSE

    today = date.today().strftime('%Y-%m-%d')
    price = get_price(hid, today)

    text = (
        f"🏠 **{h[1]}**\n"
        f"_{h[2]}_\n\n"
        f"{'⭐️' * int(h[11])} {h[11]} ({h[12]} отзывов)\n"
        f"👤 Суперхост: {h[8]}\n\n"
        f"👥 {h[5]} гостей  🛏️ {h[6]} спальни  🚿 {h[7]} ванных\n\n"
        f"💰 От **{fmt_price(price)}** / ночь\n\n"
        f"📋 {h[3]}\n\n"
        f"🏷️ Теги: {h[9]}\n\n"
        f"📍 Сотнур, озеро Морской Глаз"
    )

    keyboard = [
        [InlineKeyboardButton("📅 Забронировать", callback_data=f"book_start|{hid}")],
        [InlineKeyboardButton("← Назад к домам", callback_data="back_to_houses")]
    ]

    if h[4]:
        try:
            await query.edit_message_caption(
                caption=text, parse_mode='Markdown',
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
        except:
            await query.edit_message_text(text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        await query.edit_message_text(text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(keyboard))

    return SELECT_HOUSE

# ============================================================
# ПРОЦЕСС БРОНИРОВАНИЯ
# ============================================================
async def booking_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    hid = int(query.data.split('|')[1])
    context.user_data['house_id'] = hid

    now = date.today()
    markup = build_calendar(hid, now.month, now.year, mode='checkin')

    await query.edit_message_text(
        f"📅 Выберите **дату заезда**:\n\n"
        f"🏠 {get_house(hid)[1]}\n"
        f"✅ — выбрать  🔴 — занято  ✖️ — прошедшая дата\n"
        f"Используйте ◀️ ▶️ для навигации по месяцам",
        parse_mode='Markdown', reply_markup=markup
    )
    return SELECT_CHECKIN

async def cal_select(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка клика по дате в календаре"""
    query = update.callback_query
    data = query.data.split('|')
    action = data[0]

    # Навигация по месяцам
    if action in ('cal_pm', 'cal_nm'):
        hid = int(data[1])
        year = int(data[2])
        month = int(data[3])
        mode = data[4]
        selected = data[5] if len(data) > 5 else None

        markup = build_calendar(hid, month, year, mode, selected)
        mode_text = "заезда" if mode == 'checkin' else "выезда"
        await query.edit_message_text(
            f"📅 Выберите **дату {mode_text}**:\n\n"
            f"{'✅' if selected else ''}{'Дата заезда: ' + fmt_date(selected) if selected else '🏠 ' + get_house(hid)[1]}",
            parse_mode='Markdown', reply_markup=markup
        )
        return SELECT_CHECKIN if mode == 'checkin' else SELECT_CHECKOUT

    # Выбор даты
    if action == 'cal_sel':
        hid = int(data[1])
        dk = data[2]
        mode = data[3]

        # Перерисовать календарь с выбранной датой
        d_obj = datetime.strptime(dk, '%Y-%m-%d')
        markup = build_calendar(hid, d_obj.month, d_obj.year, mode, selected=dk)

        mode_text = "заезда" if mode == 'checkin' else "выезда"
        await query.edit_message_text(
            f"📅 Вы выбрал{'' if mode=='checkin' else 'и'} **{fmt_date(dk)}** для {mode_text}.\n\n"
            f"Нажмите кнопку ✅ внизу для подтверждения,\n"
            f"или выберите другую дату.",
            parse_mode='Markdown', reply_markup=markup
        )
        return SELECT_CHECKIN if mode == 'checkin' else SELECT_CHECKOUT

    if action == 'cal_past':
        await query.answer("Эта дата уже прошла!", show_alert=True)
        return SELECT_CHECKIN if context.user_data.get('sel_mode','checkin')=='checkin' else SELECT_CHECKOUT

    if action == 'cal_booked':
        await query.answer("Эта дата уже забронирована!", show_alert=True)
        return SELECT_CHECKIN if context.user_data.get('sel_mode','checkin')=='checkin' else SELECT_CHECKOUT

    return ConversationHandler.END

async def confirm_checkin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    hid = int(query.data.split('|')[1])
    checkin = query.data.split('|')[2]
    context.user_data['checkin'] = checkin

    d_obj = datetime.strptime(checkin, '%Y-%m-%d')
    markup = build_calendar(hid, d_obj.month, d_obj.year, mode='checkout', selected=checkin)

    await query.edit_message_text(
        f"✅ Заезд: **{fmt_date(checkin)}**\n\n"
        f"Теперь выберите **дату выезда**:\n"
        f"📅 Дата не может быть раньше заезда",
        parse_mode='Markdown', reply_markup=markup
    )
    context.user_data['sel_mode'] = 'checkout'
    return SELECT_CHECKOUT

async def confirm_checkout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    hid = int(query.data.split('|')[1])
    checkout = query.data.split('|')[2]
    checkin = context.user_data.get('checkin')

    if checkout <= checkin:
        await query.answer("Выезд должен быть позже заезда!", show_alert=True)
        return SELECT_CHECKOUT

    context.user_data['checkout'] = checkout
    total, nights = calc_total(hid, checkin, checkout)
    context.user_data['total'] = total
    context.user_data['nights'] = nights

    h = get_house(hid)
    text = (
        f"📋 **Проверьте данные бронирования:**\n\n"
        f"🏠 Дом: {h[1]}\n"
        f"📅 Заезд: {fmt_date(checkin)}\n"
        f"📅 Выезд: {fmt_date(checkout)}\n"
        f"🌙 Ночей: {nights}\n"
        f"💰 Итого: **{fmt_price(total)}**\n\n"
        f"Введите ваше **имя и фамилию**:"
    )

    await query.edit_message_text(text, parse_mode='Markdown')
    return ENTER_NAME

async def enter_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['guest_name'] = update.message.text.strip()
    await update.message.reply_text("📱 Введите ваш **номер телефона**:")
    return ENTER_PHONE

async def enter_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['guest_phone'] = update.message.text.strip()
    await update.message.reply_text("📧 Введите ваш **email** (или отправьте «-» для пропуска):")
    return ENTER_EMAIL

async def enter_email(update: Update, context: ContextTypes.DEFAULT_TYPE):
    email = update.message.text.strip()
    context.user_data['guest_email'] = email if email != '-' else ''

    hid = context.user_data['house_id']
    checkin = context.user_data['checkin']
    checkout = context.user_data['checkout']
    total = context.user_data['total']
    nights = context.user_data['nights']
    h = get_house(hid)

    keyboard = [
        [InlineKeyboardButton("✅ Подтвердить бронирование", callback_data="booking_confirm")],
        [InlineKeyboardButton("❌ Отменить", callback_data="booking_cancel")]
    ]

    text = (
        f"📋 **Итоговое бронирование:**\n\n"
        f"🏠 {h[1]}\n"
        f"👤 {context.user_data['guest_name']}\n"
        f"📱 {context.user_data['guest_phone']}\n"
        f"📧 {context.user_data.get('guest_email', '-')}\n\n"
        f"📅 {fmt_date(checkin)} → {fmt_date(checkout)}\n"
        f"🌙 {nights} ночей\n"
        f"💰 **{fmt_price(total)}**\n\n"
        f"Всё верно? Нажмите ✅ для подтверждения."
    )

    await update.message.reply_text(text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(keyboard))
    return REVIEW_BOOKING

async def booking_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    hid = context.user_data['house_id']
    h = get_house(hid)

    booking_data = {
        'house_id': hid,
        'house_name': h[1],
        'guest_name': context.user_data['guest_name'],
        'guest_phone': context.user_data['guest_phone'],
        'guest_email': context.user_data.get('guest_email', ''),
        'guest_count': 2,
        'checkin': context.user_data['checkin'],
        'checkout': context.user_data['checkout'],
        'nights': context.user_data['nights'],
        'total_price': context.user_data['total'],
        'user_id': query.from_user.id
    }

    conn = get_db()
    cursor = conn.execute("""
        INSERT INTO bookings (house_id, house_name, guest_name, guest_phone, guest_email,
                              guest_count, checkin, checkout, nights, total_price, user_id)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
    """, (booking_data['house_id'], booking_data['house_name'], booking_data['guest_name'],
          booking_data['guest_phone'], booking_data['guest_email'], booking_data['guest_count'],
          booking_data['checkin'], booking_data['checkout'], booking_data['nights'],
          booking_data['total_price'], booking_data['user_id']))
    bid = cursor.lastrowid
    conn.commit()
    conn.close()

    # Уведомляем админов
    admin_text = (
        f"🔔 **Новая заявка на бронирование!**\n\n"
        f"📋 Заявка #{bid}\n"
        f"🏠 Дом: {h[1]}\n"
        f"👤 Гость: {booking_data['guest_name']}\n"
        f"📱 Телефон: {booking_data['guest_phone']}\n"
        f"📧 Email: {booking_data.get('guest_email', '-')}\n\n"
        f"📅 {fmt_date(booking_data['checkin'])} → {fmt_date(booking_data['checkout'])}\n"
        f"🌙 {booking_data['nights']} ночей\n"
        f"💰 {fmt_price(booking_data['total_price'])}\n\n"
        f"tg://user?id={query.from_user.id}"
    )

    keyboard = [
        [
            InlineKeyboardButton("✅ Подтвердить", callback_data=f"admin_confirm_{bid}"),
            InlineKeyboardButton("❌ Отклонить", callback_data=f"admin_reject_{bid}")
        ]
    ]

    for admin_id in ADMIN_USER_IDS:
        try:
            await context.bot.send_message(
                admin_id, admin_text, parse_mode='Markdown',
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
        except Exception as e:
            logger.error(f"Не удалось уведомить админа {admin_id}: {e}")

    text = (
        f"✅ **Бронирование отправлено!**\n\n"
        f"Заявка #{bid}\n"
        f"🏠 {h[1]}\n"
        f"📅 {fmt_date(booking_data['checkin'])} → {fmt_date(booking_data['checkout'])}\n"
        f"💰 {fmt_price(booking_data['total_price'])}\n\n"
        f"Мы рассмотрим вашу заявку и ответим в ближайшее время.\n"
        f"Вы получите уведомление о подтверждении."
    )

    await query.edit_message_text(text, parse_mode='Markdown')

    # Очистка
    context.user_data.clear()
    return ConversationHandler.END

async def booking_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("❌ Бронирование отменено.")
    context.user_data.clear()
    return ConversationHandler.END

# ============================================================
# АДМИН ПАНЕЛЬ
# ============================================================
async def admin_main(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query if update.callback_query else None
    uid = (query.from_user.id if query else update.effective_user.id)

    if not is_admin(uid):
        if query:
            await query.answer("Доступ запрещён!", show_alert=True)
        else:
            await update.message.reply_text("🔒 Доступ запрещён.")
        return

    conn = get_db()
    total_bookings = conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
    pending = conn.execute("SELECT COUNT(*) FROM bookings WHERE status='pending'").fetchone()[0]
    confirmed = conn.execute("SELECT COUNT(*) FROM bookings WHERE status='confirmed'").fetchone()[0]
    revenue = conn.execute("SELECT COALESCE(SUM(total_price),0) FROM bookings WHERE status='confirmed'").fetchone()[0]
    houses_count = conn.execute("SELECT COUNT(*) FROM houses WHERE active=1").fetchone()[0]
    conn.close()

    text = (
        f"🔒 **Админ-панель «Морской Глаз»**\n\n"
        f"📊 **Статистика:**\n"
        f"🏠 Активных домов: {houses_count}\n"
        f"📋 Всего заявок: {total_bookings}\n"
        f"⏳ Ожидают: {pending}\n"
        f"✅ Подтверждено: {confirmed}\n"
        f"💰 Выручка: {fmt_price(revenue)}\n\n"
        f"Выберите действие:"
    )

    keyboard = [
        [InlineKeyboardButton("📋 Заявки на бронь", callback_data="admin_bookings")],
        [InlineKeyboardButton("🏠 Управление домами", callback_data="admin_houses")],
        [InlineKeyboardButton("💰 Управление ценами", callback_data="admin_prices")],
        [InlineKeyboardButton("📈 Аналитика", callback_data="admin_analytics")],
    ]
    if query:
        await query.edit_message_text(text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        await update.message.reply_text(text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(keyboard))

async def admin_bookings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    conn = get_db()
    bookings = conn.execute("""
        SELECT * FROM bookings ORDER BY
            CASE status WHEN 'pending' THEN 0 WHEN 'confirmed' THEN 1 ELSE 2 END,
            created_at DESC
    """).fetchall()
    conn.close()

    if not bookings:
        await query.edit_message_text("📋 Заявок пока нет.")
        return

    keyboard = []
    for b in bookings:
        status_emoji = {'pending': '⏳', 'confirmed': '✅', 'rejected': '❌'}[b['status']]
        keyboard.append([InlineKeyboardButton(
            f"{status_emoji} #{b['id']} {b['house_name']} — {b['guest_name']} ({fmt_date(b['checkin'])})",
            callback_data=f"admin_booking_detail_{b['id']}"
        )])

    keyboard.append([InlineKeyboardButton("← Назад", callback_data="admin_main")])

    await query.edit_message_text("📋 **Заявки на бронирование:**", parse_mode='Markdown',
                                   reply_markup=InlineKeyboardMarkup(keyboard))

async def admin_booking_detail(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    bid = int(query.data.split('_')[-1])
    conn = get_db()
    b = conn.execute("SELECT * FROM bookings WHERE id=?", (bid,)).fetchone()
    conn.close()

    if not b:
        await query.edit_message_text("Заявка не найдена.")
        return

    status_emoji = {'pending': '⏳', 'confirmed': '✅', 'rejected': '❌'}[b['status']]

    text = (
        f"{status_emoji} **Заявка #{b['id']}**\n\n"
        f"🏠 Дом: {b['house_name']}\n"
        f"👤 Гость: {b['guest_name']}\n"
        f"📱 Телефон: {b['guest_phone']}\n"
        f"📧 Email: {b['guest_email'] or '-'}\n\n"
        f"📅 Заезд: {fmt_date(b['checkin'])}\n"
        f"📅 Выезд: {fmt_date(b['checkout'])}\n"
        f"🌙 Ночей: {b['nights']}\n"
        f"💰 Сумма: **{fmt_price(b['total_price'])}**\n\n"
        f"📊 Статус: {status_emoji} {b['status']}\n"
        f"🕐 Создана: {b['created_at']}"
    )

    kb = [[InlineKeyboardButton("← Назад к заявкам", callback_data="admin_bookings")]]
    if b['status'] == 'pending':
        kb.insert(0, [
            InlineKeyboardButton("✅ Подтвердить", callback_data=f"admin_confirm_{bid}"),
            InlineKeyboardButton("❌ Отклонить", callback_data=f"admin_reject_{bid}")
        ])

    await query.edit_message_text(text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(kb))

async def admin_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    bid = int(query.data.split('_')[-1])
    conn = get_db()
    conn.execute("UPDATE bookings SET status='confirmed' WHERE id=?", (bid,))
    conn.commit()
    conn.close()

    await query.edit_message_text(f"✅ Заявка #{bid} подтверждена! Даты теперь заняты.")

    # Уведомляем гостя
    conn = get_db()
    b = conn.execute("SELECT * FROM bookings WHERE id=?", (bid,)).fetchone()
    conn.close()
    if b and b['user_id']:
        try:
            await context.bot.send_message(
                b['user_id'],
                f"✅ **Ваша заявка #{bid} подтверждена!**\n\n"
                f"🏠 {b['house_name']}\n"
                f"📅 {fmt_date(b['checkin'])} → {fmt_date(b['checkout'])}\n\n"
                f"Ждём вас! 🎉",
                parse_mode='Markdown'
            )
        except:
            pass

async def admin_reject(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    bid = int(query.data.split('_')[-1])
    conn = get_db()
    conn.execute("UPDATE bookings SET status='rejected' WHERE id=?", (bid,))
    conn.commit()
    conn.close()

    await query.edit_message_text(f"❌ Заявка #{bid} отклонена.")

    conn = get_db()
    b = conn.execute("SELECT * FROM bookings WHERE id=?", (bid,)).fetchone()
    conn.close()
    if b and b['user_id']:
        try:
            await context.bot.send_message(
                b['user_id'],
                f"❌ К сожалению, ваша заявка #{bid} отклонена.\n"
                f"Попробуйте выбрать другие даты.",
            )
        except:
            pass

# ============================================================
# АДМИН: ДОМА
# ============================================================
async def admin_houses(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    conn = get_db()
    houses = conn.execute("SELECT * FROM houses").fetchall()
    conn.close()

    keyboard = []
    for h in houses:
        status = "🟢" if h[13] else "🔴"
        keyboard.append([InlineKeyboardButton(
            f"{status} {h[1]} — {fmt_price(h[5])}/ночь",
            callback_data=f"admin_house_{h[0]}"
        )])
    keyboard.append([InlineKeyboardButton("➕ Добавить дом", callback_data="admin_add_house")])
    keyboard.append([InlineKeyboardButton("← Назад", callback_data="admin_main")])

    await query.edit_message_text("🏠 **Управление домами:**", parse_mode='Markdown',
                                   reply_markup=InlineKeyboardMarkup(keyboard))

async def admin_house_detail(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    hid = int(query.data.split('_')[-1])
    h = get_house(hid)
    if not h:
        await query.edit_message_text("Дом не найден.")
        return

    text = (
        f"🏠 **{h[1]}**\n"
        f"_{h[2]}_\n\n"
        f"💰 Цена: {fmt_price(h[5])}/ночь\n"
        f"👥 {h[5]} гостей | 🛏️ {h[6]} спальни | 🚿 {h[7]} ванных\n"
        f"👤 Хост: {h[8]}\n"
        f"🏷️ Теги: {h[9]}\n"
        f"⭐️ Рейтинг: {h[10]} ({h[11]} отзывов)\n"
        f"{'✅ Активен' if h[13] else '❌ Неактивен'}\n\n"
        f"📋 {h[3]}"
    )

    kb = [
        [InlineKeyboardButton("✏️ Редактировать", callback_data=f"admin_edit_{hid}")],
        [InlineKeyboardButton("🔴 Деактивировать" if h[13] else "🟢 Активировать",
                              callback_data=f"admin_toggle_{hid}")],
        [InlineKeyboardButton("🗑 Удалить", callback_data=f"admin_delete_{hid}")],
        [InlineKeyboardButton("← Назад", callback_data="admin_houses")]
    ]

    await query.edit_message_text(text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(kb))

async def admin_toggle_house(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    hid = int(query.data.split('_')[-1])
    conn = get_db()
    conn.execute("UPDATE houses SET active = 1 - active WHERE id=?", (hid,))
    conn.commit()
    conn.close()

    await admin_house_detail(update, context)

async def admin_delete_house(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    hid = int(query.data.split('_')[-1])
    h = get_house(hid)

    kb = [
        [InlineKeyboardButton("🗑 Да, удалить", callback_data=f"admin_delete_confirm_{hid}")],
        [InlineKeyboardButton("← Отмена", callback_data=f"admin_house_{hid}")]
    ]

    await query.edit_message_text(
        f"⚠️ Вы уверены что хотите удалить **{h[1]}**?\n"
        f"Это действие нельзя отменить.",
        parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(kb)
    )

async def admin_delete_confirmed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    hid = int(query.data.split('_')[-1])
    h = get_house(hid)
    conn = get_db()
    conn.execute("DELETE FROM houses WHERE id=?", (hid,))
    conn.execute("DELETE FROM prices WHERE house_id=?", (hid,))
    conn.commit()
    conn.close()

    await query.edit_message_text(f"🗑 Дом **{h[1]}** удалён.", parse_mode='Markdown')

async def admin_add_house(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    await query.edit_message_text(
        "➕ **Добавление нового дома**\n\n"
        f"Введите **название дома**:\n"
        f"Например: Дом «Озёрный»"
    )
    return ADMIN_ADD_HOUSE_NAME

async def admin_add_house_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['new_name'] = update.message.text.strip()
    await update.message.reply_text("Введите **подзаголовок**:\nНапример: Уютный дом с видом на озеро")
    return ADMIN_ADD_HOUSE_SUB

async def admin_add_house_sub(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['new_sub'] = update.message.text.strip()
    await update.message.reply_text(
        "Введите **описание дома**:\n\n"
        "Можно использовать несколько строк. Когда закончите, отправьте «.» (точку) на отдельной строке."
    )
    return ADMIN_ADD_HOUSE_DESC

async def admin_add_house_desc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.text.strip() == '.':
        desc = context.user_data.get('new_desc', '')
        context.user_data['new_desc'] = desc.strip()
        await update.message.reply_text("Введите **цену за ночь** (число):\nНапример: 5000")
        return ADMIN_ADD_HOUSE_PRICE

    desc = context.user_data.get('new_desc', '')
    context.user_data['new_desc'] = desc + update.message.text + '\n'
    return ADMIN_ADD_HOUSE_DESC

async def admin_add_house_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        context.user_data['new_price'] = int(update.message.text.strip())
    except:
        await update.message.reply_text("Введите корректное число (например: 5000)")
        return ADMIN_ADD_HOUSE_PRICE

    await update.message.reply_text("Введите **макс. кол-во гостей** (число):")
    return ADMIN_ADD_HOUSE_GUESTS

async def admin_add_house_guests(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        context.user_data['new_guests'] = int(update.message.text.strip())
    except:
        await update.message.reply_text("Введите число:")
        return ADMIN_ADD_HOUSE_GUESTS

    await update.message.reply_text("Введите **кол-во спален**:")
    return ADMIN_ADD_HOUSE_BEDS

async def admin_add_house_beds(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        context.user_data['new_beds'] = int(update.message.text.strip())
    except:
        await update.message.reply_text("Введите число:")
        return ADMIN_ADD_HOUSE_BEDS

    await update.message.reply_text("Введите **кол-во ванных**:")
    return ADMIN_ADD_HOUSE_BATHS

async def admin_add_house_baths(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        context.user_data['new_baths'] = int(update.message.text.strip())
    except:
        await update.message.reply_text("Введите число:")
        return ADMIN_ADD_HOUSE_BATHS

    await update.message.reply_text(
        "Введите **теги** через запятую:\n"
        "Например: Озеро,Баня,Семья,Премиум"
    )
    return ADMIN_ADD_HOUSE_TAGS

async def admin_add_house_tags(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['new_tags'] = update.message.text.strip()
    await update.message.reply_text(
        "Введите **имя хоста** (суперхоста):\n"
        "Например: Алексей"
    )
    return ADMIN_ADD_HOUSE_HOST

async def admin_add_house_host(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['new_host'] = update.message.text.strip()

    await update.message.reply_text(
        "Теперь отправьте **фото дома** (изображение) или отправьте «-» для пропуска:\n\n"
        "После фото я попрошу URL или вы можете отправить ссылку."
    )
    return ADMIN_ADD_HOUSE_PHOTO_WAIT

async def admin_add_house_photo_wait(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Если пользователь отправил фото
    if update.message.photo:
        # В реальном боте тут нужно загрузить фото на сервер и получить URL
        # Для простоты используем заглушку
        context.user_data['new_photo'] = "https://images.unsplash.com/photo-1499793983394-e58fc2fbc5e1?w=800"
        await save_new_house(update, context)
        return ConversationHandler.END
    elif update.message.text and update.message.text.strip() == '-':
        context.user_data['new_photo'] = ''
        await save_new_house(update, context)
        return ConversationHandler.END
    else:
        # Считаем что это URL
        context.user_data['new_photo'] = update.message.text.strip()
        await save_new_house(update, context)
        return ConversationHandler.END

async def save_new_house(update: Update, context: ContextTypes.DEFAULT_TYPE):
    conn = get_db()
    cursor = conn.execute("""
        INSERT INTO houses (name, sub, description, photo_url, price, guests, beds, baths, host, tags)
        VALUES (?,?,?,?,?,?,?,?,?,?)
    """, (
        context.user_data['new_name'],
        context.user_data['new_sub'],
        context.user_data['new_desc'],
        context.user_data['new_photo'],
        context.user_data['new_price'],
        context.user_data['new_guests'],
        context.user_data['new_beds'],
        context.user_data['new_baths'],
        context.user_data['new_host'],
        context.user_data['new_tags']
    ))
    hid = cursor.lastrowid

    # Инициализируем цены
    today = date.today()
    for delta in range(0, 365):
        d = today + timedelta(days=delta)
        dk = d.strftime('%Y-%m-%d')
        dow = d.weekday()
        price = context.user_data['new_price'] * 1.2 if dow >= 5 else context.user_data['new_price']
        conn.execute("INSERT OR IGNORE INTO prices (house_id, date, price) VALUES (?,?,?)",
                    (hid, dk, int(price)))

    conn.commit()
    conn.close()

    await update.message.reply_text(
        f"✅ Дом **{context.user_data['new_name']}** добавлен!\n"
        f"📋 ID: {hid}\n"
        f"💰 Цена: {fmt_price(context.user_data['new_price'])}/ночь\n\n"
        f"Цены на ближайшие 365 дней созданы автоматически.",
        parse_mode='Markdown'
    )
    context.user_data.clear()
    return ConversationHandler.END

# ============================================================
# АДМИН: ЦЕНЫ
# ============================================================
async def admin_prices(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    conn = get_db()
    houses = conn.execute("SELECT id, name, price FROM houses WHERE active=1").fetchall()
    conn.close()

    keyboard = [[InlineKeyboardButton(h[1], callback_data=f"admin_price_house_{h[0]}")] for h in houses]
    keyboard.append([InlineKeyboardButton("← Назад", callback_data="admin_main")])

    await query.edit_message_text(
        "💰 **Управление ценами**\n\nВыберите дом:",
        parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def admin_price_house(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    hid = int(query.data.split('_')[-1])
    context.user_data['price_house_id'] = hid
    now = date.today()

    await show_price_calendar(query, hid, now.month, now.year, context)

async def show_price_calendar(query, hid, month, year, context):
    h = get_house(hid)
    keyboard = []

    # Навигация
    pm = month - 1 if month > 1 else 12
    py = year if month > 1 else year - 1
    nm = month + 1 if month < 12 else 1
    ny = year if month < 12 else year + 1

    keyboard.append([
        InlineKeyboardButton(f"◀️ {SHORT_MONTHS[pm-1]}", callback_data=f"apm|{hid}|{py}|{pm}"),
        InlineKeyboardButton(f"{MONTH_NAMES[month-1]} {year}", callback_data="noop"),
        InlineKeyboardButton(f"{SHORT_MONTHS[nm-1]} ▶️", callback_data=f"anm|{hid}|{ny}|{nm}")
    ])

    keyboard.append([InlineKeyboardButton(d, callback_data="noop") for d in ['Пн','Вт','Ср','Чт','Пт','Сб','Вс']])

    first = date(year, month, 1)
    last_day = (first.replace(month=month % 12 + 1, day=1) - timedelta(days=1)).day
    start_wd = first.weekday()

    row = []
    for _ in range(start_wd):
        row.append(InlineKeyboardButton(" ", callback_data="noop"))

    for day in range(1, last_day + 1):
        dk = f"{year}-{month:02d}-{day:02d}"
        price = get_price(hid, dk)
        is_bkd = is_booked(hid, dk)
        d_obj = date(year, month, day)
        is_past = d_obj < date.today()

        suffix = "🔴" if is_bkd else "✖️" if is_past else ""
        label = f"{day}💰{price}"
        cb = f"aprice|{hid}|{dk}"

        row.append(InlineKeyboardButton(label, callback_data=cb))

        if len(row) == 7:
            keyboard.append(row)
            row = []

    if row:
        while len(row) < 7:
            row.append(InlineKeyboardButton(" ", callback_data="noop"))
        keyboard.append(row)

    # Быстрые действия
    keyboard.append([
        InlineKeyboardButton("⚡ Выходные +20%", callback_data=f"apply_wknd|{hid}|{month}|{year}"),
        InlineKeyboardButton("🎄 Праздники +50%", callback_data=f"apply_hol|{hid}|{month}|{year}")
    ])
    keyboard.append([
        InlineKeyboardButton("🔄 Сбросить к базовой", callback_data=f"apply_base|{hid}|{month}|{year}")
    ])
    keyboard.append([InlineKeyboardButton("← Назад", callback_data="admin_prices")])

    await query.edit_message_text(
        f"💰 **Цены: {h[1]}**\n"
        f"📅 {MONTH_NAMES[month-1]} {year}\n\n"
        f"Нажмите на дату чтобы изменить цену.\n"
        f"🔴 — забронировано  ✖️ — прошлая дата",
        parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def admin_price_day(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    parts = query.data.split('|')
    hid = int(parts[1])
    dk = parts[2]
    current_price = get_price(hid, dk)

    await query.edit_message_text(
        f"💰 **Изменение цены**\n\n"
        f"📅 Дата: {fmt_date(dk)}\n"
        f"🏠 Дом: {get_house(hid)[1]}\n"
        f"💵 Текущая цена: **{fmt_price(current_price)}**\n\n"
        f"Введите **новую цену** (число):",
        parse_mode='Markdown'
    )

    context.user_data['price_edit'] = {'hid': hid, 'dk': dk, 'msg_id': query.message.message_id, 'chat_id': query.message.chat_id}
    return ADMIN_PRICE_DAY

async def admin_set_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        new_price = int(update.message.text.strip())
    except:
        await update.message.reply_text("Введите корректное число.")
        return ADMIN_PRICE_DAY

    pe = context.user_data['price_edit']
    set_price(pe['hid'], pe['dk'], new_price)

    await update.message.reply_text(
        f"✅ Цена на **{fmt_date(pe['dk'])}** изменена на **{fmt_price(new_price)}**"
    )

    # Перерисовать календарь
    d = datetime.strptime(pe['dk'], '%Y-%m-%d')
    # Создаём фейк query для show_price_calendar
    class FakeQuery:
        def __init__(self, msg):
            self.message = msg
        async def edit_message_text(self, *args, **kwargs):
            pass
        async def answer(self):
            pass

    await show_price_calendar(FakeQuery(update.message), pe['hid'], d.month, d.year, context)
    context.user_data.pop('price_edit', None)
    return ConversationHandler.END

async def admin_price_month_nav(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    parts = query.data.split('|')
    action = parts[0]
    hid = int(parts[1])
    year = int(parts[2])
    month = int(parts[3])

    await show_price_calendar(query, hid, month, year, context)

async def admin_apply_weekend(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    parts = query.data.split('|')
    hid = int(parts[1])
    month = int(parts[2])
    year = int(parts[3])

    first = date(year, month, 1)
    last = (first.replace(month=month % 12 + 1, day=1) - timedelta(days=1))
    h = get_house(hid)

    d = first
    while d <= last:
        if d.weekday() >= 5:  # Сб, Вс
            base = h[5]
            set_price(hid, d.strftime('%Y-%m-%d'), int(base * 1.2))
        d += timedelta(days=1)

    await query.answer("Выходные +20% применены!")
    await show_price_calendar(query, hid, month, year, context)

async def admin_apply_holiday(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    parts = query.data.split('|')
    hid = int(parts[1])
    month = int(parts[2])
    year = int(parts[3])

    h = get_house(hid)
    first = date(year, month, 1)
    last = (first.replace(month=month % 12 + 1, day=1) - timedelta(days=1))

    d = first
    while d <= last:
        # 1-8 января, 23 фев, 8 мар, 1 мая, 9 мая, 12 июня, 4 ноября
        is_holiday = False
        if d.month == 1 and 1 <= d.day <= 8: is_holiday = True
        if d.month == 2 and d.day == 23: is_holiday = True
        if d.month == 3 and d.day == 8: is_holiday = True
        if d.month == 5 and (d.day == 1 or d.day == 9): is_holiday = True
        if d.month == 6 and d.day == 12: is_holiday = True
        if d.month == 11 and d.day == 4: is_holiday = True

        if is_holiday:
            set_price(hid, d.strftime('%Y-%m-%d'), int(h[5] * 1.5))
        d += timedelta(days=1)

    await query.answer("Праздничные цены +50% применены!")
    await show_price_calendar(query, hid, month, year, context)

async def admin_apply_base(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    parts = query.data.split('|')
    hid = int(parts[1])
    month = int(parts[2])
    year = int(parts[3])

    h = get_house(hid)
    first = date(year, month, 1)
    last = (first.replace(month=month % 12 + 1, day=1) - timedelta(days=1))

    d = first
    while d <= last:
        set_price(hid, d.strftime('%Y-%m-%d'), h[5])
        d += timedelta(days=1)

    await query.answer("Цены сброшены к базовой!")
    await show_price_calendar(query, hid, month, year, context)

# ============================================================
# АДМИН: АНАЛИТИКА
# ============================================================
async def admin_analytics(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    conn = get_db()
    total = conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
    pending = conn.execute("SELECT COUNT(*) FROM bookings WHERE status='pending'").fetchone()[0]
    confirmed = conn.execute("SELECT COUNT(*) FROM bookings WHERE status='confirmed'").fetchone()[0]
    rejected = conn.execute("SELECT COUNT(*) FROM bookings WHERE status='rejected'").fetchone()[0]
    revenue = conn.execute("SELECT COALESCE(SUM(total_price),0) FROM bookings WHERE status='confirmed'").fetchone()[0]
    avg_nights = conn.execute("SELECT COALESCE(AVG(nights),0) FROM bookings WHERE status='confirmed'").fetchone()[0]
    avg_check = conn.execute("SELECT COALESCE(AVG(total_price),0) FROM bookings WHERE status='confirmed'").fetchone()[0]

    # По домам
    houses_stats = conn.execute("""
        SELECT h.name, COUNT(b.id) as cnt, COALESCE(SUM(b.total_price),0) as rev
        FROM houses h LEFT JOIN bookings b ON h.id = b.house_id AND b.status='confirmed'
        WHERE h.active=1
        GROUP BY h.id ORDER BY rev DESC
    """).fetchall()

    # По месяцам (текущий год)
    year = date.today().year
    month_stats = []
    for m in range(1, 13):
        start = f"{year}-{m:02d}-01"
        end_month = m + 1 if m < 12 else 1
        end_year = year if m < 12 else year + 1
        end = f"{end_year}-{end_month:02d}-01"
        rev = conn.execute(
            "SELECT COALESCE(SUM(total_price),0) FROM bookings WHERE status='confirmed' AND checkin >= ? AND checkin < ?",
            (start, end)
        ).fetchone()[0]
        cnt = conn.execute(
            "SELECT COUNT(*) FROM bookings WHERE status='confirmed' AND checkin >= ? AND checkin < ?",
            (start, end)
        ).fetchone()[0]
        month_stats.append((SHORT_MONTHS[m-1], rev, cnt))

    conn.close()

    # Строим мини-графики текстом
    max_rev = max((s[1] for s in month_stats), default=1)
    bar_max = 20

    month_chart = ""
    for name, rev, cnt in month_stats:
        bar_len = int((rev / max_rev) * bar_max) if max_rev > 0 else 0
        bar = "🟩" * bar_len + "⬜" * (bar_max - bar_len)
        month_chart += f"{name} │{bar}│ {fmt_price(rev)} ({cnt})\n"

    houses_chart = ""
    for hs in houses_stats:
        houses_chart += f"🏠 {hs[0]}: {hs[1]} броней · {fmt_price(hs[2])}\n"

    text = (
        f"📈 **Аналитика «Морской Глаз»**\n\n"
        f"📊 **Общая статистика:**\n"
        f"📋 Всего заявок: {total}\n"
        f"⏳ Ожидают: {pending}\n"
        f"✅ Подтверждено: {confirmed}\n"
        f"❌ Отклонено: {rejected}\n"
        f"💰 Выручка: **{fmt_price(revenue)}**\n"
        f"🌙 Ср. ночей: {avg_nights:.1f}\n"
        f"💵 Ср. чек: {fmt_price(int(avg_check))}\n\n"
        f"📅 **Выручка по месяцам ({year}):**\n{month_chart}\n"
        f"🏠 **По домам:**\n{houses_chart}"
    )

    kb = [[InlineKeyboardButton("← Назад", callback_data="admin_main")]]
    await query.edit_message_text(text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(kb))

# ============================================================
# /status — проверка статуса бронирования
# ============================================================
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    conn = get_db()
    bookings = conn.execute(
        "SELECT * FROM bookings WHERE user_id=? ORDER BY created_at DESC LIMIT 5", (uid,)
    ).fetchall()
    conn.close()

    if not bookings:
        await update.message.reply_text("У вас пока нет бронирований.")
        return

    text = "📋 **Ваши бронирования:**\n\n"
    for b in bookings:
        status_emoji = {'pending': '⏳', 'confirmed': '✅', 'rejected': '❌'}[b['status']]
        text += (
            f"{status_emoji} **#{b['id']}** {b['house_name']}\n"
            f"📅 {fmt_date(b['checkin'])} → {fmt_date(b['checkout'])}\n"
            f"💰 {fmt_price(b['total_price'])}\n"
            f"📊 {b['status']}\n\n"
        )

    await update.message.reply_text(text, parse_mode='Markdown')

# ============================================================
# /help
# ============================================================
async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🏡 **База отдыха «Морской Глаз»**\n\n"
        f"/start — Главная меню и выбор дома\n"
        f"/status — Проверить статус бронирований\n"
        f"/help — Эта справка\n\n"
        f"📍 Сотнур, Республика Марий Эл\n"
        f"📞 +7 (927) 123-45-67",
        parse_mode='Markdown'
    )

# ============================================================
# ЗАПУСК
# ============================================================
def main():
    init_db()

    app = Application.builder().token(BOT_TOKEN).build()

    # Пользовательский ConversationHandler
    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler('start', cmd_start),
            CallbackQueryHandler(cmd_start, pattern='^back_to_houses$'),
        ],
        states={
            SELECT_HOUSE: [
                CallbackQueryHandler(house_selected, pattern='^house_\\d+$'),
                CallbackQueryHandler(booking_start, pattern='^book_start\\|\\d+$'),
            ],
            SELECT_CHECKIN: [
                CallbackQueryHandler(cal_select, pattern='^cal_'),
                CallbackQueryHandler(confirm_checkin, pattern='^confirm_in\\|'),
            ],
            SELECT_CHECKOUT: [
                CallbackQueryHandler(cal_select, pattern='^cal_'),
                CallbackQueryHandler(confirm_checkout, pattern='^confirm_out\\|'),
            ],
            ENTER_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, enter_name)],
            ENTER_PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, enter_phone)],
            ENTER_EMAIL: [MessageHandler(filters.TEXT & ~filters.COMMAND, enter_email)],
            REVIEW_BOOKING: [
                CallbackQueryHandler(booking_confirm, pattern='^booking_confirm$'),
                CallbackQueryHandler(booking_cancel, pattern='^booking_cancel$'),
            ],
        },
        fallbacks=[CommandHandler('cancel', cancel)],
        name="booking",
        persistent=False
    )

    # Админский ConversationHandler
    admin_conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_main, pattern='^admin_main$')],
        states={
            # Цены
            ADMIN_PRICE_DAY: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_set_price)],
            ADMIN_ADD_HOUSE_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_house_name)],
            ADMIN_ADD_HOUSE_SUB: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_house_sub)],
            ADMIN_ADD_HOUSE_DESC: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_house_desc)],
            ADMIN_ADD_HOUSE_PRICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_house_price)],
            ADMIN_ADD_HOUSE_GUESTS: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_house_guests)],
            ADMIN_ADD_HOUSE_BEDS: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_house_beds)],
            ADMIN_ADD_HOUSE_BATHS: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_house_baths)],
            ADMIN_ADD_HOUSE_TAGS: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_house_tags)],
            ADMIN_ADD_HOUSE_HOST: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_house_host)],
            ADMIN_ADD_HOUSE_PHOTO_WAIT: [MessageHandler(filters.ALL, admin_add_house_photo_wait)],
        },
        fallbacks=[CommandHandler('cancel', cancel)],
        name="admin",
        persistent=False
    )

    app.add_handler(conv_handler)
    app.add_handler(admin_conv)

    # Callbacks (не ConversationHandler)
    app.add_handler(CallbackQueryHandler(admin_bookings, pattern='^admin_bookings$'))
    app.add_handler(CallbackQueryHandler(admin_booking_detail, pattern='^admin_booking_detail_'))
    app.add_handler(CallbackQueryHandler(admin_confirm, pattern='^admin_confirm_'))
    app.add_handler(CallbackQueryHandler(admin_reject, pattern='^admin_reject_'))
    app.add_handler(CallbackQueryHandler(admin_houses, pattern='^admin_houses$'))
    app.add_handler(CallbackQueryHandler(admin_house_detail, pattern='^admin_house_\\d+$'))
    app.add_handler(CallbackQueryHandler(admin_toggle_house, pattern='^admin_toggle_'))
    app.add_handler(CallbackQueryHandler(admin_delete_house, pattern='^admin_delete_(?!confirm)'))
    app.add_handler(CallbackQueryHandler(admin_delete_confirmed, pattern='^admin_delete_confirm_'))
    app.add_handler(CallbackQueryHandler(admin_add_house, pattern='^admin_add_house$'))
    app.add_handler(CallbackQueryHandler(admin_prices, pattern='^admin_prices$'))
    app.add_handler(CallbackQueryHandler(admin_price_house, pattern='^admin_price_house_'))
    app.add_handler(CallbackQueryHandler(admin_price_day, pattern='^aprice\\|'))
    app.add_handler(CallbackQueryHandler(admin_price_month_nav, pattern='^apm\\||^anm\\|'))
    app.add_handler(CallbackQueryHandler(admin_apply_weekend, pattern='^apply_wknd\\|'))
    app.add_handler(CallbackQueryHandler(admin_apply_holiday, pattern='^apply_hol\\|'))
    app.add_handler(CallbackQueryHandler(admin_apply_base, pattern='^apply_base\\|'))
    app.add_handler(CallbackQueryHandler(admin_analytics, pattern='^admin_analytics$'))

    app.add_handler(CommandHandler('status', cmd_status))
    app.add_handler(CommandHandler('help', cmd_help))

    print("🏡 Бот «Морской Глаз» запущен!")
    app.run_polling()

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("❌ Операция отменена. /start")
    return ConversationHandler.END

if __name__ == '__main__':
    main()