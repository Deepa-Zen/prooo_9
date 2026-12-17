"""Daily weather and news brief, with a readable email. Standard library only."""
import getpass
import html
import json
import os
import re
import smtplib
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from html.parser import HTMLParser

CITY = os.getenv("CITY") or "Coimbatore"
IST = timezone(timedelta(hours=5, minutes=30))
GROQ_URL = "https://api.groq.com/openai/v1"
PREFERRED_MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
FEEDS = {
    "International News": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "Indian News": "https://www.thehindu.com/news/national/feeder/default.rss",
}


class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def clean_html(value):
    parser = TextOnly()
    parser.feed(value or "")
    return re.sub(r"\s+", " ", html.unescape(" ".join(parser.parts))).strip()


def fetch(url, payload=None, headers=None, timeout=25):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url, data=data,
        headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/json",
                 **(headers or {})},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def weather():
    query = urllib.parse.urlencode({"name": CITY, "count": 1})
    geo = json.loads(fetch(f"https://geocoding-api.open-meteo.com/v1/search?{query}"))
    place = geo["results"][0]
    query = urllib.parse.urlencode({
        "latitude": place["latitude"], "longitude": place["longitude"],
        "current": "temperature_2m,relative_humidity_2m,wind_speed_10m",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "auto", "forecast_days": 1,
    })
    data = json.loads(fetch(f"https://api.open-meteo.com/v1/forecast?{query}"))
    current, daily = data["current"], data["daily"]
    return {
        "city": place.get("name", CITY),
        "temperature": current["temperature_2m"],
        "humidity": current["relative_humidity_2m"],
        "wind": current["wind_speed_10m"],
        "minimum": daily["temperature_2m_min"][0],
        "maximum": daily["temperature_2m_max"][0],
        "rain_chance": daily["precipitation_probability_max"][0],
    }


def news(url, limit=2):
    root = ET.fromstring(fetch(url))
    items = root.findall("./channel/item")[:limit]
    if not items:
        raise ValueError("no news items in feed")
    result = []
    for item in items:
        title = clean_html(item.findtext("title", ""))
        link = item.findtext("link", "").strip()
        description = clean_html(item.findtext("description", ""))
        if not description:
            description = title
        result.append({"title": title, "link": link, "source_text": description[:1800]})
    return result


def groq_key():
    key = os.getenv("GROQ_API_KEY")
    if key:
        return key
    if os.getenv("GITHUB_ACTIONS"):
        return ""
    return getpass.getpass("Groq API key (hidden, Enter to skip): ").strip()


def explain(weather_data, news_data):
    key = groq_key()
    if not key:
        return None
    model_list = json.loads(fetch(
        f"{GROQ_URL}/models", headers={"Authorization": f"Bearer {key}"}
    ))["data"]
    active = [m["id"] for m in model_list
              if m.get("active", True)
              and not any(x in m["id"] for x in ("whisper", "guard", "tts", "embed"))]
    models = [m for m in PREFERRED_MODELS if m in active]
    models.extend(m for m in active if m not in models)
    if not models:
        return None

    system = (
        "You are a friendly Daily News and Weather Assistant. Turn the supplied data into "
        "simple, clear English for a beginner. Explain current temperature, humidity, wind, "
        "today's low/high, rain chance, and give one practical weather suggestion. For every "
        "news item, explain what happened and why it matters in short sentences. For Indian "
        "news, name a state or place only when the supplied title/source text supports it. "
        "Use only supplied facts. Never guess missing details, add outside facts, or change "
        "the headline. Keep every original headline and URL unchanged. Add a short note if "
        "the source does not provide enough detail. Return only a JSON object with keys "
        "weather_summary (string), weather_tip (string), international (array of objects), "
        "and indian (array of objects). Each news object must have summary and importance "
        "string fields. Use a warm, natural reporter's voice, concise wording, no Markdown."
    )
    user = {"weather": weather_data, "international_news": news_data["International News"],
            "indian_news": news_data["Indian News"]}
    for model in models[:4]:
        try:
            raw = fetch(
                f"{GROQ_URL}/chat/completions",
                {"model": model,
                 "messages": [{"role": "system", "content": system},
                              {"role": "user", "content": json.dumps(user)}],
                 "max_completion_tokens": 1600,
                 "response_format": {"type": "json_object"}},
                {"Authorization": f"Bearer {key}"}, timeout=50,
            )
            result = json.loads(json.loads(raw)["choices"][0]["message"]["content"])
            if (isinstance(result.get("weather_summary"), str)
                    and isinstance(result.get("weather_tip"), str)
                    and isinstance(result.get("international"), list)
                    and isinstance(result.get("indian"), list)):
                return result
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError):
            continue
    return None


def fallback_explanations(weather_data, news_data):
    chance = weather_data["rain_chance"] or 0
    if chance >= 50:
        tip = "Rain is likely today, so carry an umbrella when you go out."
    elif weather_data["maximum"] >= 33:
        tip = "It may feel hot later. Drink water and try to stay in the shade."
    else:
        tip = "The forecast shows a low chance of rain. Enjoy your day, and check again before travelling."
    result = {"weather_summary": (
        f"It is {weather_data['temperature']}°C in {weather_data['city']} now, with "
        f"{weather_data['humidity']}% humidity and winds at {weather_data['wind']} km/h. "
        f"Today is expected to range from {weather_data['minimum']}°C to "
        f"{weather_data['maximum']}°C, with a {chance}% chance of rain."
    ), "weather_tip": tip}
    for key, group in (("international", "International News"), ("indian", "Indian News")):
        result[key] = [{"summary": item["source_text"],
                        "importance": "The source feed does not provide more context."}
                       for item in news_data[group]]
    return result


def safe_url(value):
    return value if value.startswith(("https://", "http://")) else ""


def render_email(report_date, weather_data, news_data, explanations):
    text = [f"DAILY BRIEF | {report_date} IST | {weather_data['city']}", "",
            "WEATHER", explanations["weather_summary"],
            f"Suggestion: {explanations['weather_tip']}"]
    sections = []
    for group, key, emoji in (("International News", "international", "🌍"),
                              ("Indian News", "indian", "🇮🇳")):
        cards = []
        text.extend(["", group.upper()])
        summaries = explanations.get(key, [])
        for index, item in enumerate(news_data[group]):
            explanation = summaries[index] if index < len(summaries) else {}
            summary = explanation.get("summary") or item["source_text"]
            importance = explanation.get("importance") or "See the linked report for more detail."
            text.extend([f"• {item['title']}", summary, f"Why it matters: {importance}", item["link"], ""])
            link = safe_url(item["link"])
            title = html.escape(item["title"])
            title_html = (f'<a href="{html.escape(link, quote=True)}" style="color:#1459a6;'
                          f'text-decoration:none">{title}</a>' if link else title)
            cards.append(
                '<div style="padding:14px 16px;margin:10px 0;background:#fff;border:1px solid #e5eaf0;'
                'border-radius:10px">'
                f'<div style="font-size:16px;font-weight:700;line-height:1.45">{title_html}</div>'
                f'<p style="margin:9px 0;color:#344054;line-height:1.55">{html.escape(summary)}</p>'
                f'<p style="margin:0;color:#667085;font-size:13px;line-height:1.5">'
                f'<strong>Why it matters:</strong> {html.escape(importance)}</p></div>'
            )
        sections.append(
            f'<h2 style="font-size:19px;color:#172b4d;margin:28px 0 10px">{emoji} '
            f'{html.escape(group)}</h2>' + "".join(cards)
        )

    weather_html = (
        '<div style="padding:16px;background:#eef6ff;border-radius:10px;color:#243b53;line-height:1.7">'
        f'<p style="margin:0 0 8px">{html.escape(explanations["weather_summary"])}</p>'
        f'<p style="margin:0"><strong>Suggestion:</strong> '
        f'{html.escape(explanations["weather_tip"])}</p></div>'
    )
    body = (
        '<html><body style="margin:0;background:#f4f6f8;font-family:Arial,Helvetica,sans-serif;color:#243042">'
        '<div style="max-width:680px;margin:20px auto;padding:24px;background:#fff;border-radius:14px">'
        f'<h1 style="font-size:24px;margin:0 0 5px;color:#172b4d">📰 Your Daily Brief</h1>'
        f'<p style="margin:0 0 22px;color:#667085">{html.escape(report_date)} IST · '
        f'{html.escape(weather_data["city"])}</p>'
        '<h2 style="font-size:19px;color:#172b4d">🌤️ Weather</h2>'
        f'{weather_html}{"".join(sections)}'
        '<p style="margin-top:28px;color:#98a2b3;font-size:11px">Weather: Open-Meteo. '
        'International headlines: BBC. Indian headlines: The Hindu.</p></div></body></html>'
    )
    return "\n".join(text).strip(), body


def send_email(plain, body, report_date, city):
    sender = os.getenv("GMAIL_SENDER") or input("Gmail address: ").strip()
    receiver = os.getenv("GMAIL_RECEIVER") or input("Email recipient: ").strip()
    password = os.getenv("GMAIL_APP_PASSWORD")
    if not password:
        if os.getenv("GITHUB_ACTIONS"):
            raise RuntimeError("Set GMAIL_SENDER, GMAIL_RECEIVER, and GMAIL_APP_PASSWORD GitHub secrets.")
        password = getpass.getpass("Gmail App Password (hidden): ")

    message = EmailMessage()
    message["Subject"] = f"Daily News & Weather Brief - {city} - {report_date}"
    message["From"], message["To"] = sender, receiver
    message.set_content(plain)
    message.add_alternative(body, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30,
                          context=ssl.create_default_context()) as server:
        server.login(sender, password.replace(" ", ""))
        server.send_message(message)
    print(f"Email sent to {receiver}")


def main():
    failed = 0
    weather_data = None
    try:
        weather_data = weather()
    except Exception as error:
        failed += 1
        weather_error = str(error)

    news_data = {}
    for group, url in FEEDS.items():
        try:
            news_data[group] = news(url)
        except Exception as error:
            failed += 1
            news_data[group] = []
            news_data[group + " error"] = str(error)

    if weather_data is None:
        weather_data = {"city": CITY, "temperature": "-", "humidity": "-", "wind": "-",
                        "minimum": "-", "maximum": "-", "rain_chance": "-"}
    explanations = explain(weather_data, news_data) or fallback_explanations(weather_data, news_data)
    if weather_data["temperature"] == "-":
        explanations["weather_summary"] = f"Weather data is unavailable right now: {weather_error}"
        explanations["weather_tip"] = "Please check a local forecast before making weather-related plans."
    for group in FEEDS:
        if group + " error" in news_data:
            explanations["international" if group == "International News" else "indian"] = []

    report_date = datetime.now(IST).strftime("%d %b %Y, %I:%M %p")
    plain, body = render_email(report_date, weather_data, news_data, explanations)
    print(plain)
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as file:
            file.write(plain + "\n")
    send_email(plain, body, report_date, weather_data["city"])
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
