import os
from flask import Flask, render_template, request, jsonify, session
from dotenv import load_dotenv
import requests


# Load API key
load_dotenv()
API_KEY = os.getenv("ODDS_API_KEY")

app = Flask(__name__)
app.secret_key = "your_secret_key_here"  # replace with secrets.token_hex(32)

# -------------------------
# Fetch functions
# -------------------------

def fetch_odds_h2h(sport="baseball_mlb", region="eu"):
    url = f"https://api.the-odds-api.com/v4/sports/{sport}/odds/"

    params = {
        "apiKey": API_KEY,
        "regions": region,
        "markets": "h2h",
        "oddsFormat": "decimal",
    }

    response = requests.get(url, params=params)

    if response.status_code != 200:
        return {"error": "API call failed", "details": response.json()}

    return response.json()


def fetch_odds_totals(sport="baseball_mlb", region="eu"):
    target_total = "2.5"
    url = f"https://api.the-odds-api.com/v4/sports/{sport}/odds/"

    params = {
        "apiKey": API_KEY,
        "regions": region,
        "markets": "totals",
        "oddsFormat": "decimal",
    }

    response = requests.get(url, params=params)

    if response.status_code != 200:
        return {"error": "API call failed", "details": response.json()}

    all_events = response.json()

    # Filter to only include totals with target_total
    for event in all_events:
        filtered_bookmakers = []
        for bookmaker in event.get("bookmakers", []):
            filtered_markets = []
            for market in bookmaker.get("markets", []):
                if market["key"] == "totals":
                    outcomes = market.get("outcomes", [])
                    if all(str(outcome.get("point")) == target_total for outcome in outcomes if "point" in outcome):
                        filtered_markets.append(market)
            if filtered_markets:
                bookmaker["markets"] = filtered_markets
                filtered_bookmakers.append(bookmaker)
        event["bookmakers"] = filtered_bookmakers

    return all_events

@app.route("/get-arbitrage-count", methods=["GET"])
def get_arbitrage_count():
    # read from query, fall back to session, then default
    sport = request.args.get("sport", session.get("sport", "baseball_mlb"))
    region = request.args.get("region", session.get("region", "eu"))

    # persist selections (optional)
    session["sport"] = sport
    session["region"] = region

    # fetch H2H
    h2h_odds = fetch_odds_h2h(sport, region)
    h2h_arbs = []
    if isinstance(h2h_odds, list):
        for event in h2h_odds:
            h2h_arbs.extend(check_arbitrage(event))

    # fetch Totals
    totals_odds = fetch_odds_totals(sport, region)
    totals_arbs = []
    if isinstance(totals_odds, list):
        for event in totals_odds:
            totals_arbs.extend(check_arbitrage(event))

    return jsonify({
        "h2h_count": len(h2h_arbs),
        "totals_count": len(totals_arbs),
        "total_count": len(h2h_arbs) + len(totals_arbs)
    })

# --- Helper to query usage headers (cheap endpoint) ---
def fetch_api_usage():
    """
    Calls a lightweight endpoint and returns usage headers.
    """
    url = "https://api.the-odds-api.com/v4/sports/"
    params = {"apiKey": API_KEY}
    try:
        r = requests.get(url, params=params, timeout=10)
    except requests.RequestException as e:
        return {"error": f"Network error: {e}"}

    # If the key is invalid or quota exhausted, status may be 401/403/429
    if r.status_code != 200:
        try:
            details = r.json()
        except ValueError:
            details = {"message": r.text[:200]}
        return {
            "error": f"API call failed (status {r.status_code})",
            "details": details,
            "requests_used": r.headers.get("x-requests-used"),
            "requests_remaining": r.headers.get("x-requests-remaining"),
        }

    return {
        "requests_used": r.headers.get("x-requests-used"),
        "requests_remaining": r.headers.get("x-requests-remaining"),
    }

# -------------------------
# Arbitrage logic
# -------------------------

def check_arbitrage(event):
    outcomes = {}
    arbitrage_opportunities = []

    for bookmaker in event.get("bookmakers", []):
        name = bookmaker["title"]
        try:
            odds = bookmaker["markets"][0]["outcomes"]
            if len(odds) == 2:
                outcomes[name] = {
                    odds[0]["name"]: odds[0]["price"],
                    odds[1]["name"]: odds[1]["price"]
                }
        except (KeyError, IndexError):
            continue

    bookies = list(outcomes.keys())

    for i in range(len(bookies)):
        for j in range(len(bookies)):
            if i != j:
                b1, b2 = bookies[i], bookies[j]

                for o1, odds1 in outcomes[b1].items():
                    for o2, odds2 in outcomes[b2].items():
                        if o1 != o2:  # Opposite outcomes
                            inv_prob = 1 / odds1 + 1 / odds2
                            if inv_prob < 1:
                                profit_margin = (1 - inv_prob) * 100
                                arbitrage_opportunities.append({
                                    "event": f"{event['home_team']} vs {event['away_team']}",
                                    "sport": event.get("sport_key", "N/A"),
                                    "time": event.get("commence_time", "N/A"),
                                    "outcome_1": f"{o1} at {b1}: {odds1}",
                                    "outcome_2": f"{o2} at {b2}: {odds2}",
                                    "profit_margin": round(profit_margin, 2),
                                })

    return arbitrage_opportunities

# -------------------------
# Routes
# -------------------------

@app.route("/", methods=["GET"])
def index():
    return render_template("index.html")


@app.route("/h2h_arb")
def h2h_page():
    sport = session.get("sport", "baseball_mlb")
    region = session.get("region", "eu")
    odds_data = fetch_odds_h2h(sport, region)
    arbitrage_bets = []

    if isinstance(odds_data, list):
        for event in odds_data:
            arbitrage_bets.extend(check_arbitrage(event))
    else:
        return render_template("h2h_arb.html", odds=None, arbitrage=None, error=odds_data.get("error", "Unknown error"))

    return render_template("h2h_arb.html", odds=odds_data, arbitrage=arbitrage_bets, sport=sport, region=region)


@app.route("/totals")
def totals_page():
    sport = session.get("sport", "baseball_mlb")
    region = session.get("region", "eu")
    odds_data = fetch_odds_totals(sport, region)
    arbitrage_bets = []

    if isinstance(odds_data, list):
        for event in odds_data:
            arbitrage_bets.extend(check_arbitrage(event))
    else:
        return render_template("totals_arb.html", odds=None, arbitrage=None, error=odds_data.get("error", "Unknown error"))

    return render_template("totals_arb.html", odds=odds_data, arbitrage=arbitrage_bets, sport=sport, region=region)


@app.route("/api-test-h2h")
def api_test_h2h():
    sport = session.get("sport", "baseball_mlb")
    region = session.get("region", "eu")
    odds_data = fetch_odds_h2h(sport, region)

    if isinstance(odds_data, dict) and odds_data.get("error"):
        return render_template("api_test_h2h.html", error=odds_data["error"], odds=None)

    return render_template("api_test_h2h.html", odds=odds_data, sport=sport, region=region)


@app.route("/api-test-totals")
def api_test_totals():
    sport = session.get("sport", "baseball_mlb")
    region = session.get("region", "eu")
    odds_data = fetch_odds_totals(sport, region)

    if isinstance(odds_data, dict) and odds_data.get("error"):
        return render_template("api_test_totals.html", error=odds_data["error"], odds=None)

    return render_template("api_test_totals.html", odds=odds_data, sport=sport, region=region)

@app.route("/usage")
def usage_page():
    usage = fetch_api_usage()
    return render_template("usage.html", usage=usage)

# Session setters
@app.route("/set-sport", methods=["POST"])
def set_sport():
    data = request.get_json()
    sport = data.get("sport")
    if sport:
        session["sport"] = sport
        return jsonify({"success": True})
    return jsonify({"success": False, "error": "No sport provided"}), 400


@app.route("/set-region", methods=["POST"])
def set_region():
    data = request.get_json()
    region = data.get("region")
    if region:
        session["region"] = region
        return jsonify({"success": True})
    return jsonify({"success": False, "error": "No region provided"}), 400


if __name__ == "__main__":
    app.run(debug=True)
