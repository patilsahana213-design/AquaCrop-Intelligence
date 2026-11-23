from __future__ import annotations

from datetime import datetime, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from flask_sqlalchemy import SQLAlchemy


db = SQLAlchemy()


class User(db.Model, UserMixin):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    mobile_number = db.Column(db.String(30), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    state = db.Column(db.String(80), nullable=False)
    district = db.Column(db.String(80), nullable=False)
    village = db.Column(db.String(80), nullable=False)
    farm_location = db.Column(db.String(200), nullable=False)
    land_area = db.Column(db.Float, default=0.0)
    soil_type = db.Column(db.String(80), nullable=False)
    main_crop = db.Column(db.String(80), nullable=False)
    preferred_language = db.Column(db.String(60), default="English")
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class WaterReading(db.Model):
    __tablename__ = "water_readings"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    pH = db.Column(db.Float, nullable=False)
    tds = db.Column(db.Float, nullable=False)
    ec = db.Column(db.Float, nullable=False)
    temperature = db.Column(db.Float, nullable=False)
    turbidity = db.Column(db.Float, nullable=False)
    water_source = db.Column(db.String(60), nullable=False)
    field_id = db.Column(db.Integer, db.ForeignKey("field_locations.id"))
    source_type = db.Column(db.String(40), nullable=False, default="user_submitted")
    recorded_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    analysis = db.Column(db.Text, default="{}")

    user = db.relationship("User", backref=db.backref("water_readings", lazy=True))
    field = db.relationship("FieldLocation", backref=db.backref("water_readings", lazy=True))


class WaterLevelReading(db.Model):
    __tablename__ = "water_level_readings"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    current_level = db.Column(db.Float, nullable=False)
    previous_level = db.Column(db.Float, nullable=False)
    change_value = db.Column(db.Float, default=0.0)
    percentage_change = db.Column(db.Float, default=0.0)
    reading_date = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    note = db.Column(db.String(200), default="DEMO DATA")
    field_id = db.Column(db.Integer, db.ForeignKey("field_locations.id"))

    user = db.relationship("User", backref=db.backref("water_level_readings", lazy=True))
    field = db.relationship("FieldLocation", backref=db.backref("water_level_readings", lazy=True))


class FieldLocation(db.Model):
    __tablename__ = "field_locations"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    location_text = db.Column(db.String(240), nullable=False)
    district = db.Column(db.String(80), nullable=False)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    crop = db.Column(db.String(80), nullable=False)
    soil_type = db.Column(db.String(80), nullable=False, default="Unknown")
    growth_stage = db.Column(db.String(80), default="Unknown")
    season = db.Column(db.String(40), default="Unknown")
    sensor_device = db.Column(db.String(120))
    sensor_token_hash = db.Column(db.String(255))
    soil_moisture = db.Column(db.Float)
    soil_temperature = db.Column(db.Float)
    soil_reading_source = db.Column(db.String(40), default="user_submitted", nullable=False)
    soil_reading_updated_at = db.Column(db.DateTime)
    latest_weather_json = db.Column(db.Text)
    weather_updated_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    user = db.relationship("User", backref=db.backref("fields", lazy=True, cascade="all, delete-orphan"))


class SensorReading(db.Model):
    __tablename__ = "sensor_readings"

    id = db.Column(db.Integer, primary_key=True)
    field_id = db.Column(db.Integer, db.ForeignKey("field_locations.id"), nullable=False)
    payload_json = db.Column(db.Text, nullable=False)
    recorded_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    field = db.relationship("FieldLocation", backref=db.backref("sensor_readings", lazy=True, cascade="all, delete-orphan"))


class UserNotification(db.Model):
    __tablename__ = "user_notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    category = db.Column(db.String(50), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    is_read = db.Column(db.Boolean, default=False, nullable=False)

    user = db.relationship("User", backref=db.backref("notifications", lazy=True, cascade="all, delete-orphan"))


class NotificationPreference(db.Model):
    __tablename__ = "notification_preferences"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    weather_alerts = db.Column(db.Boolean, default=True, nullable=False)
    soil_alerts = db.Column(db.Boolean, default=True, nullable=False)
    water_alerts = db.Column(db.Boolean, default=True, nullable=False)
    crop_alerts = db.Column(db.Boolean, default=True, nullable=False)
    irrigation_alerts = db.Column(db.Boolean, default=True, nullable=False)
    email_alerts = db.Column(db.Boolean, default=False, nullable=False)

    user = db.relationship("User", backref=db.backref("notification_preferences", uselist=False, cascade="all, delete-orphan"))


class CropDoctorReport(db.Model):
    __tablename__ = "crop_doctor_reports"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    field_id = db.Column(db.Integer, db.ForeignKey("field_locations.id"))
    image_filename = db.Column(db.String(180), nullable=False)
    crop = db.Column(db.String(80), nullable=False)
    growth_stage = db.Column(db.String(80), nullable=False)
    report_json = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    field = db.relationship("FieldLocation")
    user = db.relationship("User", backref=db.backref("crop_doctor_reports", lazy=True, cascade="all, delete-orphan"))
