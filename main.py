import os
import requests
import json
from datetime import datetime
import anthropic

# ============================================================
# CONFIGURAZIONE — questi valori vengono da Render (variabili)
# ============================================================
FOOTBALL_API_KEY = os.environ.get("FOOTBALL_API_KEY")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

FOOTBALL_API_URL = "https://v3.football.api-sports.io"

# ============================================================
# STEP 1 — Prendi le partite di oggi da tutto il mondo
# ============================================================
def get_todays_fixtures():
    today = datetime.now().strftime("%Y-%m-%d")
    headers = {"x-apisports-key": FOOTBALL_API_KEY}
    
    response = requests.get(
        f"{FOOTBALL_API_URL}/fixtures",
        headers=headers,
        params={"date": today}
    )
    data = response.json()
    fixtures = data.get("response", [])
    print(f"[INFO] Trovate {len(fixtures)} partite oggi ({today})")
    return fixtures

# ============================================================
# STEP 2 — Filtra solo le partite con quote disponibili
# ============================================================
def filter_good_fixtures(fixtures):
    good = []
    for f in fixtures:
        teams = f.get("teams", {})
        league = f.get("league", {})
        fixture = f.get("fixture", {})
        
        home = teams.get("home", {}).get("name", "")
        away = teams.get("away", {}).get("name", "")
        league_name = league.get("name", "")
        country = league.get("country", "")
        fixture_id = fixture.get("id")
        status = fixture.get("status", {}).get("short", "")
        
        # Prendi solo partite non ancora iniziate
        if status in ["NS", "TBD"] and home and away and fixture_id:
            good.append({
                "id": fixture_id,
                "home": home,
                "away": away,
                "league": league_name,
                "country": country,
                "date": fixture.get("date", ""),
                "has_odds": False
            })
    
    print(f"[INFO] Partite valide (non ancora iniziate): {len(good)}")
    return good

# ============================================================
# STEP 3 — Prendi statistiche e quote per ogni partita
# ============================================================
def get_fixture_stats(fixture_id):
    headers = {"x-apisports-key": FOOTBALL_API_KEY}
    
    odds_resp = requests.get(
        f"{FOOTBALL_API_URL}/odds",
        headers=headers,
        params={"fixture": fixture_id}
    )
    odds_data = odds_resp.json().get("response", [])
    
    odds_summary = {}
    has_odds = False
    
    if odds_data:
        bookmakers = odds_data[0].get("bookmakers", [])
        if bookmakers:
            bets = bookmakers[0].get("bets", [])
            for bet in bets:
                if bet.get("name") == "Match Winner":
                    values = bet.get("values", [])
                    if values:
                        has_odds = True
                        for val in values:
                            odds_summary[val["value"]] = float(val["odd"])
    
    return {"odds": odds_summary, "has_odds": has_odds}

# ============================================================
# STEP 4 — Chiedi a Claude di analizzare e scegliere 3 partite
# ============================================================
def analyze_with_claude(fixtures_with_stats):
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    
    partite_testo = ""
    for i, f in enumerate(fixtures_with_stats):
        odds = f.get("odds", {})
        quota_1 = odds.get("Home", "N/D")
        quota_x = odds.get("Draw", "N/D")
        quota_2 = odds.get("Away", "N/D")
        
        partite_testo += f"""
Partita {i+1}:
- Casa: {f['home']} vs Trasferta: {f['away']}
- Campionato: {f['league']} ({f['country']})
- Quote: 1={quota_1} | X={quota_x} | 2={quota_2}
"""

    prompt = f"""Sei un esperto analista di scommesse calcistiche con 20 anni di esperienza.
Hai davanti a te le partite di calcio di oggi con le relative quote.

Il tuo compito è:
1. Analizzare tutte le partite
2. Scegliere ESATTAMENTE 3 partite dove l'esito è più prevedibile statisticamente
3. Per ogni partita scegli l'esito migliore tra: 1 (vince casa), X (pareggio), 2 (vince trasferta), Over 2.5, Under 2.5, Goal, No Goal
4. Scegli partite con quota tra 1.40 e 2.50

Ecco le partite disponibili oggi:
{partite_testo}

Rispondi SOLO con questo formato JSON esatto, senza nessun testo prima o dopo:
{{
  "schedina": [
    {{
      "partita": "Nome Casa vs Nome Trasferta",
      "campionato": "Nome campionato (Paese)",
      "esito": "1 / X / 2 / Over 2.5 / Under 2.5 / Goal / No Goal",
      "quota": 1.75,
      "confidenza": 72,
      "motivazione": "Breve spiegazione in italiano (max 20 parole)"
    }},
    {{
      "partita": "...",
      "campionato": "...",
      "esito": "...",
      "quota": 0.0,
      "confidenza": 0,
      "motivazione": "..."
    }},
    {{
      "partita": "...",
      "campionato": "...",
      "esito": "...",
      "quota": 0.0,
      "confidenza": 0,
      "motivazione": "..."
    }}
  ],
  "quota_totale": 0.0,
  "messaggio": "Un breve commento sulla schedina di oggi in italiano"
}}"""

    message = client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=1000,
        messages=[{"role": "user", "content": prompt}]
    )
    
    risposta = message.content[0].text.strip()
    print(f"[INFO] Risposta Claude ricevuta")
    
    if "```json" in risposta:
        risposta = risposta.split("```json")[1].split("```")[0].strip()
    elif "```" in risposta:
        risposta = risposta.split("```")[1].split("```")[0].strip()
    
    return json.loads(risposta)

# ============================================================
# STEP 5 — Manda la schedina su Telegram
# ============================================================
def send_telegram(schedina_data):
    oggi = datetime.now().strftime("%d/%m/%Y")
    
    schedina = schedina_data.get("schedina", [])
    quota_totale = schedina_data.get("quota_totale", 0)
    messaggio_claude = schedina_data.get("messaggio", "")
    
    testo = f"🎯 *SCHEDINA DEL GIORNO — {oggi}*\n"
    testo += "━━━━━━━━━━━━━━━━━━━━\n\n"
    
    for i, evento in enumerate(schedina, 1):
        partita = evento.get("partita", "")
        campionato = evento.get("campionato", "")
        esito = evento.get("esito", "")
        quota = evento.get("quota", 0)
        confidenza = evento.get("confidenza", 0)
        motivazione = evento.get("motivazione", "")
        
        testo += f"*{i}. {partita}*\n"
        testo += f"🏆 {campionato}\n"
        testo += f"📌 Esito: *{esito}*\n"
        testo += f"💰 Quota: *{quota}*\n"
        testo += f"📊 Confidenza AI: *{confidenza}%*\n"
        testo += f"💡 _{motivazione}_\n\n"
    
    testo += "━━━━━━━━━━━━━━━━━━━━\n"
    testo += f"💎 *Quota combinata: {quota_totale}*\n\n"
    testo += f"🤖 _{messaggio_claude}_\n\n"
    testo += "⚠️ _Gioca responsabilmente. Questo è solo un'analisi AI._"
    
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": testo,
        "parse_mode": "Markdown"
    }
    
    resp = requests.post(url, json=payload)
    if resp.status_code == 200:
        print("[INFO] ✅ Schedina inviata su Telegram!")
    else:
        print(f"[ERRORE] Telegram: {resp.text}")

# ============================================================
# MAIN — Tutto parte da qui
# ============================================================
def main():
    print("=" * 50)
    print(f"🚀 Avvio analisi schedina — {datetime.now()}")
    print("=" * 50)
    
    fixtures = get_todays_fixtures()
    
    if not fixtures:
        send_telegram({
            "schedina": [],
            "quota_totale": 0,
            "messaggio": "Nessuna partita trovata oggi. Riprova domani!"
        })
        return
    
    good_fixtures = filter_good_fixtures(fixtures)
    
    if len(good_fixtures) < 3:
        print("[WARN] Meno di 3 partite valide trovate")
    
    print("[INFO] Recupero quote partite...")
    fixtures_with_stats = []
    for f in good_fixtures:
        stats = get_fixture_stats(f["id"])
        f.update(stats)
        if f.get("has_odds", False):
            fixtures_with_stats.append(f)
    
    print(f"[INFO] Partite con quote disponibili: {len(fixtures_with_stats)}")
    
    if len(fixtures_with_stats) < 3:
        print("[WARN] Meno di 3 partite con quote trovate")
        send_telegram({
            "schedina": [],
            "quota_totale": 0,
            "messaggio": f"Solo {len(fixtures_with_stats)} partite con quote trovate oggi. Riprova domani!"
        })
        return
    
    print("[INFO] Analisi con Claude AI in corso...")
    schedina_data = analyze_with_claude(fixtures_with_stats)
    
    quote = [e.get("quota", 1) for e in schedina_data.get("schedina", [])]
    quota_combinata = round(quote[0] * quote[1] * quote[2], 2) if len(quote) == 3 else 0
    schedina_data["quota_totale"] = quota_combinata
    
    send_telegram(schedina_data)
    
    print("=" * 50)
    print("✅ Tutto completato!")
    print("=" * 50)

if __name__ == "__main__":
    main()
