
import requests
import pytesseract
import platform
import re
import os
import json
import time

from PIL import Image, ImageOps
from io import BytesIO
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

BASE_URL = "https://api-voe-poweron.inneti.net"
CHANNEL = "@svitlo_ambukiv"
STATE_FILE = Path("state.json")
KYIV = ZoneInfo("Europe/Kyiv")

MAX_ATTEMPTS = 3
RETRY_DELAY = 10

HEADERS = {
    "Accept": "application/ld+json",
    "Origin": "https://voe-poweron.inneti.net",
    "Referer": "https://voe-poweron.inneti.net/"
}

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

if platform.system() == "Windows":
    pytesseract.pytesseract.tesseract_cmd = (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    )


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


def recognize_text(image, area):
    cropped = image.crop(area)
    cropped = ImageOps.grayscale(cropped)
    cropped = ImageOps.autocontrast(cropped)

    cropped = cropped.resize(
        (cropped.width * 3, cropped.height * 3),
        Image.Resampling.LANCZOS
    )

    return pytesseract.image_to_string(
        cropped,
        lang="eng",
        config="--psm 7 -c tessedit_char_whitelist=0123456789.:",
        timeout=30
    ).strip()


def download_schedule(day):
    response = requests.get(
        BASE_URL + "/api/options",
        params={"option_key": f"pw_gpv_image_{day}"},
        headers=HEADERS,
        timeout=15
    )

    print("API HTTP:", response.status_code)
    print("API Content-Type:", response.headers.get("Content-Type"))
    print("API розмір:", len(response.content), "байт")

    response.raise_for_status()

    data = response.json()

    items = data.get("hydra:member", [])

    if not items or not items[0].get("value"):
        print("Відповідь API:", repr(response.text[:300]))
        raise ValueError("API не повернув графік")

    image_url = BASE_URL + items[0]["value"]

    print("Зображення:", image_url)

    response = requests.get(
        image_url,
        timeout=15
    )

    print("Зображення HTTP:", response.status_code)
    print("Зображення Content-Type:", response.headers.get("Content-Type"))
    print("Зображення розмір:", len(response.content), "байт")

    response.raise_for_status()

    try:
        image = Image.open(BytesIO(response.content))
        image.load()

    except Exception:
        print("Початок відповіді:", repr(response.content[:150]))
        raise ValueError("Отриманий файл не є коректним зображенням")

    return image


def get_schedule(day, expected_date):
    image = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        print(f"Спроба {attempt}/{MAX_ATTEMPTS}")

        try:
            image = download_schedule(day)
            break

        except Exception as error:
            print("Помилка завантаження:", str(error))

            if attempt < MAX_ATTEMPTS:
                print(f"Повтор через {RETRY_DELAY} секунд")
                time.sleep(RETRY_DELAY)

    if image is None:
        print("Не вдалося отримати графік")
        return None

    print("Розмір зображення:", image.size)

    if abs(image.width / image.height - 1088 / 1399) > 0.01:
        print("Невідомий формат зображення")
        return None

    image = image.convert("RGB")
    image = image.resize((1088, 1399))

    date_text = recognize_text(
        image, (97, 98, 230, 130)
    )

    update_text = recognize_text(
        image, (228, 130, 395, 156)
    )

    print("Розпізнана дата:", date_text)
    print("Розпізнане оновлення:", update_text)

    date_match = re.fullmatch(
        r"\d{2}\.\d{2}\.\d{4}", date_text
    )

    update_match = re.fullmatch(
        r"(\d{2}:\d{2})\s*(\d{2}\.\d{2}\.\d{4})",
        update_text
    )

    if not date_match or not update_match:
        print("Не вдалося розпізнати дату або час")
        return None

    schedule_date = datetime.strptime(
        date_match.group(), "%d.%m.%Y"
    ).date()

    updated = datetime.strptime(
        update_match.group(1) + " " + update_match.group(2),
        "%H:%M %d.%m.%Y"
    )

    if schedule_date != expected_date:
        print("Графік неактуальний:", schedule_date)
        print("Очікувана дата:", expected_date)
        return None

    slots = []

    for y in [428, 982]:
        for i in range(24):
            x = round(129 + i * 40.4)
            r, g, b = image.getpixel((x, y))

            if 35 < r < 100 and 70 < g < 140 and 100 < b < 180:
                slots.append(1)

            elif 150 < r < 220 and 160 < g < 230 and 170 < b < 240:
                slots.append(0)

            else:
                print("Невідомий колір:", x, y, (r, g, b))
                return None

    return {
        "date": schedule_date,
        "updated": updated.strftime("%H:%M, %d.%m.%Y"),
        "slots": slots
    }


def format_time(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def create_message(schedule, changed):
    date = schedule["date"]
    slots = schedule["slots"]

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
        f"🕒 Графік станом на {schedule['updated']}",
        "",
        "Джерело: Волиньобленерго",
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


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    state = load_state()
    today = datetime.now(KYIV).date()

    errors = False
    received = 0

    for day, offset in [("today", 0), ("tomorrow", 1)]:

        print(f"\nПеревірка: {day}")

        try:
            schedule = get_schedule(
                day, today + timedelta(days=offset)
            )

            if schedule is None:
                continue

            received += 1

            key = schedule["date"].isoformat()
            slots = schedule["slots"]

            if state.get(key) == slots:
                print("Графік не змінився")
                continue

            message = create_message(
                schedule,
                changed=key in state
            )

            print(message)

            if not token:
                print("Тестовий режим. Повідомлення не надіслано.")
                continue

            send_telegram(message, token)

            state[key] = slots
            save_state(state)

            print("Повідомлення надіслано")

        except Exception as error:
            print("Помилка:", type(error).__name__)
            errors = True

    print(f"\nОтримано актуальних графіків: {received}/2")

    if received == 0 or errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
