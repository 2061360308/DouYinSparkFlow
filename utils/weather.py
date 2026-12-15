"""天气获取：Open-Meteo 地理编码 + 天气预报（免密钥）。"""

from __future__ import annotations

import requests

GEO_API = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_API = "https://api.open-meteo.com/v1/forecast"
DEFAULT_TIMEOUT = 12

WMO_WEATHER = {
    0: "晴", 1: "晴间多云", 2: "多云", 3: "阴",
    45: "有雾", 48: "雾凇",
    51: "毛毛雨", 53: "小雨", 55: "中雨",
    56: "冻毛毛雨", 57: "冻雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "冻雨", 67: "强冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "米雪",
    80: "阵雨", 81: "中阵雨", 82: "强阵雨",
    85: "阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "强雷暴伴冰雹",
}


def _timeout_value(timeout) -> float:
    try:
        value = float(timeout)
    except (TypeError, ValueError):
        return float(DEFAULT_TIMEOUT)
    return value if value > 0 else float(DEFAULT_TIMEOUT)


def _round_temperature(value):
    if value is None:
        return None
    try:
        return round(float(value))
    except (TypeError, ValueError):
        return None


def request_weather(city, timeout=DEFAULT_TIMEOUT) -> str:
    """按城市名查询天气并格式化为文本；失败时返回 [error] 占位文本。"""
    city_name = str(city or "").strip()
    if not city_name:
        return "[error] 无法获取天气：缺少城市名称"
    timeout_value = _timeout_value(timeout)
    headers = {"User-Agent": "DouYinSparkFlow/1.0"}
    try:
        geo_response = requests.get(
            GEO_API,
            params={
                "name": city_name,
                "count": 1,
                "language": "zh",
                "format": "json",
            },
            timeout=timeout_value,
            headers=headers,
        )
        geo_response.raise_for_status()
        geo = geo_response.json() or {}
        results = geo.get("results") or []
        if not results:
            return f"[error] 无法获取天气：未找到城市「{city_name}」"
        place = results[0]
        latitude = place["latitude"]
        longitude = place["longitude"]
        name = str(place.get("name") or city_name)

        forecast_response = requests.get(
            FORECAST_API,
            params={
                "latitude": latitude,
                "longitude": longitude,
                "current": "temperature_2m,weather_code",
                "daily": "temperature_2m_max,temperature_2m_min,weather_code",
                "timezone": "Asia/Shanghai",
                "forecast_days": 1,
            },
            timeout=timeout_value,
            headers=headers,
        )
        forecast_response.raise_for_status()
        forecast = forecast_response.json() or {}
        current = forecast.get("current") or {}
        daily = forecast.get("daily") or {}
        raw_code = current.get("weather_code")
        if raw_code is None:
            daily_codes = daily.get("weather_code") or []
            raw_code = daily_codes[0] if daily_codes else 0
        try:
            code = int(raw_code)
        except (TypeError, ValueError):
            code = 0
        description = WMO_WEATHER.get(code, "未知")

        line = f"{name}：{description}"
        daily_lows = daily.get("temperature_2m_min") or []
        daily_highs = daily.get("temperature_2m_max") or []
        low = _round_temperature(daily_lows[0] if daily_lows else None)
        high = _round_temperature(daily_highs[0] if daily_highs else None)
        if low is not None and high is not None:
            line += f"，{low}~{high}℃"
        current_temp = _round_temperature(current.get("temperature_2m"))
        if current_temp is not None:
            line += f"（现在 {current_temp}℃）"
        return line
    except Exception:
        return "[error] 无法获取天气"
