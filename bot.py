
import requests
import os
import json

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

API_URL = "https://api.lapka.help/v1/regions/lutsk/queues/3.1"
CHANNEL = "@svitlo_ludyn_so"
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

    print("Отримання даних API: 1/1")
    print("Час початку запиту:", datetime.now(KYIV).isoformat())

    try:
        response = requests.get(
            API_URL,
            headers=headers,
            timeout=20,
            allow_redirects=False
        )

        print("API HTTP:", response.status_code)
        print("\n=== Діагностика API ===")
        print("Час отримання:", datetime.now(KYIV).isoformat())
        print("Тривалість HTTP-запиту:", response.elapsed.total_seconds(), "сек")

        for header in (
            "Date",
            "Age",
            "Cache-Control",
            "ETag",
            "Last-Modified",
            "CF-Cache-Status",
            "X-Cache",
            "Via"
        ):
            print(f"{header}: {response.headers.get(header, 'відсутній')}")

        print("=======================\n")

        if response.status_code in (401, 403):
            raise RuntimeError("Помилка авторизації API")

        if response.status_code == 429:
            raise RuntimeError("Перевищено ліміт запитів API")

        if response.status_code != 200:
            raise RuntimeError(
                f"Помилка API: HTTP {response.status_code}"
            )

        data = response.json()

        if not isinstance(data, dict):
            raise ValueError("Некоректна відповідь API")

        if not all(
            key in data
            for key in ("region", "operator", "queue")
        ):
            raise ValueError("Неповна відповідь API")

        return data

    except (requests.RequestException, ValueError) as error:
        raise RuntimeError(
            f"Помилка отримання API: {type(error).__name__}"
        ) from None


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


def format_time(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def get_current_slot(date, now):
    if date == now.date():
        return (now.hour * 60 + now.minute) // 30

    return 0


def create_message(date, slots, updated, changed, now=None):
    if now is None:
        now = datetime.now(KYIV)

    title = (
        "Оновлений графік відключень"
        if changed else
        "Графік відключень"
    )

    date_label = (
        f"{date.day} {MONTHS[date.month - 1]} "
        f"{date.year} р. ({WEEKDAYS[date.weekday()]})"
    )

    lines = [
        title,
        f"📅 {date_label}",
        "Черга: 3.1",
        ""
    ]

    is_today = date == now.date()
    current_minutes = now.hour * 60 + now.minute
    intervals = []

    start = 0

    for i in range(1, len(slots) + 1):
        if i == len(slots) or slots[i] != slots[start]:

            if slots[start]:
                start_minutes = start * 30
                end_minutes = i * 30

                if not is_today or end_minutes > current_minutes:
                    start_time = format_time(start_minutes)
                    end_time = format_time(end_minutes)

                    interval = f"🔴 {start_time}–{end_time}"

                    if (
                        is_today
                        and start_minutes <= current_minutes < end_minutes
                    ):
                        interval += " (триває за графіком)"

                    intervals.append(interval)

            start = i

    if intervals:
        lines.extend(intervals)

    elif is_today and any(slots):
        lines.append(
            "🟢 До кінця доби відключення не заплановані."
        )

    else:
        lines.append(
            "🟢 Погодинні відключення не заплановані."
        )

    lines.append("")

    if any(slots):
        lines.append(
            f"⏳ Загалом за добу: {sum(slots) / 2:g} год"
        )

    lines.append(f"🕒 Останнє оновлення: {updated}")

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


def send_viber(message, token, sender_id):
    try:
        response = requests.post(
            "https://chatapi.viber.com/pa/post",
            headers={"X-Viber-Auth-Token": token},
            json={"auth_token": token, "from": sender_id,
                  "type": "text", "text": message},
            timeout=30
        )
        if not response.ok:
            raise RuntimeError(f"Помилка Viber: HTTP {response.status_code}")
        if response.json().get("status") != 0:
            raise RuntimeError("Viber не підтвердив публікацію")
    except (requests.RequestException, ValueError):
        raise RuntimeError("Помилка запиту Viber") from None


def publish(message, sender):
    print(message)
    if sender is None:
        print("Тестовий режим. Повідомлення не надіслано.")
        return False
    sender(message)
    print("Повідомлення надіслано")
    return True


def check_emergency(operator, state, sender, persist):
    emergency = operator.get("hasEmergency")

    if not isinstance(emergency, bool):
        print("Аварійний статус невідомий")
        return

    previous = state.get("_emergency")

    print("Аварійний режим:", emergency)

    if previous == emergency:
        return

    if previous is None and not emergency:
        if sender:
            state["_emergency"] = False
            persist()

        return

    if emergency:
        message = (
            "⚠️ Аварійний режим\n\n"
            "Волиньобленерго повідомляє про аварійний режим.\n\n"
            "Можливі відключення поза графіком.\n"
            "Застосування ГАВ до Лудинської ОС не підтверджено.\n\n"
            "Джерело: Лапка Світла"
        )

    else:
        message = (
            "ℹ️ Аварійний режим\n\n"
            "За даними сервісу, аварійний режим "
            "Волиньобленерго більше не активний.\n\n"
            "Джерело: Лапка Світла"
        )

    if publish(message, sender):
        state["_emergency"] = emergency
        persist()


def select_schedule(official, cached, lapka, updated, healthy):
    # Never replace a known official schedule with conflicting Lapka data.
    if official is not None:
        if cached is not None:
            old = datetime.fromisoformat(cached["updated"])
            new = datetime.fromisoformat(official["updated"])
            if new < old or (new == old and official["slots"] != cached["slots"]):
                return cached, "Збережений офіційний: відхилено стару або суперечливу версію"
        return official, "Офіційний" if healthy else "Офіційний архів; стан монітора не підтверджено"
    if cached is not None:
        return cached, "Збережений офіційний; Лапка не перезаписує"
    if lapka is not None:
        return {"slots": lapka, "updated": updated, "source": "lapka"}, "Резерв: Лапка, офіційного графіка ще немає"
    return None, "Немає графіка"


def main():
    api_key = os.environ.get("LAPKA_API_KEY")
    token = os.environ.get("TELEGRAM_BOT_TOKEN")

    dry_run = "--dry-run" in __import__("sys").argv
    state = load_state()
    errors = []
    queue, operator = {}, {}
    try:
        data = get_data(api_key) if api_key else None
        if not data:
            raise RuntimeError("Не задано LAPKA_API_KEY")
        region, operator, queue = (data[k] for k in ("region", "operator", "queue"))
        if not all(isinstance(x, dict) for x in (region, operator, queue)):
            raise ValueError("Некоректна структура Лапки")
        if region.get("todayDateIso") != datetime.now(KYIV).date().isoformat() or region.get("slug") != "lutsk" or queue.get("id") != "3.1":
            raise ValueError("Некоректна дата, регіон або черга")
        updated = operator.get("updatedAt") or region.get("updatedAt") or "невідомо"
    except (RuntimeError, ValueError, TypeError) as error:
        print("Лапка недоступна:", error)
        errors.append("Лапка недоступна")
        queue, operator, updated = {}, {}, "невідомо"
    now = datetime.now(KYIV)
    today = now.date()
    try:
        from official_source import get_official_schedules
        official = get_official_schedules(now)
    except (requests.RequestException, ValueError, RuntimeError) as error:
        print("Офіційне джерело недоступне:", error)
        official = {}
        errors.append("Офіційне джерело недоступне")
    # A failed status request is not evidence of a failed monitor.
    healthy = None
    try:
        r = requests.get(
            "https://api.github.com/repos/my-igor-v/volyn-energy-monitor/actions/workflows/monitor.yml/runs",
            params={"status": "success", "branch": "main", "per_page": 1},
            headers={"Accept": "application/vnd.github+json", "Cache-Control": "no-cache"},
            timeout=10,
            allow_redirects=False
        )
        print("GitHub API HTTP:", r.status_code)
        for header in ("X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset", "Retry-After", "Age"):
            print(f"{header}: {r.headers.get(header, 'відсутній')}")
        if r.status_code != 200:
            raise RuntimeError(f"GitHub API HTTP {r.status_code}")
        runs = r.json()["workflow_runs"]
        if not isinstance(runs, list):
            raise ValueError("Некоректний список запусків")
        if not runs:
            healthy = False
            print("Монітор: успішних запусків не знайдено")
        else:
            last = datetime.fromisoformat(runs[0]["updated_at"].replace("Z", "+00:00"))
            age = (datetime.now(KYIV) - last).total_seconds()
            print("Монітор: останній успішний запуск:", last.astimezone(KYIV).isoformat())
            print("Монітор: вік запуску, сек:", round(age))
            if age < 0:
                raise ValueError("Час запуску в майбутньому")
            healthy = age <= 900
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, RuntimeError) as error:
        print("ПОПЕРЕДЖЕННЯ: статус монітора невідомий:", type(error).__name__, str(error))
    if healthy is False:
        errors.append("Монітор: немає успішного запуску за останні 15 хв")
    elif healthy is True:
        print("Монітор: працездатність підтверджено")
    else:
        print("Монітор: перевірка статусу недоступна; захист графіків активний")

    viber_token = os.environ.get("VIBER_CHANNEL_TOKEN")
    viber_id = os.environ.get("VIBER_SENDER_ID")
    channels = []
    if token:
        channels.append(("Telegram", state, lambda message: send_telegram(message, token)))
    if viber_token and viber_id:
        channels.append(("Viber", state.setdefault("_viber", {}),
                         lambda message: send_viber(message, viber_token, viber_id)))
    elif viber_token or viber_id or os.environ.get("GITHUB_ACTIONS") == "true":
        errors.append("Viber: неповні налаштування")
    if not token and os.environ.get("GITHUB_ACTIONS") == "true":
        errors.append("Telegram: відсутній токен")
    if not channels:
        channels.append(("Тест", state, None))

    if dry_run:
        channels = [(name, history, None) for name, history, sender in channels]

    def persist():
        if not dry_run:
            save_state(state)

    for name, history, sender in channels:
        print(f"\nАварійний режим: {name}")
        try:
            check_emergency(operator, history, sender, persist)
        except RuntimeError as error:
            errors.append(f"{name}: {error}")

    received = 0

    for day, offset in [("today", 0), ("tomorrow", 1)]:
        print(f"\nПеревірка: {day}")

        date = today + timedelta(days=offset)
        key = date.isoformat()

        lapka = convert_slots(queue.get(f"{day}Slots"))
        if lapka is not None and queue.get(f"{day}OffMinutes") != sum(lapka)*30:
            lapka = None
        cache = state.setdefault("_official", {})
        chosen, reason = select_schedule(official.get(key), cache.get(key), lapka, updated, healthy)
        print("Вибір:", reason)
        if chosen is None:
            continue
        if chosen["source"] == "official" and cache.get(key) != chosen:
            cache[key] = chosen
            persist()
        slots = chosen["slots"]
        display_updated = chosen["updated"]
        if chosen["source"] == "official":
            display_updated = datetime.fromisoformat(display_updated).strftime("%H:%M")

        received += 1

        for name, history, sender in channels:
            print(f"Канал: {name}")
            try:
                previous_slots = history.get(key)

                if previous_slots == slots:
                    print("Графік не змінився")
                    continue

                if (
                    date == today
                    and isinstance(previous_slots, list)
                    and len(previous_slots) == 48
                ):
                    current_slot = get_current_slot(date, now)

                    if previous_slots[current_slot:] == slots[current_slot:]:
                        print(
                            "Змінилися лише минулі відключення. "
                            "Публікація не потрібна."
                        )

                        if sender:
                            history[key] = slots
                            persist()

                        continue

                message = create_message(
                    date,
                    slots,
                    display_updated,
                    changed=key in history,
                    now=now
                )

                if publish(message, sender):
                    history[key] = slots
                    persist()

            except RuntimeError as error:
                errors.append(f"{name}: {error}")


    print(f"\nОтримано графіків: {received}/2")

    for error in errors:
        print("ПОМИЛКА:", error)

    if received == 0 or errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
