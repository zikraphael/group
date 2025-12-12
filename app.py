import os
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from datetime import timedelta
import requests
from dotenv import load_dotenv
load_dotenv()

# -----------------
# Configuration
# -----------------

def create_app():
    app = Flask(__name__)

    # Secret key for sessions (use env var in production)
    app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev-secret-key-change-me")

    # Session lifetime
    app.permanent_session_lifetime = timedelta(days=7)

    # Weather API key
    app.config['WEATHER_API_KEY'] = os.environ.get('WEATHER_API_KEY', '').strip()

    # Admin credentials (simple demo auth)
    app.config['ADMIN_USERNAME'] = os.environ.get('ADMIN_USERNAME', 'admin')
    app.config['ADMIN_PASSWORD'] = os.environ.get('ADMIN_PASSWORD', 'admin123')

    # Runtime editable settings (stored in server memory for demo)
    app.config['UI_BACKGROUND_COLOR'] = os.environ.get('UI_BACKGROUND_COLOR', '#0b132b')
    app.config['USER_CITY_LIMIT'] = int(os.environ.get('USER_CITY_LIMIT', '10'))

    # In-memory store to track user limits (per session)
    # Structure: session_id -> {"queried_cities": set([...])}
    user_query_state = {}

    # ---------------
    # Helper functions
    # ---------------
    def get_session_id():
        sid = session.get('sid')
        if not sid:
            sid = os.urandom(16).hex()
            session['sid'] = sid
            session.permanent = True
        return sid

    def ensure_user_state():
        sid = get_session_id()
        if sid not in user_query_state:
            user_query_state[sid] = {"queried_cities": set()}
        return user_query_state[sid]

    def fetch_weather(city: str):
        api_key = app.config['WEATHER_API_KEY']
        if not api_key:
            return {"error": "Missing WEATHER_API_KEY. Set it as an environment variable."}
        try:
            # Use WeatherAPI current + forecast endpoint (3 days)
            params = {
                'key': api_key,
                'q': city,
                'days': 3,
                'aqi': 'no',
                'alerts': 'no'
            }
            resp = requests.get('https://api.weatherapi.com/v1/forecast.json', params=params, timeout=10)
            if resp.status_code != 200:
                return {"error": f"Weather API error: {resp.status_code} - {resp.text}"}
            data = resp.json()
            return {"data": data}
        except requests.RequestException as e:
            return {"error": f"Network error: {e}"}

    # ---------------
    # Routes
    # ---------------

    @app.route('/', methods=['GET'])
    def index():
        ensure_user_state()
        return render_template(
            'index.html',
            bg_color=app.config['UI_BACKGROUND_COLOR'],
            city_limit=app.config['USER_CITY_LIMIT']
        )

    @app.post('/chat')
    def chat():
        state = ensure_user_state()
        city = (request.form.get('message') or '').strip()
        if not city:
            return jsonify({"error": "Please enter a city name."}), 400

        # Enforce user limit (unique cities per session)
        if city.lower() not in [c.lower() for c in state['queried_cities']]:
            if len(state['queried_cities']) >= app.config['USER_CITY_LIMIT']:
                return jsonify({"error": f"Search limit reached. You can query up to {app.config['USER_CITY_LIMIT']} unique cities."}), 403
            state['queried_cities'].add(city)

        result = fetch_weather(city)
        if 'error' in result:
            return jsonify(result), 400

        # Prepare a concise response message
        data = result['data']
        location = data.get('location', {}).get('name', city)
        country = data.get('location', {}).get('country', '')
        current = data.get('current', {})
        temp_c = current.get('temp_c', '?')
        condition = (current.get('condition', {}) or {}).get('text', 'N/A')
        feelslike_c = current.get('feelslike_c', '?')
        humidity = current.get('humidity', '?')
        wind_kph = current.get('wind_kph', '?')

        forecast_days = []
        for d in (data.get('forecast', {}) or {}).get('forecastday', [])[:3]:
            forecast_days.append({
                'date': d.get('date', ''),
                'min_c': d.get('day', {}).get('mintemp_c', '?'),
                'max_c': d.get('day', {}).get('maxtemp_c', '?'),
                'text': (d.get('day', {}).get('condition', {}) or {}).get('text', 'N/A')
            })

        reply = {
            'title': f"Weather in {location}, {country}",
            'current': f"{temp_c}°C, {condition} (feels like {feelslike_c}°C) | Humidity {humidity}% | Wind {wind_kph} kph",
            'forecast': forecast_days
        }

        return jsonify(reply)

    # ----------
    # Admin UI
    # ----------

    @app.route('/admin', methods=['GET', 'POST'])
    def admin():
        # Simple password form auth (not for production)
        authed = session.get('admin_authed', False)
        if request.method == 'POST' and not authed:
            username = request.form.get('username', '')
            password = request.form.get('password', '')
            if username == app.config['ADMIN_USERNAME'] and password == app.config['ADMIN_PASSWORD']:
                session['admin_authed'] = True
                authed = True
            else:
                flash('Invalid admin credentials', 'error')

        if not authed:
            return render_template('admin_login.html', bg_color=app.config['UI_BACKGROUND_COLOR'])

        if request.method == 'POST' and authed:
            # Update settings
            bg_color = (request.form.get('bg_color') or '').strip() or app.config['UI_BACKGROUND_COLOR']
            try:
                # naive validation of color
                if not bg_color.startswith('#') or len(bg_color) not in (4, 7):
                    raise ValueError('Invalid color format')
                app.config['UI_BACKGROUND_COLOR'] = bg_color
            except Exception:
                flash('Invalid background color. Use hex like #123abc', 'error')

            try:
                limit = int(request.form.get('city_limit', app.config['USER_CITY_LIMIT']))
                if limit < 0 or limit > 1000:
                    raise ValueError('Out of range')
                app.config['USER_CITY_LIMIT'] = limit
            except Exception:
                flash('Invalid city limit. Provide an integer between 0 and 1000.', 'error')

            flash('Settings updated', 'success')

        return render_template(
            'admin_panel.html',
            bg_color=app.config['UI_BACKGROUND_COLOR'],
            city_limit=app.config['USER_CITY_LIMIT']
        )

    @app.get('/admin/logout')
    def admin_logout():
        session.pop('admin_authed', None)
        return redirect(url_for('admin'))

    return app


app = create_app()

if __name__ == '__main__':
    debug = os.environ.get('FLASK_DEBUG', '1') == '1'
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)), debug=debug)
