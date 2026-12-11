
import requests

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

KYIV = ZoneInfo("Europe/Kyiv")

OFFICIAL_URL = (
    "https://raw.githubusercontent.com/"
    "my-igor-v/volyn-energy-monitor/"
    "main/archive/schedules.json"
)


def get_official_schedules(now=None):
    if now is None:
        now = datetime.now(KYIV)

    response = requests.get(
        OFFICIAL_URL,
        params={"t": int(now.timestamp())},
        headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache"
        },
        timeout=15,
        allow_redirects=False
    )

    response.raise_for_status()

    if response.status_code != 200:
        raise RuntimeError("Некоректна відповідь GitHub")

    data = response.json()

    if not isinstance(data, dict):
        raise ValueError("Некоректний формат schedules.json")

    result = {}

    for offset in (0, 1):
        date = now.date() + timedelta(days=offset)
        key = date.isoformat()

        item = data.get(key)

        if not isinstance(item, dict):
            continue

        if item.get("date") != key:
            continue

        if item.get("queue") != "3.1":
            continue

        slots = item.get("slots")

        if not isinstance(slots, list) or len(slots) != 48:
            continue

        if any(type(slot) is not int or slot not in (0, 1)
               for slot in slots):
            continue

        if item.get("off_minutes") != sum(slots) * 30:
            continue

        try:
            updated = datetime.fromisoformat(item["updated"])

            if updated.tzinfo is None:
                updated = updated.replace(tzinfo=KYIV)
            else:
                updated = updated.astimezone(KYIV)

        except (KeyError, ValueError, TypeError):
            continue

        if updated > now:
            continue

        result[key] = {
            "date": key,
            "slots": slots,
            "updated": updated.isoformat(),
            "off_minutes": sum(slots) * 30,
            "source": "official"
        }

    return result


if __name__ == "__main__":
    import json

    schedules = get_official_schedules()

    print(json.dumps(
        schedules,
        ensure_ascii=False,
        indent=2
    ))
