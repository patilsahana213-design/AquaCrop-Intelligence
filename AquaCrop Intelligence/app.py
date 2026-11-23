from __future__ import annotations

import json
import math
import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from flask import Flask, flash, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from flask_login import LoginManager, login_required, login_user, logout_user, current_user
from sqlalchemy import inspect, text
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from models import CropDoctorReport, FieldLocation, NotificationPreference, SensorReading, User, UserNotification, WaterLevelReading, WaterReading, db
from water_analysis import analyze_water_quality


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("AQUACROP_SECRET_KEY") or secrets.token_hex(32)
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("AQUACROP_DATABASE_URI", "sqlite:///aquacrop.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.config["UPLOAD_FOLDER"] = os.path.join(app.instance_path, "crop_uploads")


db.init_app(app)
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.init_app(app)


@login_manager.user_loader
def load_user(user_id: str):
    return db.session.get(User, int(user_id))


@app.context_processor
def inject_year():
    selected_field = None
    if current_user.is_authenticated:
        selected_id = session.get("selected_field_id")
        if selected_id:
            selected_field = FieldLocation.query.filter_by(id=selected_id, user_id=current_user.id).first()
        if selected_field is None:
            selected_field = FieldLocation.query.filter_by(user_id=current_user.id).order_by(FieldLocation.id.asc()).first()
    return {
        "current_year": datetime.now(timezone.utc).year,
        "selected_field": selected_field,
        "unread_notification_count": UserNotification.query.filter_by(user_id=current_user.id, is_read=False).count()
        if current_user.is_authenticated else 0,
    }


EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
KARNATAKA_DISTRICTS = {
    "Mysuru": {"water": "Water stress watch", "heat": "Normal conditions", "rain": "Rainfall watch", "crop": "Sample crop conditions: mixed, field verification needed", "temperature": 31, "rainfall": 4.2, "probability": 45, "map_x": 132, "map_y": 337},
    "Mandya": {"water": "Water stress watch", "heat": "Heat risk", "rain": "Normal conditions", "crop": "Sample crop conditions: irrigation planning advised", "temperature": 36, "rainfall": 0.0, "probability": 15, "map_x": 165, "map_y": 311},
    "Hassan": {"water": "Normal conditions", "heat": "Normal conditions", "rain": "Rainfall watch", "crop": "Sample crop conditions: monitor rainfall locally", "temperature": 27, "rainfall": 8.0, "probability": 65, "map_x": 111, "map_y": 272},
    "Bengaluru Rural": {"water": "Water stress watch", "heat": "Heat risk", "rain": "Normal conditions", "crop": "Sample crop conditions: check soil moisture", "temperature": 35, "rainfall": 0.0, "probability": 20, "map_x": 202, "map_y": 286},
    "Chikkamagaluru": {"water": "Normal conditions", "heat": "Normal conditions", "rain": "Rainfall watch", "crop": "Sample crop conditions: check drainage after rain", "temperature": 25, "rainfall": 12.0, "probability": 70, "map_x": 147, "map_y": 233},
    "Belagavi": {"water": "Water stress watch", "heat": "Heat risk", "rain": "Normal conditions", "crop": "Sample crop conditions: review irrigation access", "temperature": 34, "rainfall": 0.0, "probability": 25, "map_x": 102, "map_y": 108},
    "Vijayapura": {"water": "Water stress watch", "heat": "Heat risk", "rain": "Normal conditions", "crop": "Sample crop conditions: heat precautions advised", "temperature": 37, "rainfall": 0.0, "probability": 10, "map_x": 185, "map_y": 112},
}
STATEWATCH_LAYERS = {
    "water": ("Water stress", "water"),
    "heat": ("Heat risk", "heat"),
    "rain": ("Rainfall", "rain"),
    "crop": ("Crop information", "crop"),
    "community": ("Community reports", "community"),
}


def valid_email(email):
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        return False
    local, domain = email.rsplit("@", 1)
    return len(local) <= 64 and not local.startswith(".") and not local.endswith(".") and ".." not in local and all(
        len(label) <= 63 and not label.startswith("-") and not label.endswith("-") for label in domain.split(".")
    )


def field_for_user(field_id):
    if not field_id:
        return None
    return FieldLocation.query.filter_by(id=field_id, user_id=current_user.id).first()


def demo_weather():
    return {
        "source": "SIMULATED DEMO DATA — not a live forecast or location-specific observation",
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "temperature": 29, "humidity": 62, "rainfall": 0.0, "wind_speed": 9,
        "conditions": "Sample partly cloudy conditions", "rain_probability": 30,
        "daily": [{"date": f"Demo day {i + 1}", "min": 22 + i % 2, "max": 30 + i % 3, "rain_probability": 20 + i * 5, "rainfall": i * 1.5} for i in range(7)],
    }


def fetch_weather(latitude, longitude):
    query = urllib.parse.urlencode({
        "latitude": latitude, "longitude": longitude,
        "current": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum",
        "timezone": "auto", "forecast_days": 7,
    })
    url = "https://api.open-meteo.com/v1/forecast?" + query
    with urllib.request.urlopen(url, timeout=8) as response:
        payload = json.loads(response.read().decode("utf-8"))
    current = payload["current"]
    daily = payload["daily"]
    weather_codes = {0: "Clear", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Rime fog", 51: "Light drizzle", 61: "Rain", 63: "Moderate rain", 65: "Heavy rain", 80: "Rain showers", 95: "Thunderstorm"}
    return {
        "source": "Weather API (Open-Meteo)",
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "temperature": current.get("temperature_2m"),
        "humidity": current.get("relative_humidity_2m"),
        "rainfall": current.get("precipitation"),
        "wind_speed": current.get("wind_speed_10m"),
        "conditions": weather_codes.get(current.get("weather_code"), "Weather code " + str(current.get("weather_code"))),
        "rain_probability": daily["precipitation_probability_max"][0] if daily.get("precipitation_probability_max") else None,
        "daily": [
            {"date": daily["time"][i], "min": daily["temperature_2m_min"][i], "max": daily["temperature_2m_max"][i],
             "rain_probability": daily["precipitation_probability_max"][i] if daily.get("precipitation_probability_max") else None,
             "rainfall": daily["precipitation_sum"][i]}
            for i in range(len(daily.get("time", [])))
        ],
    }


def weather_for_field(field):
    if os.environ.get("AQUACROP_MODE", "demo").lower() != "real":
        return (demo_weather(), False) if field else (None, True)
    if field and field.latitude is not None and field.longitude is not None:
        try:
            weather = fetch_weather(field.latitude, field.longitude)
            field.latest_weather_json = json.dumps(weather)
            field.weather_updated_at = datetime.now(timezone.utc)
            db.session.commit()
            return weather, False
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError):
            pass
    if field and field.latest_weather_json:
        return json.loads(field.latest_weather_json), True
    return None, True


def ensure_preferences(user_id):
    preferences = NotificationPreference.query.filter_by(user_id=user_id).first()
    if preferences is None:
        preferences = NotificationPreference(user_id=user_id)
        db.session.add(preferences)
        db.session.commit()
    return preferences


def crop_guidance(field, weather, water=None, level=None):
    if not weather:
        return "Weather data is unavailable. Check current soil moisture and local conditions before changing irrigation."
    crop_context = f"For {field.crop} at {field.growth_stage}, " if field else ""
    if weather.get("rain_probability") is not None and weather["rain_probability"] >= 60 and (field is None or field.soil_moisture is None or field.soil_moisture >= 30):
        return crop_context + "rain probability is high for the next 24 hours. Check your field before irrigating; soil moisture readings may be unavailable."
    if field and field.soil_moisture is not None and field.soil_moisture < 25:
        return crop_context + "the recorded soil moisture is low. Verify the reading and inspect the root zone; consider irrigation only after checking rainfall and water availability."
    if water and water.analysis:
        analysis = json.loads(water.analysis)
        if analysis.get("overall_status") in {"Caution", "Poor"}:
            return crop_context + "the field-linked water test needs review. Recheck water quality and consider expert advice before irrigation."
    if level and level.current_level < 20:
        return crop_context + "recorded water availability is low. Check current storage and local supply before planning irrigation."
    return crop_context + "review the forecast alongside field soil moisture and crop stage. No automatic irrigation schedule is inferred from weather alone."


def district_risk_for(field):
    if field and field.district in KARNATAKA_DISTRICTS:
        district = KARNATAKA_DISTRICTS[field.district]
        risks = [district["water"], district["heat"], district["rain"]]
        active = [risk for risk in risks if risk != "Normal conditions"]
        return {"source": "SAMPLE / DEMO DATA — Karnataka Statewatch", "district": field.district, "risks": active or ["Normal conditions"], "crop": district["crop"]}
    return None


def create_field_alert(user_id, title, message, category):
    day_ago = datetime.now(timezone.utc) - timedelta(days=1)
    existing = UserNotification.query.filter(
        UserNotification.user_id == user_id,
        UserNotification.title == title,
        UserNotification.created_at >= day_ago,
    ).first()
    if existing is None:
        db.session.add(UserNotification(user_id=user_id, title=title, message=message, category=category))
        db.session.commit()


def update_field_alerts(field, weather):
    if field is None:
        return
    preferences = ensure_preferences(current_user.id)
    if preferences.weather_alerts and weather:
        if weather.get("rainfall") is not None and weather["rainfall"] >= 20:
            create_field_alert(current_user.id, "Heavy rainfall watch", f"{field.name}: recorded/forecast rainfall warrants checking drainage and field conditions.", "weather")
        if weather.get("temperature") is not None and weather["temperature"] >= 38:
            create_field_alert(current_user.id, "High temperature watch", f"{field.name}: weather temperature is high; check crop and local advisories.", "weather")
        if weather.get("temperature") is not None and weather["temperature"] <= 5:
            create_field_alert(current_user.id, "Low temperature watch", f"{field.name}: low temperature reported; verify local conditions and crop stage.", "weather")
        if weather.get("wind_speed") is not None and weather["wind_speed"] >= 40:
            create_field_alert(current_user.id, "Strong wind watch", f"{field.name}: strong winds reported; secure equipment and follow local advisories.", "weather")
        if weather.get("rain_probability") is not None and weather["rain_probability"] >= 60:
            create_field_alert(current_user.id, "Possible irrigation change", f"{field.name}: rain probability is high. Check field moisture before irrigating.", "irrigation")
        if weather.get("rain_probability") is not None and weather["rain_probability"] <= 10 and weather.get("temperature") is not None and weather["temperature"] >= 35:
            create_field_alert(current_user.id, "Dry and hot weather watch", f"{field.name}: low rain probability and high temperature; verify soil moisture and local forecasts.", "weather")
    if preferences.soil_alerts and field.soil_moisture is not None and field.soil_moisture < 20:
        create_field_alert(current_user.id, "Low soil moisture", f"{field.name}: user-recorded soil moisture is low. Verify the reading in the field.", "soil")
    if preferences.water_alerts:
        latest_water = WaterReading.query.filter_by(user_id=current_user.id, field_id=field.id).order_by(WaterReading.recorded_at.desc()).first()
        if latest_water and latest_water.analysis:
            water_result = json.loads(latest_water.analysis)
            if water_result.get("overall_status") in {"Caution", "Poor"}:
                create_field_alert(current_user.id, "Water quality needs review", f"{field.name}: the latest recorded water analysis is {water_result['overall_status']}. Verify readings before irrigation.", "water")
    if field.sensor_device:
        recent_cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
        recent_sensor = SensorReading.query.filter(SensorReading.field_id == field.id, SensorReading.recorded_at >= recent_cutoff).first()
        if recent_sensor is None:
            create_field_alert(current_user.id, "Sensor connection status", f"{field.name}: no authenticated sensor reading received in the last hour.", "sensor")
    district_risk = district_risk_for(field)
    if preferences.weather_alerts and district_risk and district_risk["risks"] != ["Normal conditions"]:
        create_field_alert(
            current_user.id, "Statewatch district context",
            f"SAMPLE / DEMO DATA for {field.district}: {', '.join(district_risk['risks'])}. Verify local conditions before acting.",
            "district",
        )


def create_demo_user():
    existing_user = User.query.filter_by(email="demo@aquacrop.in").first()
    if existing_user:
        return existing_user

    demo_user = User(
        full_name="Aarav Kumar",
        email="demo@aquacrop.in",
        mobile_number="9876543210",
        state="Maharashtra",
        district="Nashik",
        village="Devgaon",
        farm_location="Near River Belt Farm, Nashik",
        land_area=8.5,
        soil_type="Loamy",
        main_crop="Wheat",
        preferred_language="English",
    )
    demo_user.set_password(secrets.token_urlsafe(32))
    db.session.add(demo_user)
    db.session.commit()
    return demo_user


def seed_demo_water_readings(user_id: int):
    if WaterReading.query.filter_by(user_id=user_id).count():
        return

    readings = [
        {"pH": 7.4, "tds": 440, "ec": 0.9, "temperature": 27.5, "turbidity": 2.8, "water_source": "Borewell", "days_ago": 30},
        {"pH": 7.2, "tds": 470, "ec": 1.1, "temperature": 28.1, "turbidity": 3.6, "water_source": "Borewell", "days_ago": 22},
        {"pH": 7.1, "tds": 490, "ec": 1.3, "temperature": 29.4, "turbidity": 4.2, "water_source": "Borewell", "days_ago": 15},
        {"pH": 7.3, "tds": 460, "ec": 0.8, "temperature": 28.8, "turbidity": 3.1, "water_source": "Borewell", "days_ago": 8},
        {"pH": 7.5, "tds": 420, "ec": 0.7, "temperature": 29.0, "turbidity": 2.5, "water_source": "Borewell", "days_ago": 2},
    ]

    for reading in readings:
        record = WaterReading(
            user_id=user_id,
            pH=reading["pH"],
            tds=reading["tds"],
            ec=reading["ec"],
            temperature=reading["temperature"],
            turbidity=reading["turbidity"],
            water_source=reading["water_source"] + " (DEMO DATA)",
            source_type="simulated",
            recorded_at=datetime.now(timezone.utc) - timedelta(days=reading["days_ago"]),
            analysis=json.dumps(analyze_water_quality({
                "pH": reading["pH"],
                "tds": reading["tds"],
                "ec": reading["ec"],
                "temperature": reading["temperature"],
                "turbidity": reading["turbidity"],
            })),
        )
        db.session.add(record)
    db.session.commit()


def seed_demo_water_levels(user_id: int):
    if WaterLevelReading.query.filter_by(user_id=user_id).count():
        return

    levels = [
        {"level": 120, "days_ago": 30, "note": "DEMO DATA"},
        {"level": 116, "days_ago": 22, "note": "DEMO DATA"},
        {"level": 110, "days_ago": 16, "note": "DEMO DATA"},
        {"level": 104, "days_ago": 10, "note": "DEMO DATA"},
        {"level": 98, "days_ago": 5, "note": "DEMO DATA"},
        {"level": 93, "days_ago": 2, "note": "DEMO DATA"},
    ]

    for index, item in enumerate(levels):
        previous_level = levels[index - 1]["level"] if index > 0 else item["level"]
        change = item["level"] - previous_level
        percentage = ((item["level"] - previous_level) / previous_level) * 100 if previous_level else 0
        record = WaterLevelReading(
            user_id=user_id,
            current_level=item["level"],
            previous_level=previous_level,
            change_value=change,
            percentage_change=percentage,
            reading_date=datetime.now(timezone.utc) - timedelta(days=item["days_ago"]),
            note=item["note"],
        )
        db.session.add(record)
    db.session.commit()


def initialize_data():
    with app.app_context():
        db.create_all()
        with db.engine.begin() as connection:
            for table_name in ("water_readings", "water_level_readings"):
                columns = {column["name"] for column in inspect(connection).get_columns(table_name)}
                if "field_id" not in columns:
                    connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN field_id INTEGER"))
                if table_name == "water_readings" and "source_type" not in columns:
                    connection.execute(text("ALTER TABLE water_readings ADD COLUMN source_type VARCHAR(40) NOT NULL DEFAULT 'user_submitted'"))
        demo_user = create_demo_user()
        seed_demo_water_readings(demo_user.id)
        seed_demo_water_levels(demo_user.id)


initialize_data()


@app.route("/")
def home():
    return render_template("home.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        mobile_number = request.form.get("mobile_number", "").strip()
        password = request.form.get("password", "")
        state = request.form.get("state", "").strip()
        district = request.form.get("district", "").strip()
        village = request.form.get("village", "").strip()
        farm_location = request.form.get("farm_location", "").strip()
        land_area = request.form.get("land_area", "").strip()
        soil_type = request.form.get("soil_type", "").strip()
        main_crop = request.form.get("main_crop", "").strip()
        preferred_language = request.form.get("preferred_language", "English").strip()

        if not all([full_name, email, password, state, district, village, farm_location, soil_type, main_crop]):
            flash("Please complete all required registration fields.", "danger")
            return render_template("register.html")

        if not valid_email(email):
            flash("Enter a valid email address, for example user@gmail.com.", "danger")
            return render_template("register.html")

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "danger")
            return render_template("register.html")

        if User.query.filter_by(email=email).first():
            flash("This email is already registered. Please log in instead.", "warning")
            return render_template("register.html")

        user = User(
            full_name=full_name,
            email=email,
            mobile_number=mobile_number or "Not provided",
            state=state,
            district=district,
            village=village,
            farm_location=farm_location,
            land_area=float(land_area) if land_area else 0.0,
            soil_type=soil_type,
            main_crop=main_crop,
            preferred_language=preferred_language,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        login_user(user)
        flash("Registration successful. Your dashboard is ready.", "success")
        return redirect(url_for("dashboard"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not valid_email(email):
            flash("Enter a valid email address, for example user@gmail.com.", "danger")
            return render_template("login.html")

        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            login_user(user)
            flash("Welcome back! Your farm dashboard has been refreshed.", "success")
            return redirect(url_for("dashboard"))

        flash("Invalid email or password. Please try again.", "danger")

    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out successfully.", "info")
    return redirect(url_for("home"))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = User.query.filter_by(email=email).first()
        if user:
            flash("Password reset delivery is not configured. Contact the administrator to regain access.", "info")
        else:
            flash("No account found for that email address.", "warning")
        return redirect(url_for("login"))
    return render_template("forgot_password.html")


@app.route("/dashboard")
@login_required
def dashboard():
    fields = FieldLocation.query.filter_by(user_id=current_user.id).order_by(FieldLocation.id.asc()).all()
    active_field = field_for_user(session.get("selected_field_id")) or (fields[0] if fields else None)
    if active_field:
        session["selected_field_id"] = active_field.id
    weather, weather_offline = weather_for_field(active_field)
    district_risk = district_risk_for(active_field)
    preferences = ensure_preferences(current_user.id)
    update_field_alerts(active_field, weather)
    water_query = WaterReading.query.filter_by(user_id=current_user.id)
    level_query = WaterLevelReading.query.filter_by(user_id=current_user.id)
    if active_field:
        water_query = water_query.filter_by(field_id=active_field.id)
        level_query = level_query.filter_by(field_id=active_field.id)
    latest_reading = water_query.order_by(WaterReading.recorded_at.desc()).first()
    if latest_reading is None and active_field is None:
        latest_reading = WaterReading(
            user_id=current_user.id,
            pH=7.2,
            tds=420,
            ec=0.8,
            temperature=28,
            turbidity=3.2,
            water_source="Borewell",
            source_type="simulated",
        )

    recent_readings = water_query.order_by(WaterReading.recorded_at.desc()).limit(6).all()
    recent_readings = list(reversed(recent_readings))

    water_labels = [reading.recorded_at.strftime("%d %b") for reading in recent_readings]
    water_values = [reading.tds for reading in recent_readings]
    if recent_readings and all(reading.source_type == "simulated" for reading in recent_readings):
        water_chart_provenance = "SIMULATED DEMO DATA"
    elif any(reading.source_type == "authenticated_sensor" for reading in recent_readings):
        water_chart_provenance = "Includes authenticated sensor readings"
    elif recent_readings:
        water_chart_provenance = "User-submitted / mixed readings"
    else:
        water_chart_provenance = "No field-linked readings"

    latest_level = level_query.order_by(WaterLevelReading.reading_date.desc()).first()
    level_history = level_query.order_by(WaterLevelReading.reading_date.asc()).all()
    level_labels = [entry.reading_date.strftime("%d %b") for entry in level_history]
    level_values = [entry.current_level for entry in level_history]
    if level_history and all("DEMO DATA" in (entry.note or "") for entry in level_history):
        level_chart_provenance = "SIMULATED DEMO DATA"
    elif any("Authenticated sensor" in (entry.note or "") for entry in level_history):
        level_chart_provenance = "Includes authenticated sensor readings"
    elif level_history:
        level_chart_provenance = "User-submitted / mixed readings"
    else:
        level_chart_provenance = "No field-linked readings"

    analysis = json.loads(latest_reading.analysis) if latest_reading and latest_reading.analysis else analyze_water_quality({
        "pH": latest_reading.pH,
        "tds": latest_reading.tds,
        "ec": latest_reading.ec,
        "temperature": latest_reading.temperature,
        "turbidity": latest_reading.turbidity,
    }) if latest_reading else {
        "overall_status": "No field test", "summary": "No water-quality reading is linked to this field yet.",
        "score": 0, "concerns": [], "next_steps": [], "parameter_details": [],
    }

    notifications = UserNotification.query.filter_by(user_id=current_user.id).order_by(UserNotification.created_at.desc()).limit(5).all()
    recent_activity = [
        ("Water test", reading.recorded_at.strftime("%d %b %Y %H:%M UTC"), f"{reading.source_type.replace('_', ' ').title()} reading recorded.")
        for reading in reversed(recent_readings[-3:])
    ] + [
        ("Water level", entry.reading_date.strftime("%d %b %Y %H:%M UTC"), f"{entry.note or 'Reading recorded'}: {entry.current_level}%")
        for entry in reversed(level_history[-2:])
    ]
    if not recent_activity:
        recent_activity = [("No field activity", "—", "No readings are linked to the selected field yet.")]

    return render_template(
        "dashboard.html",
        user=current_user,
        latest_reading=latest_reading,
        analysis=analysis,
        notifications=notifications,
        recent_activity=recent_activity,
        recent_readings=recent_readings,
        water_labels=water_labels,
        water_values=water_values,
        level_labels=level_labels,
        level_values=level_values,
        latest_level=latest_level,
        fields=fields,
        active_field=active_field,
        weather=weather,
        weather_offline=weather_offline,
        irrigation_guidance=crop_guidance(active_field, weather, latest_reading, latest_level),
        preferences=preferences,
        district_risk=district_risk,
        water_chart_provenance=water_chart_provenance,
        level_chart_provenance=level_chart_provenance,
    )


@app.route("/water-testing", methods=["GET", "POST"])
@login_required
def water_testing():
    readings = WaterReading.query.filter_by(user_id=current_user.id).order_by(WaterReading.recorded_at.desc()).limit(5).all()
    user_fields = FieldLocation.query.filter_by(user_id=current_user.id).order_by(FieldLocation.id.asc()).all()
    result = None

    if request.method == "POST":
        requested_field_id = request.form.get("field_id", "").strip()
        selected_field = field_for_user(requested_field_id) if requested_field_id else None
        if requested_field_id and selected_field is None:
            flash("Select one of your saved fields.", "danger")
            return render_template("water_testing.html", readings=readings, result=result, fields=user_fields)
        try:
            data = {
                "pH": float(request.form.get("pH", 0)),
                "tds": float(request.form.get("tds", 0)),
                "ec": float(request.form.get("ec", 0)),
                "temperature": float(request.form.get("temperature", 0)),
                "turbidity": float(request.form.get("turbidity", 0)),
            }
        except ValueError:
            flash("Please enter valid numeric values for the water test fields.", "danger")
            return render_template("water_testing.html", readings=readings, result=result, fields=user_fields)

        if any(not math.isfinite(value) or value <= 0 for value in data.values()):
            flash("All water quality measurements must be finite values greater than zero.", "danger")
            return render_template("water_testing.html", readings=readings, result=result, fields=user_fields)

        source = request.form.get("water_source", "Borewell")
        result = analyze_water_quality(data)
        record = WaterReading(
            user_id=current_user.id,
            pH=data["pH"],
            tds=data["tds"],
            ec=data["ec"],
            temperature=data["temperature"],
            turbidity=data["turbidity"],
            water_source=source,
            field_id=selected_field.id if selected_field else None,
            source_type="user_submitted",
            recorded_at=datetime.now(timezone.utc),
            analysis=json.dumps(result),
        )
        db.session.add(record)
        db.session.commit()

        flash("Water test saved successfully. Analysis has been added to your history.", "success")
        readings = WaterReading.query.filter_by(user_id=current_user.id).order_by(WaterReading.recorded_at.desc()).limit(5).all()

    return render_template("water_testing.html", readings=readings, result=result, fields=user_fields)


@app.route("/water-level", methods=["GET", "POST"])
@login_required
def water_level():
    user_fields = FieldLocation.query.filter_by(user_id=current_user.id).order_by(FieldLocation.id.asc()).all()
    selected_field = field_for_user(session.get("selected_field_id")) or (user_fields[0] if user_fields else None)
    if request.method == "POST":
        requested_field_id = request.form.get("field_id", "").strip()
        selected_field = field_for_user(requested_field_id) if requested_field_id else None
        if requested_field_id and selected_field is None:
            flash("Select one of your saved fields.", "danger")
            return redirect(url_for("water_level"))
    history_query = WaterLevelReading.query.filter_by(user_id=current_user.id)
    if selected_field:
        history_query = history_query.filter_by(field_id=selected_field.id)
    elif request.method == "POST":
        history_query = history_query.filter(WaterLevelReading.field_id.is_(None))
    history = history_query.order_by(WaterLevelReading.reading_date.asc()).all()
    if request.method == "POST":
        try:
            current_level = float(request.form.get("current_level", ""))
        except (TypeError, ValueError):
            flash("Please enter a valid water level percentage.", "danger")
            return redirect(url_for("water_level"))

        if not math.isfinite(current_level) or current_level < 0 or current_level > 100:
            flash("Water level must be between 0% and 100%.", "danger")
            return redirect(url_for("water_level"))

        previous_reading = history[-1] if history else None
        previous_level = previous_reading.current_level if previous_reading else current_level
        note = request.form.get("note", "User-submitted")
        change = current_level - previous_level
        percent_change = ((change / previous_level) * 100) if previous_level else 0.0
        record = WaterLevelReading(
            user_id=current_user.id,
            current_level=current_level,
            previous_level=previous_level,
            change_value=change,
            percentage_change=percent_change,
            reading_date=datetime.now(timezone.utc),
            note=note,
            field_id=selected_field.id if selected_field else None,
        )
        db.session.add(record)
        db.session.commit()
        flash("Water level reading has been added to the monitoring history.", "success")
        return redirect(url_for("water_level"))

    current = history[-1] if history else None
    previous = history[-2] if len(history) > 1 else current
    status = "Healthy" if current and current.current_level > 75 else "Low water alert" if current else "No data"
    level_labels = [entry.reading_date.strftime("%d %b") for entry in history]
    level_values = [entry.current_level for entry in history]
    if history and all("DEMO DATA" in (entry.note or "") for entry in history):
        history_provenance = "SIMULATED DEMO DATA"
    elif any("Authenticated sensor" in (entry.note or "") for entry in history):
        history_provenance = "Includes authenticated sensor readings"
    elif history:
        history_provenance = "User-submitted / mixed readings"
    else:
        history_provenance = "No field-linked readings"

    return render_template(
        "water_level.html",
        history=history,
        current=current,
        previous=previous,
        status=status,
        level_labels=level_labels,
        level_values=level_values,
        fields=user_fields,
        selected_field=selected_field,
        history_provenance=history_provenance,
    )


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        current_user.full_name = request.form.get("full_name", current_user.full_name)
        current_user.mobile_number = request.form.get("mobile_number", current_user.mobile_number)
        current_user.state = request.form.get("state", current_user.state)
        current_user.district = request.form.get("district", current_user.district)
        current_user.village = request.form.get("village", current_user.village)
        current_user.farm_location = request.form.get("farm_location", current_user.farm_location)
        current_user.land_area = float(request.form.get("land_area", current_user.land_area))
        current_user.soil_type = request.form.get("soil_type", current_user.soil_type)
        current_user.main_crop = request.form.get("main_crop", current_user.main_crop)
        current_user.preferred_language = request.form.get("preferred_language", current_user.preferred_language)
        current_user.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        flash("Profile updates saved successfully.", "success")

    return render_template("profile.html", user=current_user)


@app.route("/fields", methods=["GET", "POST"])
@login_required
def fields():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        location_text = request.form.get("location_text", "").strip()
        district = request.form.get("district", "").strip()
        crop = request.form.get("crop", "").strip()
        stage = request.form.get("growth_stage", "Unknown").strip() or "Unknown"
        season = request.form.get("season", "Unknown").strip() or "Unknown"
        sensor_device = request.form.get("sensor_device", "").strip()
        try:
            latitude = float(request.form["latitude"]) if request.form.get("latitude", "").strip() else None
            longitude = float(request.form["longitude"]) if request.form.get("longitude", "").strip() else None
            moisture = float(request.form["soil_moisture"]) if request.form.get("soil_moisture", "").strip() else None
            soil_temp = float(request.form["soil_temperature"]) if request.form.get("soil_temperature", "").strip() else None
        except ValueError:
            flash("Enter valid numeric values for coordinates and field readings.", "danger")
            return redirect(url_for("fields"))
        if not all([name, location_text, district, crop]):
            flash("Field name, location, district, and crop are required.", "danger")
            return redirect(url_for("fields"))
        if (latitude is None) != (longitude is None) or (latitude is not None and not (-90 <= latitude <= 90 and -180 <= longitude <= 180)):
            flash("Enter both valid GPS coordinates, or leave both blank.", "danger")
            return redirect(url_for("fields"))
        if moisture is not None and (not math.isfinite(moisture) or not 0 <= moisture <= 100):
            flash("Soil moisture must be between 0 and 100%.", "danger")
            return redirect(url_for("fields"))
        if soil_temp is not None and (not math.isfinite(soil_temp) or not -20 <= soil_temp <= 80):
            flash("Soil temperature must be a finite value between -20 and 80 °C.", "danger")
            return redirect(url_for("fields"))
        field = FieldLocation(
            user_id=current_user.id, name=name, location_text=location_text, district=district,
            latitude=latitude, longitude=longitude, crop=crop,
            soil_type=request.form.get("soil_type", current_user.soil_type).strip() or "Unknown",
            growth_stage=stage, season=season,
            sensor_device=sensor_device or None, soil_moisture=moisture, soil_temperature=soil_temp,
            soil_reading_source="user_submitted",
            soil_reading_updated_at=datetime.now(timezone.utc) if moisture is not None or soil_temp is not None else None,
        )
        db.session.add(field)
        db.session.commit()
        session["selected_field_id"] = field.id
        flash("Field saved. Any manually entered readings are marked as user-submitted.", "success")
        return redirect(url_for("fields"))
    user_fields = FieldLocation.query.filter_by(user_id=current_user.id).order_by(FieldLocation.id.asc()).all()
    field_water = {
        field.id: WaterReading.query.filter_by(user_id=current_user.id, field_id=field.id).order_by(WaterReading.recorded_at.desc()).first()
        for field in user_fields
    }
    field_levels = {
        field.id: WaterLevelReading.query.filter_by(user_id=current_user.id, field_id=field.id).order_by(WaterLevelReading.reading_date.desc()).first()
        for field in user_fields
    }
    sensor_statuses = {
        field.id: SensorReading.query.filter_by(field_id=field.id).order_by(SensorReading.recorded_at.desc()).first()
        for field in user_fields
    }
    return render_template("fields.html", fields=user_fields, field_water=field_water, field_levels=field_levels, sensor_statuses=sensor_statuses)


@app.post("/fields/select")
@login_required
def select_field():
    field = field_for_user(request.form.get("field_id"))
    if field is None:
        flash("Choose one of your saved fields.", "warning")
        return redirect(url_for("fields"))
    session["selected_field_id"] = field.id
    flash(f"{field.name} is now the selected field.", "success")
    next_page = request.form.get("next")
    if next_page not in {url_for("dashboard"), url_for("fields")}:
        next_page = url_for("dashboard")
    return redirect(next_page)


@app.post("/fields/<int:field_id>/sensor-token")
@login_required
def issue_sensor_token(field_id):
    field = field_for_user(field_id)
    if field is None:
        return jsonify({"error": "Field not found."}), 404
    token = secrets.token_urlsafe(32)
    field.sensor_token_hash = generate_password_hash(token)
    if not field.sensor_device:
        field.sensor_device = f"field-device-{field.id}"
    db.session.commit()
    user_fields = FieldLocation.query.filter_by(user_id=current_user.id).order_by(FieldLocation.id.asc()).all()
    field_water = {
        item.id: WaterReading.query.filter_by(user_id=current_user.id, field_id=item.id).order_by(WaterReading.recorded_at.desc()).first()
        for item in user_fields
    }
    field_levels = {
        item.id: WaterLevelReading.query.filter_by(user_id=current_user.id, field_id=item.id).order_by(WaterLevelReading.reading_date.desc()).first()
        for item in user_fields
    }
    sensor_statuses = {
        item.id: SensorReading.query.filter_by(field_id=item.id).order_by(SensorReading.recorded_at.desc()).first()
        for item in user_fields
    }
    return render_template(
        "fields.html", fields=user_fields, field_water=field_water, field_levels=field_levels, sensor_statuses=sensor_statuses,
        issued_sensor_token=token, token_field=field,
    )


@app.post("/api/fields/<int:field_id>/sensor")
def sensor_reading_api(field_id):
    if os.environ.get("AQUACROP_MODE", "demo").lower() != "real":
        return jsonify({"error": "Sensor ingestion is disabled in DEMO mode."}), 409
    authorization = request.headers.get("Authorization", "")
    token = authorization[7:].strip() if authorization.startswith("Bearer ") else ""
    field = db.session.get(FieldLocation, field_id)
    if field is None or not field.sensor_token_hash or not token or not check_password_hash(field.sensor_token_hash, token):
        return jsonify({"error": "Valid field sensor credentials are required."}), 401
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not payload:
        return jsonify({"error": "A JSON object with sensor readings is required."}), 400
    allowed_ranges = {
        "soil_moisture": (0, 100), "soil_temperature": (-20, 80),
        "water_ph": (0, 14), "water_tds": (0, 100000),
        "water_ec": (0, 100), "water_temperature": (-20, 100),
        "water_turbidity": (0, 100000), "water_level": (0, 100),
    }
    if any(key not in allowed_ranges for key in payload):
        return jsonify({"error": "One or more sensor fields are not supported."}), 400
    normalized = {}
    try:
        for key, value in payload.items():
            number = float(value)
            lower, upper = allowed_ranges[key]
            if not math.isfinite(number) or not lower <= number <= upper:
                raise ValueError
            normalized[key] = number
    except (TypeError, ValueError):
        return jsonify({"error": "Sensor readings must be finite numbers within supported ranges."}), 400
    water_keys = {"water_ph", "water_tds", "water_ec", "water_temperature", "water_turbidity"}
    supplied_water_keys = water_keys.intersection(normalized)
    if supplied_water_keys and supplied_water_keys != water_keys:
        return jsonify({"error": "Send all five water-quality readings together, or omit water readings."}), 400
    field.sensor_device = field.sensor_device or f"field-device-{field.id}"
    if "soil_moisture" in normalized:
        field.soil_moisture = normalized["soil_moisture"]
    if "soil_temperature" in normalized:
        field.soil_temperature = normalized["soil_temperature"]
    if "soil_moisture" in normalized or "soil_temperature" in normalized:
        field.soil_reading_source = "authenticated_sensor"
        field.soil_reading_updated_at = datetime.now(timezone.utc)
    db.session.add(SensorReading(field_id=field.id, payload_json=json.dumps(normalized)))
    if supplied_water_keys:
        water_values = {
            "pH": normalized["water_ph"], "tds": normalized["water_tds"], "ec": normalized["water_ec"],
            "temperature": normalized["water_temperature"], "turbidity": normalized["water_turbidity"],
        }
        db.session.add(WaterReading(
            user_id=field.user_id, **water_values, water_source=f"Authenticated sensor: {field.sensor_device}",
            field_id=field.id,
            source_type="authenticated_sensor",
            recorded_at=datetime.now(timezone.utc), analysis=json.dumps(analyze_water_quality(water_values)),
        ))
    if "water_level" in normalized:
        previous = WaterLevelReading.query.filter_by(user_id=field.user_id, field_id=field.id).order_by(WaterLevelReading.reading_date.desc()).first()
        previous_level = previous.current_level if previous else normalized["water_level"]
        change = normalized["water_level"] - previous_level
        db.session.add(WaterLevelReading(
            user_id=field.user_id, current_level=normalized["water_level"], previous_level=previous_level,
            change_value=change, percentage_change=(change / previous_level * 100) if previous_level else 0,
            reading_date=datetime.now(timezone.utc), note=f"Authenticated sensor: {field.sensor_device}", field_id=field.id,
        ))
    db.session.commit()
    return jsonify({"status": "received", "source": "authenticated sensor", "field": field.name, "recorded_at": datetime.now(timezone.utc).isoformat()})


@app.route("/weather")
@login_required
def weather_page():
    user_fields = FieldLocation.query.filter_by(user_id=current_user.id).order_by(FieldLocation.id.asc()).all()
    active_field = field_for_user(request.args.get("field_id")) or field_for_user(session.get("selected_field_id")) or (user_fields[0] if user_fields else None)
    if active_field:
        session["selected_field_id"] = active_field.id
    weather, offline = weather_for_field(active_field)
    update_field_alerts(active_field, weather)
    latest_water = WaterReading.query.filter_by(user_id=current_user.id, field_id=active_field.id).order_by(WaterReading.recorded_at.desc()).first() if active_field else None
    latest_level = WaterLevelReading.query.filter_by(user_id=current_user.id, field_id=active_field.id).order_by(WaterLevelReading.reading_date.desc()).first() if active_field else None
    return render_template("weather.html", fields=user_fields, active_field=active_field, weather=weather, offline=offline, guidance=crop_guidance(active_field, weather, latest_water, latest_level))


@app.route("/statewatch")
@login_required
def statewatch():
    layer = request.args.get("layer", "water")
    if layer not in STATEWATCH_LAYERS:
        layer = "water"
    districts = []
    for district, data in KARNATAKA_DISTRICTS.items():
        if layer == "community":
            value = "No sample reports"
            color = "normal"
        elif layer == "crop":
            value = data["crop"]
            color = "normal"
        else:
            value = data[layer]
            color = "stress" if "stress" in value.lower() else "heat" if "heat" in value.lower() else "rain" if "rain" in value.lower() else "normal"
        districts.append({"name": district, "data": data, "value": value, "color": color})
    selected = request.args.get("district", "Mysuru")
    if selected not in KARNATAKA_DISTRICTS:
        selected = "Mysuru"
    return render_template("statewatch.html", districts=districts, layer=layer, layer_name=STATEWATCH_LAYERS[layer][0], selected=selected, detail=KARNATAKA_DISTRICTS[selected])


@app.route("/crop-doctor", methods=["GET", "POST"])
@login_required
def crop_doctor():
    user_fields = FieldLocation.query.filter_by(user_id=current_user.id).order_by(FieldLocation.id.asc()).all()
    report = None
    if request.method == "POST":
        image = request.files.get("image")
        if image is None or not image.filename:
            flash("Choose a crop image to create a report.", "danger")
            return redirect(url_for("crop_doctor"))
        extension = os.path.splitext(secure_filename(image.filename))[1].lower()
        if extension not in {".jpg", ".jpeg", ".png", ".webp"}:
            flash("Upload a JPG, PNG, or WebP crop image.", "danger")
            return redirect(url_for("crop_doctor"))
        signature = image.stream.read(12)
        image.stream.seek(0)
        valid_signature = (
            (extension in {".jpg", ".jpeg"} and signature.startswith(b"\xff\xd8\xff"))
            or (extension == ".png" and signature.startswith(b"\x89PNG\r\n\x1a\n"))
            or (extension == ".webp" and signature.startswith(b"RIFF") and signature[8:12] == b"WEBP")
        )
        if not valid_signature:
            flash("The uploaded file content does not match a supported image format.", "danger")
            return redirect(url_for("crop_doctor"))
        crop = request.form.get("crop", "").strip()
        growth_stage = request.form.get("growth_stage", "").strip()
        symptoms = request.form.get("symptoms", "").strip()
        requested_field_id = request.form.get("field_id", "").strip()
        field = field_for_user(requested_field_id) if requested_field_id else None
        if requested_field_id and field is None:
            flash("Select one of your saved fields.", "danger")
            return redirect(url_for("crop_doctor"))
        if not crop or not growth_stage:
            flash("Select a crop and growth stage for the report.", "danger")
            return redirect(url_for("crop_doctor"))
        os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
        filename = secrets.token_hex(16) + extension
        image.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
        water_query = WaterReading.query.filter_by(user_id=current_user.id)
        if field:
            water_query = water_query.filter_by(field_id=field.id)
        latest_water = water_query.order_by(WaterReading.recorded_at.desc()).first()
        latest_level = WaterLevelReading.query.filter_by(user_id=current_user.id, field_id=field.id).order_by(WaterLevelReading.reading_date.desc()).first() if field else None
        weather, offline = weather_for_field(field)
        missing = []
        if not weather or weather.get("temperature") is None:
            missing.append("weather and temperature")
        if not field or field.soil_moisture is None:
            missing.append("soil moisture")
        if not field or field.soil_temperature is None:
            missing.append("soil temperature")
        if not latest_water:
            missing.append("water pH, TDS, and EC")
        if not latest_level:
            missing.append("field water availability")
        missing.extend(["recent rainfall history", "recent irrigation history"])
        environmental_comparison = []
        if field and field.soil_moisture is not None and field.soil_moisture < 25:
            environmental_comparison.append("User-submitted soil moisture is low; this may indicate water stress but does not establish a cause.")
        if weather and weather.get("temperature") is not None and weather["temperature"] >= 35:
            environmental_comparison.append("Weather data reports a high temperature; inspect the crop and verify locally.")
        if weather and weather.get("rain_probability") is not None and weather["rain_probability"] >= 60:
            environmental_comparison.append("Forecast rain probability is elevated; verify field moisture before irrigation.")
        if latest_water and latest_water.analysis:
            water_status = json.loads(latest_water.analysis).get("overall_status")
            if water_status in {"Caution", "Poor"}:
                environmental_comparison.append(f"The latest field-linked water screening is {water_status}; retest or seek expert advice.")
        if not environmental_comparison:
            environmental_comparison.append("No specific environmental stress signal could be established from the available field-linked readings.")
        report_data = {
            "symptom_summary": symptoms or "No symptom description was supplied. The uploaded image is stored, but no image-recognition model is connected to describe visible symptoms.",
            "possible_causes": [
                "If yellowing is present, possible causes can include nutrient availability, water stress, root conditions, or pests; an image alone cannot distinguish them.",
                "Weather or water-quality stress may contribute, but the available measurements are insufficient to establish a cause."
            ],
            "contextual_evidence": {
                "field": field.name if field else "Unavailable",
                "crop": crop,
                "growth_stage": growth_stage,
                "season": field.season if field else "Unavailable",
                "soil_type": f"{field.soil_type} (user-submitted; not laboratory verified)" if field else f"{current_user.soil_type} (profile information; not laboratory verified)",
                "district_statewatch": district_risk_for(field) or "Unavailable for this district",
                "weather": weather if weather else "Unavailable (no live or cached weather data)",
                "weather_source": weather.get("source") if weather else "Unavailable",
                "soil_moisture": f"{field.soil_moisture}% ({field.soil_reading_source.replace('_', ' ')})" if field and field.soil_moisture is not None else "Unavailable",
                "soil_temperature": f"{field.soil_temperature} °C ({field.soil_reading_source.replace('_', ' ')})" if field and field.soil_temperature is not None else "Unavailable",
                "water": {"pH": latest_water.pH, "TDS": latest_water.tds, "EC": latest_water.ec, "temperature": latest_water.temperature, "turbidity": latest_water.turbidity, "source": latest_water.source_type} if latest_water else "Unavailable",
                "current_hourly_precipitation_mm": weather.get("rainfall") if weather else "Unavailable",
                "water_availability": f"{latest_level.current_level}% (field-linked reading)" if latest_level else "Unavailable",
                "recent_rainfall_history": "Unavailable; the connected forecast endpoint does not provide field rainfall history",
                "recent_irrigation": "Unavailable; irrigation events are not recorded",
            },
            "environmental_comparison": environmental_comparison,
            "uncertainty": "High uncertainty. This is a preliminary, rules-based report; no image-analysis or diagnostic AI model is connected. It is not a disease diagnosis.",
            "missing_data": missing,
            "suggested_checks": [
                "Inspect several plants and both leaf surfaces; note whether symptoms are spreading or limited to older/newer leaves.",
                "Verify soil moisture and drainage at root depth, and check recent irrigation and rainfall locally.",
                "Compare symptoms with a local agricultural extension officer before applying any pesticide or treatment."
            ],
            "next_steps": ["Record the symptom pattern and date, then recheck after field conditions stabilize.", "Avoid applying treatments based only on this report."],
            "expert_guidance": "Consult a qualified agricultural expert or local extension service if symptoms spread, plants wilt rapidly, or the crop is at risk.",
            "analysis_status": "INCOMPLETE — missing " + ", ".join(missing) if missing else "INCOMPLETE — image-recognition model unavailable",
        }
        saved = CropDoctorReport(
            user_id=current_user.id, field_id=field.id if field else None, image_filename=filename,
            crop=crop, growth_stage=growth_stage, report_json=json.dumps(report_data),
        )
        db.session.add(saved)
        db.session.commit()
        report = {"id": saved.id, "image_filename": filename, "crop": crop, "growth_stage": growth_stage, "data": report_data}
    reports = CropDoctorReport.query.filter_by(user_id=current_user.id).order_by(CropDoctorReport.created_at.desc()).limit(5).all()
    return render_template("crop_doctor.html", fields=user_fields, report=report, reports=reports)


@app.route("/crop-images/<filename>")
@login_required
def crop_image(filename):
    report = CropDoctorReport.query.filter_by(user_id=current_user.id, image_filename=filename).first_or_404()
    return send_from_directory(app.config["UPLOAD_FOLDER"], report.image_filename)


@app.route("/notifications", methods=["GET", "POST"])
@login_required
def notifications():
    preferences = ensure_preferences(current_user.id)
    if request.method == "POST":
        for key in ("weather_alerts", "soil_alerts", "water_alerts", "crop_alerts", "irrigation_alerts", "email_alerts"):
            setattr(preferences, key, request.form.get(key) == "on")
        db.session.commit()
        flash("Notification preferences saved. Email delivery requires an SMTP service to be configured.", "info")
        return redirect(url_for("notifications"))
    items = UserNotification.query.filter_by(user_id=current_user.id).order_by(UserNotification.created_at.desc()).limit(100).all()
    return render_template("notifications.html", notifications=items, preferences=preferences)


@app.post("/notifications/<int:notification_id>/read")
@login_required
def mark_notification_read(notification_id):
    item = UserNotification.query.filter_by(id=notification_id, user_id=current_user.id).first_or_404()
    item.is_read = True
    db.session.commit()
    return redirect(url_for("notifications"))


@app.post("/api/krishimitra")
@login_required
def krishimitra():
    payload = request.get_json(silent=True) or {}
    question = str(payload.get("message", "")).strip()[:1000]
    language = payload.get("language", "English")
    if language not in {"English", "Kannada", "Hindi"}:
        language = "English"
    field = field_for_user(payload.get("field_id")) or field_for_user(session.get("selected_field_id"))
    weather, _offline = weather_for_field(field)
    water_query = WaterReading.query.filter_by(user_id=current_user.id)
    if field:
        water_query = water_query.filter_by(field_id=field.id)
    latest_water = water_query.order_by(WaterReading.recorded_at.desc()).first()
    question_lower = question.lower()
    intent = "general"
    if any(word in question_lower for word in ("rain", "ಮಳೆ", "बारिश")):
        intent = "rain"
        if weather and weather.get("rain_probability") is not None:
            answer = f"{weather['rain_probability']}% rain probability. Source: {weather['source']}. This is a forecast probability, not a guarantee."
        else:
            answer = "Weather is unavailable for this field right now; no live rain forecast can be confirmed."
    elif any(word in question_lower for word in ("irrigat", "water my", "ನೀರು", "सिंचाई")):
        intent = "irrigation"
        latest_water = WaterReading.query.filter_by(user_id=current_user.id, field_id=field.id).order_by(WaterReading.recorded_at.desc()).first() if field else None
        latest_level = WaterLevelReading.query.filter_by(user_id=current_user.id, field_id=field.id).order_by(WaterLevelReading.reading_date.desc()).first() if field else None
        answer = crop_guidance(field, weather, latest_water, latest_level)
        if field is None:
            answer += " Save and select a field to use its location and readings."
    elif any(word in question_lower for word in ("water quality", "irrigation water", "ನೀರಿನ ಗುಣ", "पानी की गुणवत्ता")):
        intent = "water"
        answer = f"Your latest recorded water test is {latest_water.analysis and json.loads(latest_water.analysis).get('overall_status', 'available') or 'available'} (pH {latest_water.pH}, TDS {latest_water.tds} mg/L, EC {latest_water.ec} dS/m). This is a screening result, not a laboratory certification." if latest_water else "No water test is recorded yet. Add a water test before assessing irrigation suitability."
    elif any(word in question_lower for word in ("moisture", "ಮಣ್ಣಿನ ತೇವಾಂಶ", "नमी")):
        intent = "moisture"
        if any(word in question_lower for word in ("why", "ಯಾಕೆ", "ಏಕೆ", "क्यों")):
            answer = "Low soil moisture can have several causes, including limited irrigation, dry weather, soil drainage, or a sensor issue. Check the reading manually and review recent rainfall before acting."
        else:
            answer = f"Recorded soil moisture: {field.soil_moisture}% (user-submitted)." if field and field.soil_moisture is not None else "Soil moisture is not available for the selected field. Add a field reading or connect an authenticated sensor."
    elif any(word in question_lower for word in ("temperature", "ತಾಪಮಾನ", "तापमान")):
        intent = "temperature"
        answer = f"Current weather temperature: {weather['temperature']} °C ({weather['source']}). Crop temperature needs depend on crop and growth stage; consult local crop guidance." if weather and weather.get("temperature") is not None else "Weather temperature is unavailable for the selected field; no live value can be confirmed."
    elif any(word in question_lower for word in ("crop", "suitable", "ಬೆಳೆ", "फसल")):
        intent = "crop"
        answer = f"Your selected crop is {field.crop}, growth stage {field.growth_stage}, season {field.season}, and recorded soil type {field.soil_type}. A suitable crop choice also depends on water availability and local advice; this assistant cannot validate a new crop choice without those details." if field else "Save a field with its crop, soil, water, and location details to get context-aware guidance."
    elif any(word in question_lower for word in ("extreme", "heat", "storm", "weather", "ಬಿಸಿ", "गर्मी")):
        intent = "extreme"
        answer = "Check a verified local forecast, inspect soil moisture and crop stage, and follow district agricultural advisories. Avoid pesticide or irrigation changes based only on this assistant."
    else:
        answer = "I can help with crop suitability, irrigation, rainfall, soil moisture, water quality, and extreme weather. Answers use saved field information and available data only."
    localized_answers = {
        "Kannada": {
            "rain": f"ಮಳೆ ಸಾಧ್ಯತೆ {weather['rain_probability']}%. ಮೂಲ: {weather['source']}. ಇದು ಮುನ್ಸೂಚನೆ ಮಾತ್ರ, ಖಚಿತವಲ್ಲ." if weather and weather.get("rain_probability") is not None else "ಈ ಕ್ಷೇತ್ರದ ಹವಾಮಾನ ಲಭ್ಯವಿಲ್ಲ. ಈಗಿನ ಮಳೆ ಮುನ್ಸೂಚನೆಯನ್ನು ದೃಢೀಕರಿಸಲಾಗುವುದಿಲ್ಲ.",
            "irrigation": "ನೀರಾವರಿ ಬದಲಿಸುವ ಮೊದಲು ಮಣ್ಣಿನ ತೇವಾಂಶ, ಮಳೆ ಮುನ್ಸೂಚನೆ ಮತ್ತು ನೀರಿನ ಲಭ್ಯತೆಯನ್ನು ಪರಿಶೀಲಿಸಿ. ಇದು ನಿಯಮಾಧಾರಿತ ಮಾರ್ಗದರ್ಶನ ಮಾತ್ರ.",
            "water": "ನೀರಿನ ಪರೀಕ್ಷೆಯ ಮಾಹಿತಿ ಲಭ್ಯವಿದೆ. ಇದು ಪ್ರಾಥಮಿಕ ಪರಿಶೀಲನೆ ಮಾತ್ರ; ಪ್ರಯೋಗಾಲಯ ಪ್ರಮಾಣಪತ್ರವಲ್ಲ." if latest_water else "ನೀರಿನ ಪರೀಕ್ಷೆ ದಾಖಲಾಗಿಲ್ಲ. ನೀರಾವರಿ ನೀರಿನ ಗುಣಮಟ್ಟ ಪರಿಶೀಲಿಸಲು ಮೊದಲು ಪರೀಕ್ಷೆ ದಾಖಲಿಸಿ.",
            "moisture": "ಮಣ್ಣಿನ ತೇವಾಂಶ ಕಡಿಮೆಯಾಗಲು ಒಣ ಹವಾಮಾನ, ಕಡಿಮೆ ನೀರಾವರಿ, ಮಣ್ಣಿನ ಒಳಚರಂಡಿ ಅಥವಾ ಸೆನ್ಸರ್ ಸಮಸ್ಯೆ ಕಾರಣವಾಗಿರಬಹುದು. ಕ್ಷೇತ್ರದಲ್ಲಿ ಪರಿಶೀಲಿಸಿ." if any(word in question_lower for word in ("why", "ಯಾಕೆ", "ಏಕೆ", "क्यों")) else (f"ದಾಖಲಾದ ಮಣ್ಣಿನ ತೇವಾಂಶ: {field.soil_moisture}% (ಬಳಕೆದಾರರು ದಾಖಲಿಸಿದ್ದಾರೆ)." if field and field.soil_moisture is not None else "ಈ ಕ್ಷೇತ್ರದ ಮಣ್ಣಿನ ತೇವಾಂಶ ಲಭ್ಯವಿಲ್ಲ."),
            "temperature": f"ದಾಖಲಾದ ಹವಾಮಾನ ತಾಪಮಾನ {weather['temperature']} °C. ಬೆಳೆ ಹಂತಕ್ಕೆ ತಕ್ಕ ಸಲಹೆಗಾಗಿ ಸ್ಥಳೀಯ ಕೃಷಿ ತಜ್ಞರನ್ನು ಸಂಪರ್ಕಿಸಿ." if weather and weather.get("temperature") is not None else "ಈ ಕ್ಷೇತ್ರದ ಹವಾಮಾನ ತಾಪಮಾನ ಲಭ್ಯವಿಲ್ಲ.",
            "crop": f"ಆಯ್ದ ಬೆಳೆ {field.crop}, ಬೆಳವಣಿಗೆ ಹಂತ {field.growth_stage}, ಋತು {field.season}. ಬೆಳೆ ಆಯ್ಕೆ ಮಣ್ಣು, ನೀರು ಮತ್ತು ಋತುವಿನ ಮೇಲೆ ಅವಲಂಬಿತವಾಗಿದೆ." if field else "ಬೆಳೆ ಸಲಹೆಗೆ ಮೊದಲು ನಿಮ್ಮ ಕ್ಷೇತ್ರ ಮತ್ತು ಬೆಳೆಯ ವಿವರಗಳನ್ನು ಉಳಿಸಿ.",
            "extreme": "ಸ್ಥಳೀಯ ಅಧಿಕೃತ ಮುನ್ಸೂಚನೆ ಪರಿಶೀಲಿಸಿ. ಮಣ್ಣಿನ ತೇವಾಂಶ ಮತ್ತು ಬೆಳೆಯ ಹಂತ ಗಮನಿಸಿ; ಈ ಸಹಾಯಕನ ಆಧಾರದಲ್ಲಿ ಮಾತ್ರ ಕ್ರಮ ಕೈಗೊಳ್ಳಬೇಡಿ.",
            "general": "ಬೆಳೆ ಆಯ್ಕೆ, ನೀರಾವರಿ, ಮಳೆ, ಮಣ್ಣಿನ ತೇವಾಂಶ, ನೀರಿನ ಗುಣಮಟ್ಟ ಅಥವಾ ತೀವ್ರ ಹವಾಮಾನದ ಬಗ್ಗೆ ಕೇಳಿ.",
        },
        "Hindi": {
            "rain": f"बारिश की संभावना {weather['rain_probability']}% है। स्रोत: {weather['source']}। यह पूर्वानुमान है, गारंटी नहीं।" if weather and weather.get("rain_probability") is not None else "इस खेत के लिए मौसम उपलब्ध नहीं है; बारिश की लाइव जानकारी की पुष्टि नहीं हो सकती।",
            "irrigation": "सिंचाई बदलने से पहले मिट्टी की नमी, बारिश का पूर्वानुमान और पानी की उपलब्धता जाँचें। यह केवल नियम-आधारित मार्गदर्शन है।",
            "water": "पानी की जाँच दर्ज है। यह प्रारंभिक जाँच है, प्रयोगशाला प्रमाणपत्र नहीं।" if latest_water else "पानी की जाँच दर्ज नहीं है। सिंचाई की उपयुक्तता देखने के लिए पहले जाँच दर्ज करें।",
            "moisture": "कम नमी के कारणों में सूखा मौसम, कम सिंचाई, मिट्टी की जल निकासी या सेंसर की समस्या शामिल हो सकती है। खेत में जाँच करें।" if any(word in question_lower for word in ("why", "याकೆ", "ಏಕೆ", "क्यों")) else (f"दर्ज मिट्टी की नमी: {field.soil_moisture}% (उपयोगकर्ता द्वारा दर्ज)।" if field and field.soil_moisture is not None else "इस खेत की मिट्टी की नमी उपलब्ध नहीं है।"),
            "temperature": f"दर्ज मौसम तापमान {weather['temperature']} °C है। फसल चरण के अनुसार सलाह के लिए स्थानीय कृषि विशेषज्ञ से पूछें।" if weather and weather.get("temperature") is not None else "इस खेत का मौसम तापमान उपलब्ध नहीं है।",
            "crop": f"चुनी फसल {field.crop}, विकास चरण {field.growth_stage}, मौसम {field.season} है। फसल का चयन मिट्टी, पानी और मौसम पर निर्भर करता है।" if field else "सलाह के लिए पहले खेत और फसल का विवरण सहेजें।",
            "extreme": "स्थानीय आधिकारिक पूर्वानुमान देखें। मिट्टी की नमी और फसल चरण जाँचें; केवल इस सहायक के आधार पर कदम न उठाएँ।",
            "general": "फसल चयन, सिंचाई, बारिश, मिट्टी की नमी, पानी की गुणवत्ता या खराब मौसम के बारे में पूछें।",
        },
    }
    localized = localized_answers.get(language, {}).get(intent, answer)
    return jsonify({"answer": localized, "language": language, "assistant_mode": "Rule-based guidance; no external AI model connected.", "context": {"field": field.name if field else None, "weather_source": weather.get("source") if weather else None}})


@app.route("/api/health")
def api_health():
    return jsonify({"status": "ok", "service": "AquaCrop Intelligence", "mode": os.environ.get("AQUACROP_MODE", "demo").lower()})


@app.route("/api/esp32", methods=["POST"])
def esp32_api():
    if os.environ.get("AQUACROP_MODE", "demo").lower() == "real":
        return jsonify({"error": "Use the authenticated field sensor endpoint in REAL mode."}), 401
    payload = request.get_json(silent=True) or {}
    required_fields = ["pH", "tds", "ec", "temperature", "turbidity"]
    if not all(field in payload for field in required_fields):
        return jsonify({"error": "Missing required sensor values"}), 400

    analysis = analyze_water_quality(payload)
    return jsonify({
        "status": "received",
        "analysis": analysis,
        "note": "DEMO mode only; this endpoint does not authenticate or persist sensor readings.",
    })


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1", host="0.0.0.0", port=5000)
