import requests
from PIL import Image
from io import BytesIO

BASE_URL = "https://api-voe-poweron.inneti.net"

HEADERS = {
    "Accept": "application/ld+json",
    "Origin": "https://voe-poweron.inneti.net",
    "Referer": "https://voe-poweron.inneti.net/"
}


def get_schedule(day):
    response = requests.get(
        BASE_URL + "/api/options",
        params={"option_key": f"pw_gpv_image_{day}"},
        headers=HEADERS,
        timeout=30
    )

    response.raise_for_status()
    items = response.json().get("hydra:member", [])

    if not items or not items[0].get("value"):
        print("Графік відсутній")
        return

    image_url = BASE_URL + items[0]["value"]
    response = requests.get(image_url, timeout=30)
    response.raise_for_status()

    image = Image.open(BytesIO(response.content))
    image = image.convert("RGB")
    image = image.resize((1088, 1399))

    print("Зображення:", image_url)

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
                return

    def format_time(minutes):
        return f"{minutes // 60:02d}:{minutes % 60:02d}"

    start = 0

    for i in range(1, len(slots) + 1):
        if i == len(slots) or slots[i] != slots[start]:

            start_time = format_time(start * 30)
            end_time = format_time(i * 30)

            text = "🔴 Без світла" if slots[start] else "🟢 Зі світлом"

            print(f"{text}: {start_time}–{end_time}")

            start = i

    print(f"Загалом без світла: {sum(slots) / 2:g} год")


print("\nГРАФІК НА СЬОГОДНІ")
get_schedule("today")

print("\nГРАФІК НА ЗАВТРА")
get_schedule("tomorrow")