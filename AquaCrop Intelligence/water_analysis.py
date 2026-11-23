from __future__ import annotations

from typing import Any, Dict, List

REFERENCE_RANGES = {
    "pH": {"min": 6.5, "max": 8.5, "unit": "pH units", "description": "Slightly acidic to neutral water is suitable for most crops."},
    "tds": {"min": 0, "max": 500, "unit": "mg/L", "description": "Total dissolved solids under 500 mg/L is generally suitable for irrigation."},
    "ec": {"min": 0, "max": 1.5, "unit": "dS/m", "description": "Electrical conductivity below 1.5 dS/m is often acceptable for many crops."},
    "temperature": {"min": 20, "max": 35, "unit": "°C", "description": "Warm but not extreme temperatures support healthy crop growth."},
    "turbidity": {"min": 0, "max": 5, "unit": "NTU", "description": "Lower turbidity indicates clearer water with fewer suspended solids."},
}


def analyze_water_quality(reading: Dict[str, Any]) -> Dict[str, Any]:
    """Provide a transparent, rule-based irrigation water assessment."""
    parameter_details: List[Dict[str, Any]] = []
    concerns: List[str] = []
    next_steps: List[str] = []
    score = 100

    for name, spec in REFERENCE_RANGES.items():
        value = reading.get(name)
        if value is None:
            continue

        min_value = spec["min"]
        max_value = spec["max"]
        label = name.upper()
        if name == "pH":
            label = "pH"
        elif name == "tds":
            label = "TDS"
        elif name == "ec":
            label = "EC"
        elif name == "temperature":
            label = "Water Temperature"
        elif name == "turbidity":
            label = "Turbidity"

        if value < min_value or value > max_value:
            score -= 18
            concerns.append(f"{label} is outside the recommended agricultural range ({min_value}–{max_value} {spec['unit']}).")
            next_steps.append(f"Check {label.lower()} and adjust water management or treatment before irrigation.")

        status = "Within range" if min_value <= value <= max_value else "Needs attention"
        parameter_details.append(
            {
                "name": label,
                "value": round(float(value), 2),
                "unit": spec["unit"],
                "reference_range": f"{min_value}–{max_value} {spec['unit']}",
                "status": status,
                "description": spec["description"],
            }
        )

    if not concerns:
        overall_status = "Good"
        summary = "The recorded water quality appears suitable for irrigation based on the selected indicators. Continue routine monitoring."
    elif score >= 70:
        overall_status = "Caution"
        summary = "Most parameters are acceptable, but a few readings require attention. Review management actions and consider retesting."
    else:
        overall_status = "Poor"
        summary = "This water source shows significant quality concerns. Consider corrective action, treatment, or laboratory testing."

    if not next_steps:
        next_steps = [
            "Maintain regular testing to track changes over time.",
            "Use the dashboard to compare water quality trends before irrigation planning.",
        ]

    if overall_status == "Good":
        next_steps = [
            "Continue routine sampling to detect changes early.",
            "Compare results across seasons to support crop planning.",
        ]

    return {
        "overall_status": overall_status,
        "summary": summary,
        "score": max(0, min(100, score)),
        "concerns": concerns,
        "next_steps": next_steps,
        "parameter_details": parameter_details,
    }
