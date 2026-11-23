# AquaCrop Intelligence

AquaCrop Intelligence is a Flask-based agricultural monitoring platform with farmer registration, email login, dashboard analytics, water quality testing, and water level monitoring. Optional modules add field locations, weather, notifications, Karnataka Statewatch sample layers, a transparent KrishiMitra assistant, and preliminary Crop Doctor reports.

## Features
- Farmer registration and login with hashed passwords
- Responsive landing page and navigation
- Personalized dashboard with charts
- Water quality analysis using documented agricultural reference ranges
- Water level monitoring with demo data labeling
- REST API endpoint for future ESP32 sensor integration
- Modular analysis logic ready for future ML enhancements
- Multiple field locations with explicitly requested GPS or manual coordinates
- DEMO weather samples, or REAL Open-Meteo forecasts when coordinates and connectivity are available
- Authenticated field sensor endpoint with one-time bearer-token provisioning in REAL mode
- Karnataka Statewatch with clearly marked sample district conditions (not statewide live monitoring)
- KrishiMitra rule-based chat in English, Kannada, and Hindi; no external AI model is implied
- Crop Doctor image reports that clearly identify missing data and do not claim image-based diagnosis
- Notification history, read status, and configurable alert preferences

## Run locally
1. Open a terminal in this folder.
2. Install dependencies:
   `python -m pip install -r requirements.txt`
3. Start the application:
   `python app.py`
4. Visit:
   `http://127.0.0.1:5000/`

## Data modes and integrations

The app defaults to `AQUACROP_MODE=demo`. Demo weather values and Statewatch district conditions are simulated and labeled; they are not current forecasts or verified district reports. Users can register with an email address to try the dashboard.

Set `AQUACROP_MODE=real` to request forecasts from Open-Meteo for saved field coordinates. Open-Meteo does not require an API key. Network failures display cached weather with its original update time, or an offline/unavailable message when no cached result exists.

In REAL mode, field devices can post JSON readings to `/api/fields/<field_id>/sensor` using the field's one-time provisioned bearer token. Tokens are stored as password hashes. The legacy `/api/esp32` endpoint is demo-only and does not persist or authenticate readings.

`AQUACROP_SECRET_KEY` should be set to a unique secret outside local development. `AQUACROP_DATABASE_URI` can override the default SQLite database URI. `FLASK_DEBUG=1` opts into the development debugger; it is disabled by default. Email delivery and external AI/image recognition require providers that are not configured in this project; their absence is called out in the interface.

## Notes
- Simulated weather, district, and sensor values must not be treated as real sensor readings or live monitoring.
- The architecture is prepared for future ESP32 sensor integration without replacing the website structure.
