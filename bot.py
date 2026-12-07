
import requests
import os
import json
import time

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

API_URL = "https://api.lapka.help/v1/regions/lutsk/queues/3.1"
CHANNEL = "@svitlo_ambukiv"
STATE_FILE = Path("state.json")
KYIV = ZoneInfo("Europe/Kyiv")

MONTHS = [
    "січня", "лютого", "березня",
    "квітня", "травня", "червня",
    "липня", "серпня", "вересня",
    "жовтня", "листопада", "грудня"
]

WEEKDAYS = [
    "понеділок", "вівторок", "середа",
    "четвер", "п’ятниця", "субота", "неділя"
]


def load_state():
    if STATE_FILE.exists():
        return json.loads(
            STATE_FILE.read_text(encoding="utf-8")
        )

    return {}


def save_state(state):
    temp = STATE_FILE.with_suffix(".tmp")

    temp.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    temp.replace(STATE_FILE)


def get_data(api_key):
    headers = {
        "X-API-Key": api_key,
        "Accept": "application/json"
    }

    for attempt in range(1, 4):
        print(f"Спроба отримання API: {attempt}/3")

        try:
            response = requests.get(
                API_URL,
                headers=headers,
                timeout=20
            )

            print("API HTTP:", response.status_code)

            if response.status_code in (401, 403):
                raise RuntimeError("Помилка авторизації API")

            response.raise_for_status()

            data = response.json()

            if not isinstance(data, dict):
                raise ValueError("Некоректна відповідь API")

            if not all(
                key in data
                for key in ("region", "operator", "queue")
            ):
                raise ValueError("Неповна відповідь API")

            return data

        except RuntimeError:
            raise

        except (requests.RequestException, ValueError) as error:
            print("Помилка API:", type(error).__name__)

            if attempt < 3:
                time.sleep(10)

    raise RuntimeError("Не вдалося отримати графіки")



def convert_slots(raw_slots):
    if not isinstance(raw_slots, list):
        return None

    if len(raw_slots) == 24:
        mapping = {
            "on": [0, 0],
            "off": [1, 1],
            "first-half-off": [1, 0],
            "second-half-off": [0, 1]
        }

        slots = []

        for slot in raw_slots:
            if slot not in mapping:
                print("Невідомий статус:", slot)
                return None

            slots.extend(mapping[slot])

        return slots

    if len(raw_slots) == 48:
        if any(slot not in ("on", "off") for slot in raw_slots):
            return None

        return [
            1 if slot == "off" else 0
            for slot in raw_slots
        ]

    return None

    if not isinstance(raw_slots, list):
        return None

    if len(raw_slots) not in (24, 48):
        return None

    if any(slot not in ("on", "off") for slot in raw_slots):
        return None

    slots = []

    for slot in raw_slots:
        value = 1 if slot == "off" else 0

        if len(raw_slots) == 24:
            slots.extend([value, value])
        else:
            slots.append(value)

    return slots


def format_time(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def create_message(date, slots, updated, changed):
    title = (
        "⚡ Амбуків | Оновлений графік відключень"
        if changed else
        "⚡ Амбуків | Графік відключень"
    )

    date_label = (
        f"{date.day} {MONTHS[date.month - 1]} "
        f"{date.year} р. ({WEEKDAYS[date.weekday()]})"
    )

    lines = [
        title,
        "",
        f"📅 {date_label}",
        "",
        "Черга: 3.1",
        ""
    ]

    if not any(slots):
        lines.append(
            "🟢 Погодинні відключення не заплановані."
        )

    else:
        start = 0

        for i in range(1, len(slots) + 1):
            if i == len(slots) or slots[i] != slots[start]:

                start_time = format_time(start * 30)
                end_time = format_time(i * 30)

                status = "🔴" if slots[start] else "🟢"

                text = (
                    "без світла" if slots[start]
                    else "зі світлом"
                )

                lines.append(
                    f"{status} {start_time}–{end_time} — {text}"
                )

                start = i

        lines.extend([
            "",
            f"⏳ Загалом без світла: {sum(slots) / 2:g} год"
        ])

    lines.extend([
        "",
        f"🕒 Оновлення даних сервісу: {updated}",
        "",
        "Джерело: Волиньобленерго через Лапка Світла",
        "",
        "Графік може змінюватися."
    ])

    return "\n".join(lines)


def send_telegram(message, token):
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": CHANNEL,
                "text": message
            },
            timeout=30
        )

        if not response.ok:
            raise RuntimeError(
                f"Помилка Telegram: HTTP {response.status_code}"
            )

        if not response.json().get("ok"):
            raise RuntimeError("Telegram не підтвердив надсилання")

    except requests.RequestException:
        raise RuntimeError(
            "Помилка з'єднання з Telegram"
        ) from None


def publish(message, token):
    print(message)

    if not token:
        print("Тестовий режим. Повідомлення не надіслано.")
        return False

    send_telegram(message, token)
    print("Повідомлення надіслано")

    return True


def check_emergency(operator, state, token):
    emergency = operator.get("hasEmergency")

    if not isinstance(emergency, bool):
        print("Аварійний статус невідомий")
        return

    previous = state.get("_emergency")

    print("Аварійний режим:", emergency)

    if previous == emergency:
        return

    if previous is None and not emergency:
        if token:
            state["_emergency"] = False
            save_state(state)

        return

    if emergency:
        message = (
            "⚠️ Амбуків | Аварійний режим\n\n"
            "Волиньобленерго повідомляє про аварійний режим.\n\n"
            "Можливі відключення поза графіком.\n"
            "Застосування ГАВ до Амбукова не підтверджено.\n\n"
            "Джерело: Лапка Світла"
        )

    else:
        message = (
            "ℹ️ Амбуків | Аварійний режим\n\n"
            "За даними сервісу, аварійний режим "
            "Волиньобленерго більше не активний.\n\n"
            "Джерело: Лапка Світла"
        )

    if publish(message, token):
        state["_emergency"] = emergency
        save_state(state)


def main():
    api_key = os.environ.get("LAPKA_API_KEY")
    token = os.environ.get("TELEGRAM_BOT_TOKEN")

    if not api_key:
        raise RuntimeError("Не задано LAPKA_API_KEY")

    state = load_state()
    data = get_data(api_key)

    region = data["region"]
    operator = data["operator"]
    queue = data["queue"]

    print("Дані черги:")
    print(json.dumps(queue, ensure_ascii=False, indent=2))

    today = datetime.now(KYIV).date()

    if region.get("todayDateIso") != today.isoformat():
        raise RuntimeError("API повернув неактуальну дату")

    if region.get("slug") != "lutsk":
        raise RuntimeError("Неправильний регіон")

    if queue.get("id") != "3.1":
        raise RuntimeError("Неправильна черга")

    updated = (
        operator.get("updatedAt")
        or region.get("updatedAt")
        or "невідомо"
    )

    check_emergency(operator, state, token)

    received = 0

    for day, offset in [("today", 0), ("tomorrow", 1)]:
        print(f"\nПеревірка: {day}")

        date = today + timedelta(days=offset)
        key = date.isoformat()

        slots = convert_slots(
            queue.get(f"{day}Slots")
        )

        if slots is None:
            print("Графік відсутній або неповний")
            continue

        
        expected_minutes = queue.get(f"{day}OffMinutes")

        if expected_minutes != sum(slots) * 30:
            print("Помилка: тривалість відключень не збігається")
            continue

        received += 1


        if state.get(key) == slots:
            print("Графік не змінився")
            continue

        message = create_message(
            date,
            slots,
            updated,
            changed=key in state
        )

        if publish(message, token):
            state[key] = slots
            save_state(state)

    print(f"\nОтримано графіків: {received}/2")

    if received == 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
