import asyncio
import hashlib
import html
import json
import logging
import os
import re
from datetime import datetime, timedelta
from typing import Any

import pytz
from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
import sqlite3

from db import KarmaDB, get_all_users, log_chat_message, update_user_fields
from gemini_runtime import generate_content
from keyboards import main_menu_kb

_MONTHLY_REMINDER_TEXT = {
    "uk": "✨ <i>Всесвіт давно не чув твого запиту...</i>\n\nТи вже колись відкривав свою Карту Дня, але давно не повертався. Можливо, зараз саме час знову подивитися, які енергії тебе супроводжують 👇",
    "en": "✨ <i>The Universe has not heard from you in a while...</i>\n\nYou have opened your Card of the Day before, but it has been a while since your last visit. Maybe now is the right time to check what energies are around you 👇",
    "ru": "✨ <i>Вселенная давно не слышала твоего запроса...</i>\n\nТы уже открывал свою Карту Дня раньше, но давно не возвращался. Возможно, сейчас самое время снова посмотреть, какие энергии тебя сопровождают 👇",
}

_HOROSCOPE_TITLE = {
    "uk": "🔮 <b>Кармічний гороскоп на {date}:</b>",
    "en": "🔮 <b>Karmic horoscope for {date}:</b>",
    "ru": "🔮 <b>Кармический гороскоп на {date}:</b>",
}

_HOROSCOPE_FOLLOWUP = {
    "uk": "💫 <i>Що підказує твоя інтуїція далі?</i> 👇",
    "en": "💫 <i>What is your intuition telling you to do next?</i> 👇",
    "ru": "💫 <i>Что подсказывает твоя интуиция дальше?</i> 👇",
}

_HOROSCOPE_SOURCE = {
    "uk": "🔮 Це лише загальний знак. Персональна відповідь — у <a href=\"{link}\">Karma</a>",
    "en": "🔮 This is only a general sign. Your personal answer is in <a href=\"{link}\">Karma</a>",
    "ru": "🔮 Это лишь общий знак. Персональный ответ — в <a href=\"{link}\">Karma</a>",
}

_HOROSCOPE_SIGNS = {
    "uk": {
        "aries": "Овен",
        "taurus": "Телець",
        "gemini": "Близнюки",
        "cancer": "Рак",
        "leo": "Лев",
        "virgo": "Діва",
        "libra": "Терези",
        "scorpio": "Скорпіон",
        "sagittarius": "Стрілець",
        "capricorn": "Козеріг",
        "aquarius": "Водолій",
        "pisces": "Риби",
    },
    "en": {
        "aries": "Aries",
        "taurus": "Taurus",
        "gemini": "Gemini",
        "cancer": "Cancer",
        "leo": "Leo",
        "virgo": "Virgo",
        "libra": "Libra",
        "scorpio": "Scorpio",
        "sagittarius": "Sagittarius",
        "capricorn": "Capricorn",
        "aquarius": "Aquarius",
        "pisces": "Pisces",
    },
    "ru": {
        "aries": "Овен",
        "taurus": "Телец",
        "gemini": "Близнецы",
        "cancer": "Рак",
        "leo": "Лев",
        "virgo": "Дева",
        "libra": "Весы",
        "scorpio": "Скорпион",
        "sagittarius": "Стрелец",
        "capricorn": "Козерог",
        "aquarius": "Водолей",
        "pisces": "Рыбы",
    },
}

_HOROSCOPE_LANGS = ("uk", "en", "ru")
_ADMIN_IDS = {
    int(value.strip())
    for value in os.getenv("ADMIN_IDS", "469764985").split(",")
    if value.strip().isdigit()
}
HOROSCOPE_REGENERATE_CALLBACK_PREFIX = "admin:horoscope:regenerate"
HOROSCOPE_SELECT_CALLBACK_PREFIX = "admin:horoscope:select"
_ZODIAC_EMOJIS = {
    "aries": "\u2648",
    "taurus": "\u2649",
    "gemini": "\u264a",
    "cancer": "\u264b",
    "leo": "\u264c",
    "virgo": "\u264d",
    "libra": "\u264e",
    "scorpio": "\u264f",
    "sagittarius": "\u2650",
    "capricorn": "\u2651",
    "aquarius": "\u2652",
    "pisces": "\u2653",
}
_EMERGENCY_HOROSCOPE_TEMPLATES = {
    "uk": (
        "\u041e\u0431\u0435\u0440\u0456\u0442\u044c \u043e\u0434\u0438\u043d \u043a\u043e\u043d\u043a\u0440\u0435\u0442\u043d\u0438\u0439 \u043a\u0440\u043e\u043a \u0456 \u0437\u0440\u043e\u0431\u0456\u0442\u044c \u0439\u043e\u0433\u043e \u0434\u043e \u0442\u043e\u0433\u043e, \u044f\u043a \u0441\u0443\u043c\u043d\u0456\u0432\u0438 \u0441\u043a\u043b\u0438\u0447\u0443\u0442\u044c \u043d\u0430\u0440\u0430\u0434\u0443.",
        "\u041d\u0435 \u043f\u043e\u0441\u043f\u0456\u0448\u0430\u0439\u0442\u0435 \u0432\u0456\u0434\u043f\u043e\u0432\u0456\u0434\u0430\u0442\u0438: \u0441\u044c\u043e\u0433\u043e\u0434\u043d\u0456 \u043f\u0430\u0443\u0437\u0430 \u0441\u043a\u0430\u0436\u0435 \u0431\u0456\u043b\u044c\u0448\u0435, \u043d\u0456\u0436 \u0437\u0430\u0439\u0432\u0435 \u043f\u043e\u044f\u0441\u043d\u0435\u043d\u043d\u044f.",
        "\u041c\u0430\u043b\u0435\u043d\u044c\u043a\u0430 \u0437\u043c\u0456\u043d\u0430 \u0443 \u0437\u0432\u0438\u0447\u043d\u043e\u043c\u0443 \u043c\u0430\u0440\u0448\u0440\u0443\u0442\u0456 \u043c\u043e\u0436\u0435 \u043f\u0440\u0438\u0432\u0435\u0441\u0442\u0438 \u0434\u043e \u043f\u043e\u0442\u0440\u0456\u0431\u043d\u043e\u0457 \u0440\u043e\u0437\u043c\u043e\u0432\u0438.",
        "\u0411\u0435\u0440\u0435\u0436\u0456\u0442\u044c \u0435\u043d\u0435\u0440\u0433\u0456\u044e \u0434\u043b\u044f \u0442\u043e\u0433\u043e, \u0449\u043e \u0441\u043f\u0440\u0430\u0432\u0434\u0456 \u0437\u0430\u043b\u0435\u0436\u0438\u0442\u044c \u0432\u0456\u0434 \u0432\u0430\u0441.",
        "\u0414\u043e\u0432\u0456\u0440\u0442\u0435\u0441\u044f \u0444\u0430\u043a\u0442\u0430\u043c, \u0430\u043b\u0435 \u0437\u0430\u043b\u0438\u0448\u0442\u0435 \u0442\u0440\u043e\u0445\u0438 \u043c\u0456\u0441\u0446\u044f \u0434\u043b\u044f \u043f\u0440\u0438\u0454\u043c\u043d\u043e\u0433\u043e \u0441\u044e\u0440\u043f\u0440\u0438\u0437\u0443.",
        "\u0417\u0430\u0432\u0435\u0440\u0448\u0435\u043d\u0430 \u0434\u0440\u0456\u0431\u043d\u0430 \u0441\u043f\u0440\u0430\u0432\u0430 \u043f\u043e\u0432\u0435\u0440\u043d\u0435 \u0432\u0456\u0434\u0447\u0443\u0442\u0442\u044f \u043a\u043e\u043d\u0442\u0440\u043e\u043b\u044e \u043d\u0430\u0434 \u0432\u0435\u043b\u0438\u043a\u0438\u043c\u0438 \u043f\u043b\u0430\u043d\u0430\u043c\u0438.",
        "\u0427\u0456\u0442\u043a\u0430 \u043c\u0435\u0436\u0430 \u0441\u044c\u043e\u0433\u043e\u0434\u043d\u0456 \u043a\u043e\u0440\u0438\u0441\u043d\u0456\u0448\u0430 \u0437\u0430 \u043c\u043e\u0432\u0447\u0430\u0437\u043d\u0443 \u043e\u0431\u0440\u0430\u0437\u0443.",
        "\u041d\u0435 \u0432\u0438\u043c\u0430\u0433\u0430\u0439\u0442\u0435 \u0432\u0456\u0434 \u0441\u0435\u0431\u0435 \u0456\u0434\u0435\u0430\u043b\u044c\u043d\u043e\u0433\u043e \u0442\u0435\u043c\u043f\u0443 \u2014 \u0441\u0442\u0430\u0431\u0456\u043b\u044c\u043d\u0456\u0441\u0442\u044c \u0443\u0436\u0435 \u0454 \u043f\u0435\u0440\u0435\u043c\u043e\u0433\u043e\u044e.",
        "\u0412\u0438\u043f\u0430\u0434\u043a\u043e\u0432\u0430 \u0456\u0434\u0435\u044f \u0432\u0430\u0440\u0442\u0430 \u043d\u043e\u0442\u0430\u0442\u043a\u0438: \u0457\u0457 \u0441\u0435\u043d\u0441 \u0432\u0456\u0434\u043a\u0440\u0438\u0454\u0442\u044c\u0441\u044f \u0442\u0440\u043e\u0445\u0438 \u043f\u0456\u0437\u043d\u0456\u0448\u0435.",
        "\u0424\u0456\u043d\u0430\u043d\u0441\u043e\u0432\u0456 \u0440\u0456\u0448\u0435\u043d\u043d\u044f \u043a\u0440\u0430\u0449\u0435 \u043f\u0435\u0440\u0435\u0432\u0456\u0440\u0438\u0442\u0438 \u0434\u0432\u0456\u0447\u0456, \u0430 \u0434\u043e\u0431\u0440\u0456 \u0441\u043b\u043e\u0432\u0430 \u0441\u043a\u0430\u0437\u0430\u0442\u0438 \u043e\u0434\u0440\u0430\u0437\u0443.",
        "\u0417\u043d\u0430\u0439\u0434\u0456\u0442\u044c \u0447\u0430\u0441 \u0434\u043b\u044f \u0442\u0438\u0448\u0456: \u0432\u0456\u0434\u043f\u043e\u0432\u0456\u0434\u044c \u0443\u0436\u0435 \u0431\u043b\u0438\u0436\u0447\u0435, \u043d\u0456\u0436 \u0437\u0434\u0430\u0454\u0442\u044c\u0441\u044f.",
        "\u0421\u044c\u043e\u0433\u043e\u0434\u043d\u0456 \u0433\u0443\u043c\u043e\u0440 \u0434\u043e\u043f\u043e\u043c\u043e\u0436\u0435 \u043f\u0440\u043e\u0439\u0442\u0438 \u0442\u0430\u043c, \u0434\u0435 \u0441\u0435\u0440\u0439\u043e\u0437\u043d\u0456\u0441\u0442\u044c \u0441\u0442\u0432\u043e\u0440\u044e\u0454 \u0437\u0430\u0439\u0432\u0456 \u043f\u0435\u0440\u0435\u0448\u043a\u043e\u0434\u0438.",
    ),
    "en": (
        "Choose one concrete step and take it before doubt calls a meeting.",
        "Do not rush your answer; today a pause can say more than another explanation.",
        "A small change in your usual route may lead to the conversation you need.",
        "Save your energy for what is genuinely within your control.",
        "Trust the facts, but leave a little room for a pleasant surprise.",
        "Finishing one small task will restore confidence in your bigger plans.",
        "A clear boundary will serve you better today than silent resentment.",
        "Do not demand a perfect pace from yourself; consistency is already a win.",
        "A passing idea deserves a note; its meaning will become clear later.",
        "Double-check money decisions, but say kind words without delay.",
        "Make room for silence; the answer is closer than it seems.",
        "Humor will get you through places where seriousness creates extra obstacles.",
    ),
    "ru": (
        "\u0412\u044b\u0431\u0435\u0440\u0438\u0442\u0435 \u043e\u0434\u0438\u043d \u043a\u043e\u043d\u043a\u0440\u0435\u0442\u043d\u044b\u0439 \u0448\u0430\u0433 \u0438 \u0441\u0434\u0435\u043b\u0430\u0439\u0442\u0435 \u0435\u0433\u043e \u0434\u043e \u0442\u043e\u0433\u043e, \u043a\u0430\u043a \u0441\u043e\u043c\u043d\u0435\u043d\u0438\u044f \u0441\u043e\u0437\u043e\u0432\u0443\u0442 \u0441\u043e\u0432\u0435\u0449\u0430\u043d\u0438\u0435.",
        "\u041d\u0435 \u0441\u043f\u0435\u0448\u0438\u0442\u0435 \u043e\u0442\u0432\u0435\u0447\u0430\u0442\u044c: \u0441\u0435\u0433\u043e\u0434\u043d\u044f \u043f\u0430\u0443\u0437\u0430 \u0441\u043a\u0430\u0436\u0435\u0442 \u0431\u043e\u043b\u044c\u0448\u0435, \u0447\u0435\u043c \u043b\u0438\u0448\u043d\u0435\u0435 \u043e\u0431\u044a\u044f\u0441\u043d\u0435\u043d\u0438\u0435.",
        "\u041d\u0435\u0431\u043e\u043b\u044c\u0448\u0430\u044f \u043f\u0435\u0440\u0435\u043c\u0435\u043d\u0430 \u0432 \u043f\u0440\u0438\u0432\u044b\u0447\u043d\u043e\u043c \u043c\u0430\u0440\u0448\u0440\u0443\u0442\u0435 \u043c\u043e\u0436\u0435\u0442 \u043f\u0440\u0438\u0432\u0435\u0441\u0442\u0438 \u043a \u043d\u0443\u0436\u043d\u043e\u043c\u0443 \u0440\u0430\u0437\u0433\u043e\u0432\u043e\u0440\u0443.",
        "\u0411\u0435\u0440\u0435\u0433\u0438\u0442\u0435 \u044d\u043d\u0435\u0440\u0433\u0438\u044e \u0434\u043b\u044f \u0442\u043e\u0433\u043e, \u0447\u0442\u043e \u0434\u0435\u0439\u0441\u0442\u0432\u0438\u0442\u0435\u043b\u044c\u043d\u043e \u0437\u0430\u0432\u0438\u0441\u0438\u0442 \u043e\u0442 \u0432\u0430\u0441.",
        "\u0414\u043e\u0432\u0435\u0440\u044c\u0442\u0435\u0441\u044c \u0444\u0430\u043a\u0442\u0430\u043c, \u043d\u043e \u043e\u0441\u0442\u0430\u0432\u044c\u0442\u0435 \u043d\u0435\u043c\u043d\u043e\u0433\u043e \u043c\u0435\u0441\u0442\u0430 \u0434\u043b\u044f \u043f\u0440\u0438\u044f\u0442\u043d\u043e\u0433\u043e \u0441\u044e\u0440\u043f\u0440\u0438\u0437\u0430.",
        "\u0417\u0430\u0432\u0435\u0440\u0448\u0451\u043d\u043d\u043e\u0435 \u043d\u0435\u0431\u043e\u043b\u044c\u0448\u043e\u0435 \u0434\u0435\u043b\u043e \u0432\u0435\u0440\u043d\u0451\u0442 \u0443\u0432\u0435\u0440\u0435\u043d\u043d\u043e\u0441\u0442\u044c \u0432 \u0431\u043e\u043b\u044c\u0448\u0438\u0445 \u043f\u043b\u0430\u043d\u0430\u0445.",
        "\u0427\u0451\u0442\u043a\u0430\u044f \u0433\u0440\u0430\u043d\u0438\u0446\u0430 \u0441\u0435\u0433\u043e\u0434\u043d\u044f \u043f\u043e\u043b\u0435\u0437\u043d\u0435\u0435 \u043c\u043e\u043b\u0447\u0430\u043b\u0438\u0432\u043e\u0439 \u043e\u0431\u0438\u0434\u044b.",
        "\u041d\u0435 \u0442\u0440\u0435\u0431\u0443\u0439\u0442\u0435 \u043e\u0442 \u0441\u0435\u0431\u044f \u0438\u0434\u0435\u0430\u043b\u044c\u043d\u043e\u0433\u043e \u0442\u0435\u043c\u043f\u0430 \u2014 \u0441\u0442\u0430\u0431\u0438\u043b\u044c\u043d\u043e\u0441\u0442\u044c \u0443\u0436\u0435 \u044f\u0432\u043b\u044f\u0435\u0442\u0441\u044f \u043f\u043e\u0431\u0435\u0434\u043e\u0439.",
        "\u0421\u043b\u0443\u0447\u0430\u0439\u043d\u0430\u044f \u0438\u0434\u0435\u044f \u0434\u043e\u0441\u0442\u043e\u0439\u043d\u0430 \u0437\u0430\u043c\u0435\u0442\u043a\u0438: \u0435\u0451 \u0441\u043c\u044b\u0441\u043b \u0440\u0430\u0441\u043a\u0440\u043e\u0435\u0442\u0441\u044f \u043d\u0435\u043c\u043d\u043e\u0433\u043e \u043f\u043e\u0437\u0436\u0435.",
        "\u0424\u0438\u043d\u0430\u043d\u0441\u043e\u0432\u044b\u0435 \u0440\u0435\u0448\u0435\u043d\u0438\u044f \u043f\u0440\u043e\u0432\u0435\u0440\u044c\u0442\u0435 \u0434\u0432\u0430\u0436\u0434\u044b, \u0430 \u0434\u043e\u0431\u0440\u044b\u0435 \u0441\u043b\u043e\u0432\u0430 \u0441\u043a\u0430\u0436\u0438\u0442\u0435 \u0441\u0440\u0430\u0437\u0443.",
        "\u041d\u0430\u0439\u0434\u0438\u0442\u0435 \u0432\u0440\u0435\u043c\u044f \u0434\u043b\u044f \u0442\u0438\u0448\u0438\u043d\u044b: \u043e\u0442\u0432\u0435\u0442 \u0443\u0436\u0435 \u0431\u043b\u0438\u0436\u0435, \u0447\u0435\u043c \u043a\u0430\u0436\u0435\u0442\u0441\u044f.",
        "\u0421\u0435\u0433\u043e\u0434\u043d\u044f \u044e\u043c\u043e\u0440 \u043f\u043e\u043c\u043e\u0436\u0435\u0442 \u043f\u0440\u043e\u0439\u0442\u0438 \u0442\u0430\u043c, \u0433\u0434\u0435 \u0441\u0435\u0440\u044c\u0451\u0437\u043d\u043e\u0441\u0442\u044c \u0441\u043e\u0437\u0434\u0430\u0451\u0442 \u043b\u0438\u0448\u043d\u0438\u0435 \u043f\u0440\u0435\u043f\u044f\u0442\u0441\u0442\u0432\u0438\u044f.",
    ),
}
_EMERGENCY_HOROSCOPE_PUNCHLINES = {
    "uk": (
        "\u042f\u043a\u0449\u043e \u0445\u0442\u043e\u0441\u044c \u0441\u043a\u0430\u0436\u0435 \u00ab\u0446\u0435 \u043d\u0430 \u043f\u2019\u044f\u0442\u044c \u0445\u0432\u0438\u043b\u0438\u043d\u00bb, \u043f\u0435\u0440\u0435\u0432\u0456\u0440\u0442\u0435, \u0447\u0438 \u043d\u0435 \u0441\u0445\u043e\u0432\u0430\u0432 \u0432\u0456\u043d \u0437\u0430 \u0441\u043f\u0438\u043d\u043e\u044e \u0449\u0435 \u0442\u0440\u0438 \u0437\u0430\u0434\u0430\u0447\u0456.",
        "\u041d\u0435 \u0431\u0435\u0440\u0456\u0442\u044c \u0447\u0443\u0436\u0438\u0439 \u0445\u0430\u043e\u0441 \u0432 \u043e\u0440\u0435\u043d\u0434\u0443 \u2014 \u0432\u043b\u0430\u0441\u043d\u0438\u0439 \u0441\u044c\u043e\u0433\u043e\u0434\u043d\u0456 \u0439 \u0442\u0430\u043a \u043f\u0440\u043e\u0441\u0438\u0442\u044c \u043e\u043a\u0440\u0435\u043c\u0443 \u043a\u0456\u043c\u043d\u0430\u0442\u0443.",
        "\u042f\u043a\u0449\u043e \u043f\u043b\u0430\u043d \u0440\u043e\u0437\u0441\u0438\u043f\u043b\u0435\u0442\u044c\u0441\u044f, \u0437\u0440\u043e\u0431\u0456\u0442\u044c \u0432\u0438\u0433\u043b\u044f\u0434, \u0449\u043e \u0446\u0435 \u0431\u0443\u043b\u0430 \u0430\u0432\u0442\u043e\u0440\u0441\u044c\u043a\u0430 \u0434\u0435\u043a\u043e\u043d\u0441\u0442\u0440\u0443\u043a\u0446\u0456\u044f.",
        "\u041d\u0435 \u043a\u043e\u0436\u043d\u0435 \u0442\u0435\u0440\u043c\u0456\u043d\u043e\u0432\u0435 \u043f\u043e\u0432\u0456\u0434\u043e\u043c\u043b\u0435\u043d\u043d\u044f \u0441\u043f\u0440\u0430\u0432\u0434\u0456 \u0442\u0435\u0440\u043c\u0456\u043d\u043e\u0432\u0435; \u0456\u043d\u043e\u0434\u0456 \u0446\u0435 \u043f\u0440\u043e\u0441\u0442\u043e \u0447\u0443\u0436\u0430 \u0442\u0440\u0438\u0432\u043e\u0433\u0430 \u0437 \u0433\u0430\u0440\u043d\u0438\u043c \u0456\u043d\u0442\u0435\u0440\u043d\u0435\u0442\u043e\u043c.",
        "\u041d\u0435 \u0441\u043f\u0435\u0440\u0435\u0447\u0430\u0439\u0442\u0435\u0441\u044f \u0437 \u0430\u0431\u0441\u0443\u0440\u0434\u043e\u043c \u0434\u043e \u043e\u0431\u0456\u0434\u0443 \u2014 \u0432\u0456\u043d \u043d\u0430 \u0434\u043e\u043c\u0430\u0448\u043d\u044c\u043e\u043c\u0443 \u043f\u043e\u043b\u0456 \u0439 \u043a\u0440\u0430\u0449\u0435 \u0437\u043d\u0430\u0454 \u043f\u0440\u0430\u0432\u0438\u043b\u0430.",
        "\u0422\u0440\u0438\u043c\u0430\u0439\u0442\u0435 \u043f\u043e\u0440\u0443\u0447 \u0433\u0443\u043c\u043e\u0440 \u2014 \u0446\u0435 \u0454\u0434\u0438\u043d\u0438\u0439 \u0430\u043a\u0441\u0435\u0441\u0443\u0430\u0440, \u044f\u043a\u0438\u0439 \u043f\u0430\u0441\u0443\u0454 \u0456 \u0434\u043e \u0434\u0435\u0434\u043b\u0430\u0439\u043d\u0443, \u0456 \u0434\u043e \u043f\u043e\u0431\u0430\u0447\u0435\u043d\u043d\u044f.",
        "\u0421\u044c\u043e\u0433\u043e\u0434\u043d\u0456 \u043f\u0435\u0440\u0435\u043c\u043e\u0436\u0435 \u043d\u0435 \u043d\u0430\u0439\u0433\u0443\u0447\u043d\u0456\u0448\u0438\u0439, \u0430 \u0442\u043e\u0439, \u0445\u0442\u043e \u0432\u0447\u0430\u0441\u043d\u043e \u0432\u0438\u043c\u043a\u043d\u0435 \u0441\u043f\u043e\u0432\u0456\u0449\u0435\u043d\u043d\u044f.",
    ),
    "en": (
        "If someone says it will take five minutes, check whether they are hiding three more tasks behind their back.",
        "Do not rent space to someone else's chaos; your own already wants a separate room.",
        "If the plan falls apart, call it an intentional redesign and continue with confidence.",
        "Not every urgent message is urgent; sometimes it is merely someone else's anxiety with excellent Wi-Fi.",
        "Do not argue with absurdity before lunch; it has home-field advantage and knows the rules.",
        "Keep humor nearby; it is the only accessory that works for both deadlines and dates.",
        "Today the winner is not the loudest person, but the one who mutes notifications in time.",
    ),
    "ru": (
        "\u0415\u0441\u043b\u0438 \u043a\u0442\u043e-\u0442\u043e \u0441\u043a\u0430\u0436\u0435\u0442 \u00ab\u044d\u0442\u043e \u043d\u0430 \u043f\u044f\u0442\u044c \u043c\u0438\u043d\u0443\u0442\u00bb, \u043f\u0440\u043e\u0432\u0435\u0440\u044c\u0442\u0435, \u043d\u0435 \u0441\u043f\u0440\u044f\u0442\u0430\u043b \u043b\u0438 \u043e\u043d \u0437\u0430 \u0441\u043f\u0438\u043d\u043e\u0439 \u0435\u0449\u0451 \u0442\u0440\u0438 \u0437\u0430\u0434\u0430\u0447\u0438.",
        "\u041d\u0435 \u0431\u0435\u0440\u0438\u0442\u0435 \u0447\u0443\u0436\u043e\u0439 \u0445\u0430\u043e\u0441 \u0432 \u0430\u0440\u0435\u043d\u0434\u0443 \u2014 \u0432\u0430\u0448 \u0441\u043e\u0431\u0441\u0442\u0432\u0435\u043d\u043d\u044b\u0439 \u0441\u0435\u0433\u043e\u0434\u043d\u044f \u0438 \u0442\u0430\u043a \u043f\u0440\u043e\u0441\u0438\u0442 \u043e\u0442\u0434\u0435\u043b\u044c\u043d\u0443\u044e \u043a\u043e\u043c\u043d\u0430\u0442\u0443.",
        "\u0415\u0441\u043b\u0438 \u043f\u043b\u0430\u043d \u0440\u0430\u0441\u0441\u044b\u043f\u043b\u0435\u0442\u0441\u044f, \u043d\u0430\u0437\u043e\u0432\u0438\u0442\u0435 \u044d\u0442\u043e \u0430\u0432\u0442\u043e\u0440\u0441\u043a\u043e\u0439 \u0434\u0435\u043a\u043e\u043d\u0441\u0442\u0440\u0443\u043a\u0446\u0438\u0435\u0439 \u0438 \u043f\u0440\u043e\u0434\u043e\u043b\u0436\u0430\u0439\u0442\u0435 \u0441 \u0443\u0432\u0435\u0440\u0435\u043d\u043d\u044b\u043c \u0432\u0438\u0434\u043e\u043c.",
        "\u041d\u0435 \u043a\u0430\u0436\u0434\u043e\u0435 \u0441\u0440\u043e\u0447\u043d\u043e\u0435 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435 \u0434\u0435\u0439\u0441\u0442\u0432\u0438\u0442\u0435\u043b\u044c\u043d\u043e \u0441\u0440\u043e\u0447\u043d\u043e\u0435; \u0438\u043d\u043e\u0433\u0434\u0430 \u044d\u0442\u043e \u043f\u0440\u043e\u0441\u0442\u043e \u0447\u0443\u0436\u0430\u044f \u0442\u0440\u0435\u0432\u043e\u0433\u0430 \u0441 \u0445\u043e\u0440\u043e\u0448\u0438\u043c \u0438\u043d\u0442\u0435\u0440\u043d\u0435\u0442\u043e\u043c.",
        "\u041d\u0435 \u0441\u043f\u043e\u0440\u044c\u0442\u0435 \u0441 \u0430\u0431\u0441\u0443\u0440\u0434\u043e\u043c \u0434\u043e \u043e\u0431\u0435\u0434\u0430 \u2014 \u043e\u043d \u0438\u0433\u0440\u0430\u0435\u0442 \u043d\u0430 \u0441\u0432\u043e\u0451\u043c \u043f\u043e\u043b\u0435 \u0438 \u043b\u0443\u0447\u0448\u0435 \u0437\u043d\u0430\u0435\u0442 \u043f\u0440\u0430\u0432\u0438\u043b\u0430.",
        "\u0414\u0435\u0440\u0436\u0438\u0442\u0435 \u0440\u044f\u0434\u043e\u043c \u044e\u043c\u043e\u0440 \u2014 \u044d\u0442\u043e \u0435\u0434\u0438\u043d\u0441\u0442\u0432\u0435\u043d\u043d\u044b\u0439 \u0430\u043a\u0441\u0435\u0441\u0441\u0443\u0430\u0440, \u043f\u043e\u0434\u0445\u043e\u0434\u044f\u0449\u0438\u0439 \u0438 \u043a \u0434\u0435\u0434\u043b\u0430\u0439\u043d\u0443, \u0438 \u043a \u0441\u0432\u0438\u0434\u0430\u043d\u0438\u044e.",
        "\u0421\u0435\u0433\u043e\u0434\u043d\u044f \u043f\u043e\u0431\u0435\u0434\u0438\u0442 \u043d\u0435 \u0441\u0430\u043c\u044b\u0439 \u0433\u0440\u043e\u043c\u043a\u0438\u0439, \u0430 \u0442\u043e\u0442, \u043a\u0442\u043e \u0432\u043e\u0432\u0440\u0435\u043c\u044f \u043e\u0442\u043a\u043b\u044e\u0447\u0438\u0442 \u0443\u0432\u0435\u0434\u043e\u043c\u043b\u0435\u043d\u0438\u044f.",
    ),
}
_GENERATION_RETRY_DELAYS = (0, 30, 90)
_HOROSCOPE_BATCH_DAYS = 1
_DELIVERY_LOCK_STALE_MINUTES = 15
_FIRESTORE_TIMEOUT_SECONDS = 30
_DAILY_JOB_TIMEOUT_SECONDS = 10 * 60

_HOROSCOPE_TOPICS = (
    "clearing up a misunderstanding",
    "taking a break before you run out of steam",
    "adapting when plans change",
    "setting a boundary kindly",
    "trying an unfinished creative idea",
    "choosing what deserves your attention",
    "accepting a small gesture of help",
    "forming your own opinion",
    "learning from a small mistake",
    "enjoying something familiar",
    "dealing with impatience",
    "putting a feeling into words",
    "making room for curiosity",
    "leaving a minor disagreement unresolved for now",
    "changing a routine that no longer serves you",
    "noticing progress you have overlooked",
)


def _horoscope_topics_for_date(date_key: str) -> dict[str, str]:
    offset = datetime.fromisoformat(date_key).toordinal() % len(_HOROSCOPE_TOPICS)
    return {
        name: _HOROSCOPE_TOPICS[(offset + index) % len(_HOROSCOPE_TOPICS)]
        for index, name in enumerate(_HOROSCOPE_SIGNS["en"].values())
    }


def _localized(mapping: dict[str, str], lang: str) -> str:
    return mapping.get(lang, mapping["uk"])


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return None


async def _load_users(db: KarmaDB) -> list[dict[str, Any]]:
    return await get_all_users(db)


async def _store_share_text(db: KarmaDB, user_id: str | int, text: str, date_key: str) -> None:
    await update_user_fields(
        db,
        int(user_id),
        last_horoscope_share_text=text,
        last_horoscope_share_date=date_key,
    )


async def _mark_monthly_reminder_sent(db: KarmaDB, user_id: str | int, month_key: str) -> None:
    await update_user_fields(
        db,
        int(user_id),
        last_monthly_card_reminder_month=month_key,
    )


async def _get_cached_horoscope_payload(db: KarmaDB, date_key: str) -> dict[str, dict[str, str]] | None:
    def _read(conn: sqlite3.Connection) -> dict[str, dict[str, str]] | None:
        row = conn.execute(
            "SELECT payload_json FROM daily_horoscopes WHERE date_key = ?",
            (date_key,),
        ).fetchone()
        if not row or not row["payload_json"]:
            return None
        try:
            payload = json.loads(row["payload_json"])
            return payload if isinstance(payload, dict) else None
        except json.JSONDecodeError:
            return None

    return await asyncio.to_thread(db.run_read, _read)


async def _get_last_generation_error(db: KarmaDB, date_key: str) -> str | None:
    def _read(conn: sqlite3.Connection) -> str | None:
        row = conn.execute(
            "SELECT generation_error FROM daily_horoscopes WHERE date_key = ?",
            (date_key,),
        ).fetchone()
        if not row:
            return None
        error = row["generation_error"]
        return error if isinstance(error, str) and error.strip() else None

    return await asyncio.to_thread(db.run_read, _read)


async def _store_cached_horoscope_payload(
    db: KarmaDB,
    date_key: str,
    payload: dict[str, dict[str, str]],
    source: str = "gemini",
) -> None:
    version_id = horoscope_payload_version_id(payload)
    payload_json = json.dumps(payload, ensure_ascii=False)
    now_iso = datetime.utcnow().isoformat()

    def _tx(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            INSERT INTO horoscope_versions (date_key, version_id, payload_json, source, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(date_key, version_id) DO UPDATE SET
                payload_json = excluded.payload_json,
                source = excluded.source,
                created_at = excluded.created_at
            """,
            (date_key, version_id, payload_json, source, now_iso),
        )
        conn.execute(
            """
            INSERT INTO daily_horoscopes (
                date_key, source, payload_json, current_version_id, created_at,
                generation_error, preview_sent_at
            )
            VALUES (?, ?, ?, ?, ?, NULL, NULL)
            ON CONFLICT(date_key) DO UPDATE SET
                source = excluded.source,
                payload_json = excluded.payload_json,
                current_version_id = excluded.current_version_id,
                created_at = excluded.created_at,
                generation_error = NULL,
                preview_sent_at = NULL
            """,
            (date_key, source, payload_json, version_id, now_iso),
        )

    await asyncio.to_thread(db.run_tx, _tx)


def horoscope_payload_version_id(payload: dict[str, dict[str, str]]) -> str:
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:12]


async def ensure_current_horoscope_version(
    db: KarmaDB,
    date_key: str,
) -> str | None:
    now_iso = datetime.utcnow().isoformat()

    def _tx(conn: sqlite3.Connection) -> str | None:
        row = conn.execute(
            "SELECT payload_json, source FROM daily_horoscopes WHERE date_key = ?",
            (date_key,),
        ).fetchone()
        if not row or not row["payload_json"]:
            return None
        try:
            payload = json.loads(row["payload_json"])
        except json.JSONDecodeError:
            return None
        if not isinstance(payload, dict):
            return None
        version_id = horoscope_payload_version_id(payload)
        conn.execute(
            """
            INSERT INTO horoscope_versions (date_key, version_id, payload_json, source, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(date_key, version_id) DO UPDATE SET
                payload_json = excluded.payload_json,
                source = excluded.source,
                created_at = excluded.created_at
            """,
            (date_key, version_id, row["payload_json"], row["source"] or "gemini", now_iso),
        )
        conn.execute(
            "UPDATE daily_horoscopes SET current_version_id = ? WHERE date_key = ?",
            (version_id, date_key),
        )
        return version_id

    return await asyncio.to_thread(db.run_tx, _tx)


def build_admin_horoscope_preview(
    date_key: str,
    payload: dict[str, dict[str, str]],
) -> str:
    date_label = datetime.strptime(date_key, "%Y-%m-%d").strftime("%d.%m.%Y")
    horoscope = html.escape(payload.get("uk", {}).get("all", ""))
    fallback_note = (
        "⚠️ Це резервний варіант. Можеш спробувати згенерувати інший.\n"
        if payload == _build_emergency_horoscope_payload(date_key)
        else ""
    )
    return (
        "🔎 <b>Попередній перегляд гороскопу</b>\n\n"
        f"Дата: <b>{date_label}</b>\n"
        f"{fallback_note}"
        "Якщо все гаразд — нічого не натискай, цей варіант піде в розсилку о 09:00. "
        "Замінити його можна до 08:55.\n\n"
        f"🔮 <b>Кармічний гороскоп:</b>\n\n{horoscope}"
    )


def admin_horoscope_preview_kb(
    date_key: str,
    version_id: str | None = None,
    *,
    allow_regenerate: bool = True,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if version_id:
        rows.append(
            [
                InlineKeyboardButton(
                    text="✅ Використати цей варіант",
                    callback_data=f"{HOROSCOPE_SELECT_CALLBACK_PREFIX}:{date_key}:{version_id}",
                )
            ]
        )
    if allow_regenerate:
        regenerate_data = f"{HOROSCOPE_REGENERATE_CALLBACK_PREFIX}:{date_key}"
        if version_id:
            regenerate_data = f"{regenerate_data}:{version_id}"
        rows.append(
            [
                InlineKeyboardButton(
                    text="🔄 Згенерувати інший",
                    callback_data=regenerate_data,
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _claim_admin_preview(db: KarmaDB, date_key: str) -> bool:
    def _tx(conn: sqlite3.Connection) -> bool:
        row = conn.execute(
            "SELECT payload_json, preview_sent_at FROM daily_horoscopes WHERE date_key = ?",
            (date_key,),
        ).fetchone()
        if not row or not row["payload_json"] or row["preview_sent_at"]:
            return False
        conn.execute(
            "UPDATE daily_horoscopes SET preview_sent_at = ? WHERE date_key = ?",
            (datetime.utcnow().isoformat(), date_key),
        )
        return True

    return await asyncio.to_thread(db.run_tx, _tx)


async def _release_admin_preview_claim(db: KarmaDB, date_key: str) -> None:
    def _tx(conn: sqlite3.Connection) -> None:
        conn.execute(
            "UPDATE daily_horoscopes SET preview_sent_at = NULL WHERE date_key = ?",
            (date_key,),
        )

    await asyncio.to_thread(db.run_tx, _tx)


async def notify_admins_horoscope_preview(
    bot: Bot,
    db: KarmaDB,
    date_key: str,
    payload: dict[str, dict[str, str]],
) -> None:
    if not await _claim_admin_preview(db, date_key):
        return

    sent_count = 0
    for admin_id in _ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id,
                build_admin_horoscope_preview(date_key, payload),
                reply_markup=admin_horoscope_preview_kb(
                    date_key,
                    horoscope_payload_version_id(payload),
                ),
                parse_mode="HTML",
            )
            sent_count += 1
        except Exception as exc:
            logging.warning(
                "HOROSCOPE_ADMIN_PREVIEW_FAILED admin_id=%s error_type=%s error=%s",
                admin_id,
                type(exc).__name__,
                exc,
            )

    if sent_count == 0:
        await _release_admin_preview_claim(db, date_key)
    else:
        logging.info("HOROSCOPE_ADMIN_PREVIEW_SENT date_key=%s admins=%s", date_key, sent_count)

async def _notify_admins_local_horoscope(bot: Bot, date_key: str, reason: str) -> None:
    message = (
        "\u26a0\ufe0f \u0412\u0438\u043a\u043e\u0440\u0438\u0441\u0442\u0430\u043d\u043e \u043b\u043e\u043a\u0430\u043b\u044c\u043d\u0438\u0439 \u0433\u043e\u0440\u043e\u0441\u043a\u043e\u043f\n\n"
        f"\u0414\u0430\u0442\u0430: {date_key}\n"
        "Gemini \u043d\u0435 \u0437\u043c\u0456\u0433 \u0437\u0433\u0435\u043d\u0435\u0440\u0443\u0432\u0430\u0442\u0438 \u043d\u043e\u0432\u0438\u0439 \u0433\u043e\u0440\u043e\u0441\u043a\u043e\u043f, \u0442\u043e\u043c\u0443 \u0431\u043e\u0442 "
        "\u043f\u0435\u0440\u0435\u0439\u0448\u043e\u0432 \u043d\u0430 \u0430\u0432\u0430\u0440\u0456\u0439\u043d\u0438\u0439 \u043b\u043e\u043a\u0430\u043b\u044c\u043d\u0438\u0439 \u0442\u0435\u043a\u0441\u0442.\n\n"
        f"\u041f\u0440\u0438\u0447\u0438\u043d\u0430: {reason}"
    )
    for admin_id in _ADMIN_IDS:
        try:
            await bot.send_message(admin_id, message)
        except Exception as exc:
            logging.warning(
                "HOROSCOPE_ADMIN_ALERT_FAILED admin_id=%s error_type=%s error=%s",
                admin_id,
                type(exc).__name__,
                exc,
            )




async def _set_generation_error(db: KarmaDB, date_key: str, message: str, attempt: int) -> None:
    now_iso = datetime.utcnow().isoformat()

    def _tx(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            INSERT INTO daily_horoscopes (date_key, generation_error, generation_attempt, generation_failed_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(date_key) DO UPDATE SET
                generation_error = excluded.generation_error,
                generation_attempt = excluded.generation_attempt,
                generation_failed_at = excluded.generation_failed_at
            """,
            (date_key, message, int(attempt), now_iso),
        )

    try:
        await asyncio.to_thread(db.run_tx, _tx)
    except Exception as exc:
        logging.warning(
            "HOROSCOPE_GENERATION_ERROR_WRITE_FAILED date_key=%s error_type=%s error=%s",
            date_key,
            type(exc).__name__,
            exc,
        )


async def _claim_delivery(db: KarmaDB, date_key: str, now: datetime) -> bool:
    now_iso = now.isoformat()
    stale_before_iso = (now - timedelta(minutes=_DELIVERY_LOCK_STALE_MINUTES)).isoformat()

    def _tx(conn: sqlite3.Connection) -> bool:
        row = conn.execute(
            "SELECT delivery_completed_at, delivery_started_at FROM daily_horoscopes WHERE date_key = ?",
            (date_key,),
        ).fetchone()
        if row:
            if row["delivery_completed_at"]:
                return False
            started_at = row["delivery_started_at"]
            if started_at and isinstance(started_at, str) and started_at > stale_before_iso:
                return False
        conn.execute(
            """
            INSERT INTO daily_horoscopes (date_key, delivery_started_at, delivery_error)
            VALUES (?, ?, NULL)
            ON CONFLICT(date_key) DO UPDATE SET
                delivery_started_at = excluded.delivery_started_at,
                delivery_error = NULL
            """,
            (date_key, now_iso),
        )
        return True

    return await asyncio.to_thread(db.run_tx, _tx)


async def _mark_delivery_completed(db: KarmaDB, date_key: str, sent_count: int) -> None:
    now_iso = datetime.utcnow().isoformat()

    def _tx(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            INSERT INTO daily_horoscopes (
                date_key, delivery_completed_at, delivery_sent_count,
                delivery_error, delivery_started_at
            )
            VALUES (?, ?, ?, NULL, NULL)
            ON CONFLICT(date_key) DO UPDATE SET
                delivery_completed_at = excluded.delivery_completed_at,
                delivery_sent_count = excluded.delivery_sent_count,
                delivery_error = NULL,
                delivery_started_at = NULL
            """,
            (date_key, now_iso, int(sent_count)),
        )

    await asyncio.to_thread(db.run_tx, _tx)


async def _mark_delivery_error(db: KarmaDB, date_key: str, message: str) -> None:
    now_iso = datetime.utcnow().isoformat()

    def _tx(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            INSERT INTO daily_horoscopes (
                date_key, delivery_error, delivery_failed_at, delivery_started_at
            )
            VALUES (?, ?, ?, NULL)
            ON CONFLICT(date_key) DO UPDATE SET
                delivery_error = excluded.delivery_error,
                delivery_failed_at = excluded.delivery_failed_at,
                delivery_started_at = NULL
            """,
            (date_key, message, now_iso),
        )

    await asyncio.to_thread(db.run_tx, _tx)


def _build_horoscope_prompt(date_keys: list[str]) -> str:
    requests_str = "\n\n".join(
        f"DATE:{date_key}\n"
        + "\n".join(
            f"{key} ({name}): {topic}"
            for (key, name), topic in zip(
                _HOROSCOPE_SIGNS["en"].items(), _horoscope_topics_for_date(date_key).values()
            )
        )
        for date_key in date_keys
    )

    return (
        f"Generate daily horoscopes using these separate topic assignments for each date:\n{requests_str}\n\n"
        f"For each date, provide predictions in Ukrainian (uk), English (en), and Russian (ru). "
        f"Write warm, grounded daily horoscopes with a light mystical mood. For each sign, start from one recognizable human moment and give the reader a specific thought, choice, or small action. "
        f"Write one short sentence (roughly 12–22 words). Frame possibilities as possibilities, not guaranteed events. Gentle wit is welcome when natural, but no joke or twist is required. "
        f"Each sign must follow its own assigned topic in all three languages. Do not reuse another sign's topic or add a shared theme. Vary the settings, sentence openings, and takeaways. "
        f"Do not turn ordinary situations into metaphors about money, income, or profit. Avoid zodiac stereotypes and interchangeable motivational slogans. "
        f"Do not predict oddly specific events, invent surreal scenes or coincidences, or assume personal circumstances, a job, a relationship, or possessions. Do not mention illness, death, disasters, or promised financial outcomes. "
        f"Use natural local phrasing, informal singular «ти» / 'you' / «ты», and neutral gender. Match verbs to the singular pronoun (Ukrainian «ти можеш», never «ти можете») and do not mix formal and informal forms. "
        f"Keep the same scenario and takeaway for each sign across all three languages. "
        f"Good style examples (do not copy): «Якщо розмова зайде в глухий кут, одне просте запитання може зняти напругу». "
        f"«Коли план зміниться, почни з того, що ще залежить від тебе». "
        f"Before returning, silently check that all 12 situations are plausible and distinct, and replace any forced joke or vague advice. "
        f"Return only a JSON object keyed by the requested dates. Within each date, key the objects by language, then by the exact lowercase zodiac IDs shown above. "
        f"Each value is the forecast sentence only: no sign names, emojis, markup, or extra text."
    )


def _horoscope_response_schema(date_keys: list[str]) -> dict[str, Any]:
    def obj(properties: dict[str, Any]) -> dict[str, Any]:
        return {"type": "object", "properties": properties, "required": list(properties)}

    return obj({
        date: obj({
            lang: obj({key: {"type": "string"} for key in _HOROSCOPE_SIGNS[lang]})
            for lang in _HOROSCOPE_LANGS
        })
        for date in date_keys
    })


def _extract_language_block(raw_text: str, lang: str) -> str:
    headers = list(re.finditer(r"(?im)^[ \t#*]*LANG[ \t]*:[ \t]*(uk|en|ru)[ \t*]*$", raw_text))
    for index, header in enumerate(headers):
        if header[1].lower() == lang:
            end = headers[index + 1].start() if index + 1 < len(headers) else len(raw_text)
            return raw_text[header.end():end].strip()
    return ""


def _format_horoscope_line(lang: str, key: str, forecast: str) -> str:
    return f"{_ZODIAC_EMOJIS[key]} {_HOROSCOPE_SIGNS[lang][key]} — {forecast}"


def _build_keyed_language_payload(forecasts: dict[str, str], lang: str) -> dict[str, str]:
    signs = _HOROSCOPE_SIGNS[lang]
    if missing := signs.keys() - forecasts.keys():
        raise ValueError(f"Missing horoscope signs for {lang}: {', '.join(sorted(missing))}")
    if forecasts.keys() - signs.keys():
        raise ValueError(f"Unexpected horoscope sign keys for {lang}")

    payload = {}
    seen_texts: set[str] = set()
    for key in signs:
        forecast = forecasts[key]
        if not isinstance(forecast, str):
            raise ValueError(f"Invalid forecast text for {lang}/{key}")
        forecast = forecast.strip()
        if lang == "uk":
            forecast = re.sub(r"\b(ти)\s+можете\b", r"\1 можеш", forecast, flags=re.IGNORECASE)
        normalized = " ".join(forecast.casefold().split()).rstrip(".!?…")
        if not normalized or normalized in seen_texts:
            raise ValueError(f"Empty or repeated forecast for {lang}/{key}")
        seen_texts.add(normalized)
        payload[key] = _format_horoscope_line(lang, key, forecast)
    payload["all"] = "\n\n".join(payload.values())
    return payload


def _parse_structured_horoscope(raw_text: str, date_keys: list[str]) -> dict[str, dict[str, dict[str, str]]]:
    raw = json.loads(raw_text)
    if not isinstance(raw, dict) or raw.keys() != set(date_keys):
        raise ValueError("Unexpected dates in structured horoscope")
    results = {}
    for date, languages in raw.items():
        if not isinstance(languages, dict) or languages.keys() != set(_HOROSCOPE_LANGS):
            raise ValueError(f"Missing or unexpected languages for {date}")
        if any(not isinstance(forecasts, dict) for forecasts in languages.values()):
            raise ValueError(f"Invalid forecast sections for {date}")
        results[date] = {
            lang: _build_keyed_language_payload(languages[lang], lang)
            for lang in _HOROSCOPE_LANGS
        }
    return results


def _build_language_payload(block: str, lang: str) -> dict[str, str]:
    signs = _HOROSCOPE_SIGNS[lang]
    keys_by_name = {name.casefold(): key for key, name in signs.items()}
    if lang == "uk":
        # Accept occasional Russian spellings in headings, but display Ukrainian names.
        for key, name in _HOROSCOPE_SIGNS["ru"].items():
            keys_by_name.setdefault(name.casefold(), key)

    forecasts: dict[str, str] = {}
    for raw_line in block.splitlines():
        line = raw_line.strip()
        if not line or re.fullmatch(r"```(?:[a-zA-Z]+)?", line):
            continue
        line = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", line)
        line = re.sub(r"^(?:[♈-♓][\ufe0e\ufe0f]?\s*)+", "", line)
        match = re.fullmatch(r"([^:–—-]+?)\s*[-–—:]\s*(.+)", line)
        if not match:
            raise ValueError(f"Malformed horoscope line for {lang}")
        key = keys_by_name.get(match[1].strip(" *").casefold())
        if key is None:
            raise ValueError(f"Unknown horoscope sign for {lang}")
        if key in forecasts:
            raise ValueError(f"Duplicate horoscope sign {key} for {lang}")
        forecasts[key] = match[2]
    return _build_keyed_language_payload(forecasts, lang)

def _parse_multilang_horoscope(raw_text: str) -> dict[str, dict[str, str]]:
    payload: dict[str, dict[str, str]] = {}
    for lang in _HOROSCOPE_LANGS:
        block = _extract_language_block(raw_text, lang)
        if not block:
            raise ValueError(f"Missing horoscope block for {lang}")
        payload[lang] = _build_language_payload(block, lang)
    return payload


def _parse_batch_horoscope(
    raw_text: str,
    *,
    requested_dates: list[str] | None = None,
) -> dict[str, dict[str, dict[str, str]]]:
    raw_text = raw_text.replace("\r\n", "\n")
    headers = list(re.finditer(
        r"(?im)^[ \t#*]*(?:DATE[ \t]*:[ \t]*|DATE[ \t]+)(\d{4}-\d{2}-\d{2})[ \t:*]*$",
        raw_text,
    ))
    if not headers and requested_dates and len(requested_dates) == 1:
        # Only infer the date if the response starts with a language block.
        if re.match(r"(?i)\A[\s#*]*(?:```\w*\s+)?[ \t#*]*LANG[ \t]*:", raw_text):
            return {requested_dates[0]: _parse_multilang_horoscope(raw_text)}

    results: dict[str, dict[str, dict[str, str]]] = {}
    parse_error = None
    for index, header in enumerate(headers):
        date_key = header[1]
        end = headers[index + 1].start() if index + 1 < len(headers) else len(raw_text)
        try:
            results[date_key] = _parse_multilang_horoscope(raw_text[header.end():end])
        except ValueError as exc:
            parse_error = exc
            logging.warning("Failed to parse horoscope block for %s: %s", date_key, exc)
    if not results and parse_error is not None:
        raise parse_error
    return results


def _informalize_local_horoscope(text: str, lang: str) -> str:
    replacements = {
        "uk": {
            "Оберіть": "Обери",
            "зробіть": "зроби",
            "Не поспішайте": "Не поспішай",
            "Бережіть": "Бережи",
            "Довіртеся": "Довірся",
            "Не вимагайте": "Не вимагай",
            "Знайдіть": "Знайди",
            "від вас": "від тебе",
            "перевірте": "перевір",
            "Не беріть": "Не бери",
            "Не сперечайтеся": "Не сперечайся",
            "Тримайте": "Тримай",
        },
        "ru": {
            "Выберите": "Выбери",
            "сделайте": "сделай",
            "Не спешите": "Не спеши",
            "Берегите": "Береги",
            "Доверьтесь": "Доверься",
            "Не требуйте": "Не требуй",
            "Найдите": "Найди",
            "от вас": "от тебя",
            "проверьте": "проверь",
            "Не берите": "Не бери",
            "Не спорьте": "Не спорь",
            "Держите": "Держи",
            "ваш собственный": "твой собственный",
        },
    }
    for formal, informal in replacements.get(lang, {}).items():
        text = text.replace(formal, informal)
    return text


def _build_emergency_horoscope_payload(date_key: str) -> dict[str, dict[str, str]]:
    """Build a complete localized horoscope when the external model is unavailable."""
    date_seed = int(date_key.replace("-", ""))
    payload: dict[str, dict[str, str]] = {}

    for lang in _HOROSCOPE_LANGS:
        templates = _EMERGENCY_HOROSCOPE_TEMPLATES[lang]
        punchlines = _EMERGENCY_HOROSCOPE_PUNCHLINES[lang]
        options = templates + punchlines
        language_payload: dict[str, str] = {}
        lines: list[str] = []
        for index, sign_key in enumerate(_HOROSCOPE_SIGNS[lang]):
            advice = options[(date_seed * 3 + index * 5) % len(options)]
            advice = _informalize_local_horoscope(advice, lang)
            line = _format_horoscope_line(lang, sign_key, advice)
            language_payload[sign_key] = line
            lines.append(line)

        language_payload["all"] = "\n\n".join(lines)
        payload[lang] = language_payload

    return payload



async def _get_or_generate_horoscope_payload(
    db: KarmaDB,
    tarot_model: Any,
    date_key: str,
    fallback_model: Any | None = None,
    bot: Bot | None = None,
    *,
    generate_if_missing: bool = True,
    allow_local_fallback: bool = True,
    generation_attempt_limit: int | None = None,
    force_regenerate: bool = False,
) -> dict[str, dict[str, str]] | None:
    # Attempt to get from cache first
    try:
        cached = await _get_cached_horoscope_payload(db, date_key)
    except Exception as exc:
        logging.warning(
            "HOROSCOPE_CACHE_READ_FAILED date_key=%s error_type=%s error=%s",
            date_key,
            type(exc).__name__,
            exc,
        )
        return None
    if cached and not force_regenerate:
        return cached

    if not generate_if_missing:
        try:
            last_error = await _get_last_generation_error(db, date_key)
        except Exception as exc:
            logging.warning(
                "HOROSCOPE_GENERATION_ERROR_READ_FAILED date_key=%s error_type=%s error=%s",
                date_key,
                type(exc).__name__,
                exc,
            )
            last_error = None
        last_error = last_error or "No generated horoscope was ready by delivery time"
        payload = _build_emergency_horoscope_payload(date_key)
        logging.warning(
            "HOROSCOPE_LOCAL_FALLBACK_USED date_key=%s last_error=%s",
            date_key,
            last_error,
        )
        try:
            await _store_cached_horoscope_payload(
                db,
                date_key,
                payload,
                source="local_fallback",
            )
        except Exception as exc:
            logging.warning(
                "HOROSCOPE_LOCAL_FALLBACK_CACHE_FAILED date_key=%s error_type=%s error=%s",
                date_key,
                type(exc).__name__,
                exc,
            )
        if bot is not None:
            await _notify_admins_local_horoscope(bot, date_key, last_error)
        return payload

    # Generate only the requested day to keep Gemini response size and memory bounded.
    logging.info("Generating batch horoscopes starting from %s", date_key)
    
    start_dt = datetime.strptime(date_key, "%Y-%m-%d")
    batch_dates = []
    for i in range(_HOROSCOPE_BATCH_DAYS):
        target_dt = start_dt + timedelta(days=i)
        t_key = target_dt.strftime("%Y-%m-%d")
        # Check if already cached (optional but good for efficiency)
        if i > 0:
            try:
                existing = await _get_cached_horoscope_payload(db, t_key)
            except Exception as exc:
                logging.warning(
                    "HOROSCOPE_CACHE_READ_FAILED date_key=%s error_type=%s error=%s",
                    t_key,
                    type(exc).__name__,
                    exc,
                )
                return None
            if existing:
                continue
        
        batch_dates.append(t_key)

    if not batch_dates:
        try:
            return await _get_cached_horoscope_payload(db, date_key)
        except Exception as exc:
            logging.warning(
                "HOROSCOPE_CACHE_READ_FAILED date_key=%s error_type=%s error=%s",
                date_key,
                type(exc).__name__,
                exc,
            )
            return None

    model_candidates = [tarot_model]
    if fallback_model is not None and fallback_model is not tarot_model:
        model_candidates.append(fallback_model)

    last_error = ""
    retry_delays = _GENERATION_RETRY_DELAYS
    if generation_attempt_limit is not None:
        retry_delays = retry_delays[:max(1, generation_attempt_limit)]

    for attempt, delay_seconds in enumerate(retry_delays, start=1):
        if delay_seconds:
            await asyncio.sleep(delay_seconds)

        model = model_candidates[min(attempt - 1, len(model_candidates) - 1)]
        attempt_dates = batch_dates if attempt == 1 else [date_key]
        prompt = _build_horoscope_prompt(attempt_dates)
        model_name = getattr(model, "model_name", type(model).__name__)
        logging.info(
            "Horoscope generation attempt=%s model=%s dates=%s",
            attempt,
            model_name,
            ",".join(attempt_dates),
        )

        try:
            response = await generate_content(
                model,
                prompt,
                allow_fallback=False,
                generation_config={
                    "response_mime_type": "application/json",
                    "response_schema": _horoscope_response_schema(attempt_dates),
                },
            )
            raw_text = getattr(response, "text", "").strip()
            if not raw_text:
                raise ValueError("Gemini returned empty batch text")

            batch_results = (
                _parse_structured_horoscope(raw_text, attempt_dates)
                if raw_text.startswith("{")
                else _parse_batch_horoscope(raw_text, requested_dates=attempt_dates)
            )
            if not batch_results:
                raise ValueError("Could not parse any dates from batch")
            if date_key not in batch_results:
                raise ValueError(f"Generated batch does not contain current date {date_key}")

            for res_date, res_payload in batch_results.items():
                await _store_cached_horoscope_payload(db, res_date, res_payload)

            return batch_results[date_key]
        except Exception as exc:
            last_error = str(exc)
            logging.error(
                "Batch horoscope generation attempt %s failed model=%s error_type=%s error=%s",
                attempt,
                model_name,
                type(exc).__name__,
                exc,
            )
            await _set_generation_error(db, date_key, last_error, attempt)

            timeout_error = isinstance(exc, asyncio.TimeoutError) or any(
                marker in last_error.lower()
                for marker in ("deadline exceeded", "timed out", "timeout")
            )
            if timeout_error:
                logging.error(
                    "HOROSCOPE_GENERATION_TIMEOUT date_key=%s model=%s; using local fallback",
                    date_key,
                    model_name,
                )
                break

            if "high memory pressure" in last_error.lower():
                logging.error(
                    "HOROSCOPE_GENERATION_SKIPPED_MEMORY_PRESSURE date_key=%s; using local fallback",
                    date_key,
                )
                break

            if "User location is not supported" in last_error:
                logging.error(
                    "GEMINI_LOCATION_UNSUPPORTED date_key=%s model=%s; using local fallback",
                    date_key,
                    model_name,
                )
                break

    if not allow_local_fallback:
        logging.warning(
            "HOROSCOPE_PREGENERATION_DEFERRED date_key=%s last_error=%s",
            date_key,
            last_error,
        )
        return None

    payload = _build_emergency_horoscope_payload(date_key)
    logging.warning(
        "HOROSCOPE_LOCAL_FALLBACK_USED date_key=%s last_error=%s",
        date_key,
        last_error,
    )
    try:
        await _store_cached_horoscope_payload(
            db,
            date_key,
            payload,
            source="local_fallback",
        )
    except Exception as exc:
        logging.warning(
            "HOROSCOPE_LOCAL_FALLBACK_CACHE_FAILED date_key=%s error_type=%s error=%s",
            date_key,
            type(exc).__name__,
            exc,
        )
    if bot is not None:
        await _notify_admins_local_horoscope(bot, date_key, last_error)
    return payload


async def send_monthly_card_reminders(bot: Bot, db: KarmaDB):
    logging.info("Starting monthly card reminder broadcast")

    tz = pytz.timezone("Europe/Kyiv")
    now = datetime.now(tz)
    today = now.date()
    month_key = now.strftime("%Y-%m")
    users = await _load_users(db)

    count = 0
    for user_data in users:
        user_id = str(user_data["user_id"])
        lang = user_data.get("language", "uk")

        last_daily_card_date = _parse_date(user_data.get("last_daily_card_date"))
        last_reminder_month = user_data.get("last_monthly_card_reminder_month")

        if not last_daily_card_date:
            continue
        if last_reminder_month == month_key:
            continue

        days_since_last_card = (today - last_daily_card_date.date()).days
        if days_since_last_card < 30:
            continue

        try:
            await bot.send_message(
                chat_id=user_id,
                text=_localized(_MONTHLY_REMINDER_TEXT, lang),
                reply_markup=main_menu_kb(lang),
                parse_mode="HTML",
            )
            await _mark_monthly_reminder_sent(db, user_id, month_key)
            count += 1
            await asyncio.sleep(0.1)
        except TelegramForbiddenError:
            pass
        except Exception as exc:
            logging.error("Monthly reminder send failed for %s: %s", user_id, exc)

    logging.info("Monthly card reminders sent to %s users", count)


async def _send_daily_horoscope(
    bot: Bot,
    db: KarmaDB,
    tarot_model: Any,
    fallback_model: Any | None = None,
):
    logging.info("Starting daily horoscope generation and broadcast")

    tz = pytz.timezone("Europe/Kyiv")
    now = datetime.now(tz)
    
    # Тільки якщо вже пізніше 09:00 ранку
    if now.hour < 9:
        return

    today_date = now.strftime("%d.%m")
    today_key = now.strftime("%Y-%m-%d")


    claimed = await _claim_delivery(db, today_key, now)
    if not claimed:
        logging.info("Daily horoscope delivery already completed or currently locked for %s", today_key)
        return

    count = 0

    try:
        payload = await _get_or_generate_horoscope_payload(
            db,
            tarot_model,
            today_key,
            fallback_model,
            bot,
            generate_if_missing=False,
        )
        if not payload:
            await _mark_delivery_error(db, today_key, "Horoscope payload is unavailable")
            return

        me = await bot.get_me()
        bot_link = f"https://t.me/{me.username}" if me.username else None
        users = await _load_users(db)

        for user_data in users:
            user_id = str(user_data["user_id"])
            lang = user_data.get("language", "uk")
            if lang not in payload:
                lang = "uk"
            if user_data.get("horoscope_enabled", True) is False:
                continue
            if user_data.get("last_horoscope_share_date") == today_key:
                continue

            zodiac_pref = user_data.get("zodiac_sign", "all")
            lang_payload = payload[lang]
            text_to_send = lang_payload.get(zodiac_pref, lang_payload["all"])
            title = _localized(_HOROSCOPE_TITLE, lang).format(date=today_date)
            final_message = f"{title}\n\n{text_to_send}"
            if bot_link:
                final_message = f"{final_message}\n\n{_localized(_HOROSCOPE_SOURCE, lang).format(link=bot_link)}"

            try:
                await bot.send_message(chat_id=user_id, text=final_message, parse_mode="HTML")
                await log_chat_message(db, int(user_id), "bot", final_message)
                await _store_share_text(db, user_id, final_message, today_key)
                await bot.send_message(
                    chat_id=user_id,
                    text=_localized(_HOROSCOPE_FOLLOWUP, lang),
                    reply_markup=main_menu_kb(lang),
                    parse_mode="HTML",
                )
                count += 1
                await asyncio.sleep(0.1)
            except TelegramForbiddenError:
                continue
            except Exception as exc:
                logging.error("Horoscope send failed for %s: %s", user_id, exc)

        await _mark_delivery_completed(db, today_key, count)
    except asyncio.CancelledError:
        try:
            await asyncio.wait_for(
                _mark_delivery_error(db, today_key, "Daily horoscope job timed out"),
                timeout=_FIRESTORE_TIMEOUT_SECONDS + 5,
            )
        except Exception as exc:
            logging.warning(
                "HOROSCOPE_TIMEOUT_UNLOCK_FAILED error_type=%s error=%s",
                type(exc).__name__,
                exc,
            )
        raise
    except Exception as exc:
        await _mark_delivery_error(db, today_key, str(exc))
        raise

    logging.info("Daily horoscope sent to %s users", count)


async def _prepare_daily_horoscope(
    bot: Bot,
    db: KarmaDB,
    tarot_model: Any,
    fallback_model: Any | None = None,
) -> None:
    tz = pytz.timezone("Europe/Kyiv")
    now = datetime.now(tz)
    date_key = now.strftime("%Y-%m-%d")
    logging.info("Starting horoscope pregeneration for %s", date_key)

    payload = await _get_or_generate_horoscope_payload(
        db,
        tarot_model,
        date_key,
        fallback_model,
        allow_local_fallback=45 <= now.minute < 55,
        generation_attempt_limit=2 if fallback_model is not None else 1,
    )
    if payload:
        logging.info("HOROSCOPE_PREGENERATION_READY date_key=%s", date_key)
        await notify_admins_horoscope_preview(bot, db, date_key, payload)
    else:
        logging.warning("HOROSCOPE_PREGENERATION_NOT_READY date_key=%s", date_key)


async def prepare_daily_horoscope(
    bot: Bot,
    db: KarmaDB,
    tarot_model: Any,
    fallback_model: Any | None = None,
) -> None:
    try:
        await asyncio.wait_for(
            _prepare_daily_horoscope(bot, db, tarot_model, fallback_model),
            timeout=_DAILY_JOB_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        logging.error(
            "HOROSCOPE_PREGENERATION_JOB_TIMEOUT timeout_seconds=%s",
            _DAILY_JOB_TIMEOUT_SECONDS,
        )
    except Exception:
        logging.exception("HOROSCOPE_PREGENERATION_JOB_FAILED")


async def regenerate_daily_horoscope(
    db: KarmaDB,
    tarot_model: Any,
    date_key: str,
    fallback_model: Any | None = None,
) -> dict[str, dict[str, str]] | None:
    tz = pytz.timezone("Europe/Kyiv")
    now = datetime.now(tz)
    regeneration_deadline = now.replace(hour=8, minute=55, second=0, microsecond=0)
    if date_key != now.strftime("%Y-%m-%d") or now >= regeneration_deadline:
        raise ValueError("Цей гороскоп уже не можна змінити: розсилка почалася або дата минула.")

    payload = await _get_or_generate_horoscope_payload(
        db,
        tarot_model,
        date_key,
        fallback_model,
        allow_local_fallback=False,
        generation_attempt_limit=2 if fallback_model is not None else 1,
        force_regenerate=True,
    )
    if payload:
        await _claim_admin_preview(db, date_key)
    return payload


async def select_daily_horoscope_version(
    db: KarmaDB,
    date_key: str,
    version_id: str,
    admin_id: int,
) -> None:
    tz = pytz.timezone("Europe/Kyiv")
    now = datetime.now(tz)
    if date_key != now.strftime("%Y-%m-%d") or now.hour >= 9:
        raise ValueError("Цей гороскоп уже не можна змінити: розсилка почалася або дата минула.")

    now_iso = datetime.utcnow().isoformat()

    def _tx(conn: sqlite3.Connection) -> None:
        horoscope_row = conn.execute(
            "SELECT delivery_started_at, delivery_completed_at FROM daily_horoscopes WHERE date_key = ?",
            (date_key,),
        ).fetchone()
        version_row = conn.execute(
            "SELECT payload_json, source FROM horoscope_versions WHERE date_key = ? AND version_id = ?",
            (date_key, version_id),
        ).fetchone()
        if not version_row:
            raise LookupError("Збережену версію гороскопу не знайдено.")
        if horoscope_row and (horoscope_row["delivery_started_at"] or horoscope_row["delivery_completed_at"]):
            raise ValueError("Розсилка вже почалася, тому змінити гороскоп неможливо.")
        try:
            payload = json.loads(version_row["payload_json"])
        except json.JSONDecodeError:
            payload = None
        if not isinstance(payload, dict):
            raise LookupError("Збережена версія гороскопу пошкоджена.")
        conn.execute(
            """
            INSERT INTO daily_horoscopes (
                date_key, payload_json, source, current_version_id, selected_by_admin, selected_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(date_key) DO UPDATE SET
                payload_json = excluded.payload_json,
                source = excluded.source,
                current_version_id = excluded.current_version_id,
                selected_by_admin = excluded.selected_by_admin,
                selected_at = excluded.selected_at
            """,
            (
                date_key,
                version_row["payload_json"],
                version_row["source"] or "gemini",
                version_id,
                int(admin_id),
                now_iso,
            ),
        )

    await asyncio.to_thread(db.run_tx, _tx)


async def send_daily_horoscope(
    bot: Bot,
    db: KarmaDB,
    tarot_model: Any,
    fallback_model: Any | None = None,
):
    try:
        await asyncio.wait_for(
            _send_daily_horoscope(bot, db, tarot_model, fallback_model),
            timeout=_DAILY_JOB_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        logging.error(
            "HOROSCOPE_JOB_TIMEOUT timeout_seconds=%s",
            _DAILY_JOB_TIMEOUT_SECONDS,
        )
    except Exception:
        logging.exception("HOROSCOPE_JOB_FAILED")
