# -*- coding: utf-8 -*-
"""Curated Country & Regional Gazetteer (`regional_gazetteer.py`) + dynamic Open-Meteo country resolver.

Zero external dependencies: provides geographically balanced city grids with Arabic/English names,
coordinates, and climate subregions for 7 world regions and 13 Arab countries (including 13-city
5-subregion coverage for Egypt), plus Open-Meteo Geocoding resolution for any other country worldwide.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.parse
import urllib.request

from .addon_meta import ADDON_VERSION

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"

_FEATURE_PRIORITY = {
	"PPLC": 0,   # National capital
	"PPLA": 1,   # First-order admin seat
	"PPLA2": 2,  # Second-order admin seat
	"PPLA3": 3,
	"PPL": 4,
}


@dataclass(frozen=True)
class RegionalCity:
	name_ar: str
	name_en: str
	latitude: float
	longitude: float
	subregion_ar: str
	subregion_en: str


@dataclass(frozen=True)
class RegionalPreset:
	id: str
	kind: str  # "country" | "region"
	name_ar: str
	name_en: str
	cities: Tuple[RegionalCity, ...]


def _c(
	ar: str,
	en: str,
	lat: float,
	lon: float,
	sub_ar: str,
	sub_en: str,
) -> RegionalCity:
	return RegionalCity(ar, en, lat, lon, sub_ar, sub_en)


# --- Curated Countries (Detailed Internal Coverage) ---
_COUNTRIES: Tuple[RegionalPreset, ...] = (
	RegionalPreset(
		id="egypt",
		kind="country",
		name_ar="جمهورية مصر العربية",
		name_en="Egypt",
		cities=(
			_c("الإسكندرية", "Alexandria", 31.2001, 29.9187, "السواحل الشمالية", "Northern Coast"),
			_c("مرسى مطروح", "Marsa Matruh", 31.3543, 27.2373, "السواحل الشمالية", "Northern Coast"),
			_c("بورسعيد", "Port Said", 31.2653, 32.3019, "السواحل الشمالية", "Northern Coast"),
			_c("القاهرة", "Cairo", 30.0444, 31.2357, "الوجه البحري والقاهرة الكبرى", "Lower Egypt & Greater Cairo"),
			_c("طنطا", "Tanta", 30.7865, 31.0004, "الوجه البحري والقاهرة الكبرى", "Lower Egypt & Greater Cairo"),
			_c("الإسماعيلية", "Ismailia", 30.5965, 32.2715, "مدن القناة", "Suez Canal Cities"),
			_c("شرم الشيخ", "Sharm El-Sheikh", 27.9158, 34.3300, "سيناء والبحر الأحمر", "Sinai & Red Sea"),
			_c("الغردقة", "Hurghada", 27.2579, 33.8116, "سيناء والبحر الأحمر", "Sinai & Red Sea"),
			_c("المنيا", "Minya", 28.0871, 30.7618, "الصعيد والصحراء الغربية", "Upper Egypt & Western Desert"),
			_c("أسيوط", "Asyut", 27.1809, 31.1837, "الصعيد والصحراء الغربية", "Upper Egypt & Western Desert"),
			_c("الأقصر", "Luxor", 25.6872, 32.6396, "الصعيد والصحراء الغربية", "Upper Egypt & Western Desert"),
			_c("أسوان", "Aswan", 24.0889, 32.8998, "الصعيد والصحراء الغربية", "Upper Egypt & Western Desert"),
			_c("الخارجة (الوادي الجديد)", "Kharga (New Valley)", 25.4390, 30.5586, "الصعيد والصحراء الغربية", "Upper Egypt & Western Desert"),
		),
	),
	RegionalPreset(
		id="saudi_arabia",
		kind="country",
		name_ar="المملكة العربية السعودية",
		name_en="Saudi Arabia",
		cities=(
			_c("الرياض", "Riyadh", 24.7136, 46.6753, "المنطقة الوسطى", "Central Region"),
			_c("جدة", "Jeddah", 21.4858, 39.1925, "المنطقة الغربية", "Western Region"),
			_c("مكة المكرمة", "Makkah", 21.3891, 39.8579, "المنطقة الغربية", "Western Region"),
			_c("المدينة المنورة", "Madinah", 24.5247, 39.5692, "المنطقة الغربية", "Western Region"),
			_c("الدمام", "Dammam", 26.4207, 50.0888, "المنطقة الشرقية", "Eastern Province"),
			_c("تبوك", "Tabuk", 28.3838, 36.5550, "المنطقة الشمالية", "Northern Region"),
			_c("أبها", "Abha", 18.2164, 42.5053, "المرتفعات الجنوبية", "Southern Highlands"),
			_c("حائل", "Hail", 27.5114, 41.7208, "شمال الوسطى", "North Central"),
		),
	),
	RegionalPreset(
		id="uae",
		kind="country",
		name_ar="الإمارات العربية المتحدة",
		name_en="United Arab Emirates",
		cities=(
			_c("أبوظبي", "Abu Dhabi", 24.4539, 54.3773, "الساحل الغربي", "Western Coast"),
			_c("دبي", "Dubai", 25.2048, 55.2708, "الإمارات الشمالية", "Northern Emirates"),
			_c("الشارقة", "Sharjah", 25.3463, 55.4209, "الإمارات الشمالية", "Northern Emirates"),
			_c("العين", "Al Ain", 24.2075, 55.7447, "المناطق الداخلية", "Inland Oasis"),
			_c("رأس الخيمة", "Ras Al Khaimah", 25.7895, 55.9432, "الإمارات الشمالية", "Northern Emirates"),
			_c("الفجيرة", "Fujairah", 25.1288, 56.3265, "الساحل الشرقي", "East Coast"),
		),
	),
	RegionalPreset(
		id="jordan",
		kind="country",
		name_ar="المملكة الأردنية الهاشمية",
		name_en="Jordan",
		cities=(
			_c("عمّان", "Amman", 31.9454, 35.9284, "الوسط", "Central Highlands"),
			_c("إربد", "Irbid", 32.5568, 35.8469, "الشمال", "Northern Jordan"),
			_c("الزرقاء", "Zarqa", 32.0728, 36.0880, "الوسط الشرقي", "Central East"),
			_c("الكرك", "Karak", 31.1853, 35.7048, "المرتفعات الجنوبية", "Southern Highlands"),
			_c("العقبة", "Aqaba", 29.5321, 35.0063, "خليج العقبة والجنوب", "Aqaba & South"),
		),
	),
	RegionalPreset(
		id="morocco",
		kind="country",
		name_ar="المملكة المغربية",
		name_en="Morocco",
		cities=(
			_c("الرباط", "Rabat", 34.0209, -6.8416, "الساحل الأطلسي", "Atlantic Coast"),
			_c("الدار البيضاء", "Casablanca", 33.5731, -7.5898, "الساحل الأطلسي", "Atlantic Coast"),
			_c("طنجة", "Tangier", 35.7595, -5.8340, "الشمال", "Northern Morocco"),
			_c("فاس", "Fes", 34.0181, -5.0078, "الوسط والداخل", "Inland & Atlas"),
			_c("مراكش", "Marrakesh", 31.6295, -7.9811, "الوسط والداخل", "Inland & Atlas"),
			_c("أكادير", "Agadir", 30.4278, -9.5981, "الجنوب", "Southern Morocco"),
		),
	),
	RegionalPreset(
		id="algeria",
		kind="country",
		name_ar="الجزائر",
		name_en="Algeria",
		cities=(
			_c("الجزائر العاصمة", "Algiers", 36.7538, 3.0588, "السواحل الوسطى", "Central Coast"),
			_c("وهران", "Oran", 35.6971, -0.6308, "الغرب", "Western Coast"),
			_c("قسنطينة", "Constantine", 36.3650, 6.6147, "الشرق", "Eastern Highlands"),
			_c("عنابة", "Annaba", 36.9000, 7.7667, "الشرق", "Eastern Coast"),
			_c("ورقلة", "Ouargla", 31.9493, 5.3250, "الصحراء الشمالية", "Northern Sahara"),
			_c("تمنراست", "Tamanrasset", 22.7850, 5.5228, "أقصى الجنوب", "Deep South"),
		),
	),
	RegionalPreset(
		id="iraq",
		kind="country",
		name_ar="العراق",
		name_en="Iraq",
		cities=(
			_c("بغداد", "Baghdad", 33.3152, 44.3661, "الوسط", "Central Iraq"),
			_c("الموصل", "Mosul", 36.3350, 43.1189, "الشمال", "Northern Iraq"),
			_c("أربيل", "Erbil", 36.1911, 44.0092, "الشمال", "Northern Iraq"),
			_c("النجف", "Najaf", 31.9996, 44.3267, "الفرات الأوسط", "Mid-Euphrates"),
			_c("البصرة", "Basra", 30.5085, 47.7804, "الجنوب", "Southern Iraq"),
		),
	),
	RegionalPreset(
		id="tunisia",
		kind="country",
		name_ar="تونس",
		name_en="Tunisia",
		cities=(
			_c("تونس العاصمة", "Tunis", 36.8065, 10.1815, "الشمال", "Northern Tunisia"),
			_c("بنزرت", "Bizerte", 37.2744, 9.8739, "الشمال", "Northern Tunisia"),
			_c("سوسة", "Sousse", 35.8256, 10.6369, "الساحل والوسط", "Sahel & Central"),
			_c("صفاقس", "Sfax", 34.7406, 10.7603, "الساحل والوسط", "Sahel & Central"),
			_c("توزر", "Tozeur", 33.9197, 8.1335, "الجنوب الصحراوي", "Southern Tunisia"),
		),
	),
	RegionalPreset(
		id="sudan",
		kind="country",
		name_ar="السودان",
		name_en="Sudan",
		cities=(
			_c("الخرطوم", "Khartoum", 15.5007, 32.5599, "الوسط", "Central Sudan"),
			_c("بورتسودان", "Port Sudan", 19.6158, 37.2164, "ساحل البحر الأحمر", "Red Sea Coast"),
			_c("دنقلا", "Dongola", 19.1698, 30.4749, "الشمال", "Northern Sudan"),
			_c("الأبيض", "El-Obeid", 13.1842, 30.2167, "كردفان والغرب", "Kordofan & West"),
			_c("كسلا", "Kassala", 15.4510, 36.3999, "الشرق", "Eastern Sudan"),
		),
	),
	RegionalPreset(
		id="yemen",
		kind="country",
		name_ar="اليمن",
		name_en="Yemen",
		cities=(
			_c("صنعاء", "Sanaa", 15.3694, 44.1910, "المرتفعات الجبلية", "Central Highlands"),
			_c("عدن", "Aden", 12.7855, 45.0187, "السواحل الجنوبية", "Southern Coast"),
			_c("تعز", "Taiz", 13.5795, 44.0209, "المرتفعات الجنوبية", "Southern Highlands"),
			_c("الحديدة", "Al Hudaydah", 14.7978, 42.9545, "ساحل البحر الأحمر", "Red Sea Coast"),
			_c("المكلا", "Al Mukalla", 14.5425, 49.1242, "حضرموت والشرق", "Hadramaut & East"),
		),
	),
	RegionalPreset(
		id="lebanon",
		kind="country",
		name_ar="لبنان",
		name_en="Lebanon",
		cities=(
			_c("بيروت", "Beirut", 33.8938, 35.5018, "الساحل الأوسط", "Central Coast"),
			_c("طرابلس", "Tripoli", 34.4367, 35.8497, "الشمال", "Northern Lebanon"),
			_c("صيدا", "Sidon", 33.5571, 35.3729, "الجنوب", "Southern Lebanon"),
			_c("زحلة", "Zahle", 33.8463, 35.9020, "البقاع والداخل", "Beqaa Valley"),
		),
	),
	RegionalPreset(
		id="syria",
		kind="country",
		name_ar="سوريا",
		name_en="Syria",
		cities=(
			_c("دمشق", "Damascus", 33.5138, 36.2765, "الجنوب والوسط", "South & Central"),
			_c("حلب", "Aleppo", 36.2021, 37.1343, "الشمال", "Northern Syria"),
			_c("اللاذقية", "Latakia", 35.5317, 35.7901, "الساحل", "Mediterranean Coast"),
			_c("حمص", "Homs", 34.7324, 36.7137, "الوسط", "Central Syria"),
			_c("دير الزور", "Deir ez-Zor", 35.3359, 40.1408, "الشرق", "Eastern Syria"),
		),
	),
	RegionalPreset(
		id="libya",
		kind="country",
		name_ar="ليبيا",
		name_en="Libya",
		cities=(
			_c("طرابلس", "Tripoli", 32.8872, 13.1913, "الشمال الغربي", "Northwest Coast"),
			_c("بنغازي", "Benghazi", 32.1194, 20.0868, "الشمال الشرقي", "Northeast Coast"),
			_c("مصراتة", "Misrata", 32.3754, 15.0925, "الساحل الأوسط", "Central Coast"),
			_c("سبها", "Sabha", 27.0377, 14.4283, "الجنوب الصحراوي", "Southern Libya"),
		),
	),
)

# --- Curated Regions ---
_REGIONS: Tuple[RegionalPreset, ...] = (
	RegionalPreset(
		id="middle_east",
		kind="region",
		name_ar="الشرق الأوسط",
		name_en="Middle East",
		cities=(
			_c("القاهرة", "Cairo", 30.0444, 31.2357, "مصر وشرق المتوسط", "Egypt & East Med"),
			_c("الإسكندرية", "Alexandria", 31.2001, 29.9187, "مصر وشرق المتوسط", "Egypt & East Med"),
			_c("عمّان", "Amman", 31.9454, 35.9284, "بلاد الشام", "Levant"),
			_c("بيروت", "Beirut", 33.8938, 35.5018, "بلاد الشام", "Levant"),
			_c("دمشق", "Damascus", 33.5138, 36.2765, "بلاد الشام", "Levant"),
			_c("بغداد", "Baghdad", 33.3152, 44.3661, "العراق والهلال الخصيب", "Iraq"),
			_c("الرياض", "Riyadh", 24.7136, 46.6753, "شبه الجزيرة العربية", "Arabian Peninsula"),
			_c("جدة", "Jeddah", 21.4858, 39.1925, "شبه الجزيرة العربية", "Arabian Peninsula"),
			_c("دبي", "Dubai", 25.2048, 55.2708, "الخليج العربي", "Arabian Gulf"),
			_c("الكويت", "Kuwait City", 29.3759, 47.9774, "الخليج العربي", "Arabian Gulf"),
			_c("الدوحة", "Doha", 25.2854, 51.5310, "الخليج العربي", "Arabian Gulf"),
			_c("صنعاء", "Sanaa", 15.3694, 44.1910, "جنوب شبه الجزيرة", "Southern Peninsula"),
		),
	),
	RegionalPreset(
		id="north_africa",
		kind="region",
		name_ar="شمال أفريقيا",
		name_en="North Africa",
		cities=(
			_c("القاهرة", "Cairo", 30.0444, 31.2357, "وادي النيل", "Nile Valley"),
			_c("الإسكندرية", "Alexandria", 31.2001, 29.9187, "وادي النيل", "Nile Valley"),
			_c("الخرطوم", "Khartoum", 15.5007, 32.5599, "وادي النيل", "Nile Valley"),
			_c("طرابلس", "Tripoli", 32.8872, 13.1913, "المغرب العربي الأوسط", "Central Maghreb"),
			_c("تونس", "Tunis", 36.8065, 10.1815, "المغرب العربي الأوسط", "Central Maghreb"),
			_c("الجزائر", "Algiers", 36.7538, 3.0588, "المغرب العربي الأوسط", "Central Maghreb"),
			_c("الرباط", "Rabat", 34.0209, -6.8416, "المغرب الأقصى", "Western Maghreb"),
			_c("الدار البيضاء", "Casablanca", 33.5731, -7.5898, "المغرب الأقصى", "Western Maghreb"),
			_c("نواكشوط", "Nouakchott", 18.0735, -15.9582, "غرب الصحراء", "Atlantic Sahara"),
		),
	),
	RegionalPreset(
		id="arabian_gulf",
		kind="region",
		name_ar="الخليج العربي",
		name_en="Arabian Gulf",
		cities=(
			_c("الرياض", "Riyadh", 24.7136, 46.6753, "وسط الجزيرة", "Central Arabia"),
			_c("جدة", "Jeddah", 21.4858, 39.1925, "ساحل البحر الأحمر", "Red Sea Coast"),
			_c("الدمام", "Dammam", 26.4207, 50.0888, "ساحل الخليج الأوسط", "Central Gulf Coast"),
			_c("الكويت", "Kuwait City", 29.3759, 47.9774, "شمال الخليج", "Northern Gulf"),
			_c("المنامة", "Manama", 26.2285, 50.5860, "ساحل الخليج الأوسط", "Central Gulf Coast"),
			_c("الدوحة", "Doha", 25.2854, 51.5310, "ساحل الخليج الأوسط", "Central Gulf Coast"),
			_c("أبوظبي", "Abu Dhabi", 24.4539, 54.3773, "جنوب الخليج", "Southern Gulf"),
			_c("دبي", "Dubai", 25.2048, 55.2708, "جنوب الخليج", "Southern Gulf"),
			_c("مسقط", "Muscat", 23.5880, 58.3829, "بحر عُمان", "Sea of Oman"),
		),
	),
	RegionalPreset(
		id="levant",
		kind="region",
		name_ar="بلاد الشام",
		name_en="Levant",
		cities=(
			_c("عمّان", "Amman", 31.9454, 35.9284, "الأردن وفلسطين", "Jordan & Palestine"),
			_c("القدس", "Jerusalem", 31.7683, 35.2137, "الأردن وفلسطين", "Jordan & Palestine"),
			_c("إربد", "Irbid", 32.5568, 35.8469, "الأردن وفلسطين", "Jordan & Palestine"),
			_c("بيروت", "Beirut", 33.8938, 35.5018, "الساحل الشامي", "Levantine Coast"),
			_c("دمشق", "Damascus", 33.5138, 36.2765, "الداخل السوري", "Inland Syria"),
			_c("حلب", "Aleppo", 36.2021, 37.1343, "شمال الشام", "Northern Levant"),
		),
	),
	RegionalPreset(
		id="europe",
		kind="region",
		name_ar="أوروبا",
		name_en="Europe",
		cities=(
			_c("لندن", "London", 51.5072, -0.1276, "غرب أوروبا", "Western Europe"),
			_c("باريس", "Paris", 48.8566, 2.3522, "غرب أوروبا", "Western Europe"),
			_c("مدريد", "Madrid", 40.4168, -3.7038, "جنوب أوروبا", "Southern Europe"),
			_c("روما", "Rome", 41.9028, 12.4964, "جنوب أوروبا", "Southern Europe"),
			_c("أثينا", "Athens", 37.9838, 23.7275, "جنوب شرق أوروبا", "Southeast Europe"),
			_c("برلين", "Berlin", 52.5200, 13.4050, "وسط أوروبا", "Central Europe"),
			_c("ستوكهولم", "Stockholm", 59.3293, 18.0686, "شمال أوروبا", "Northern Europe"),
			_c("وارسو", "Warsaw", 52.2297, 21.0122, "شرق أوروبا", "Eastern Europe"),
		),
	),
	RegionalPreset(
		id="east_asia",
		kind="region",
		name_ar="شرق آسيا",
		name_en="East Asia",
		cities=(
			_c("طوكيو", "Tokyo", 35.6762, 139.6503, "اليابان وكوريا", "Japan & Korea"),
			_c("سيول", "Seoul", 37.5665, 126.9780, "اليابان وكوريا", "Japan & Korea"),
			_c("بكين", "Beijing", 39.9042, 116.4074, "شمال الصين", "Northern China"),
			_c("شنغهاي", "Shanghai", 31.2304, 121.4737, "شرق الصين", "Eastern China"),
			_c("هونغ كونغ", "Hong Kong", 22.3193, 114.1694, "جنوب الصين", "Southern China"),
			_c("تايبيه", "Taipei", 25.0330, 121.5654, "الجزر الشرقية", "Eastern Islands"),
		),
	),
	RegionalPreset(
		id="north_america",
		kind="region",
		name_ar="أمريكا الشمالية",
		name_en="North America",
		cities=(
			_c("نيويورك", "New York", 40.7128, -74.0060, "الساحل الشرقي", "East Coast"),
			_c("ميامي", "Miami", 25.7617, -80.1918, "الجنوب الشرقي", "Southeast"),
			_c("شيكاغو", "Chicago", 41.8781, -87.6298, "الوسط والغرب الأوسط", "Midwest"),
			_c("لوس أنجلوس", "Los Angeles", 34.0522, -118.2437, "الساحل الغربي", "West Coast"),
			_c("تورونتو", "Toronto", 43.6532, -79.3832, "كندا", "Canada"),
			_c("مكسيكو سيتي", "Mexico City", 19.4326, -99.1332, "المكسيك", "Mexico"),
		),
	),
)

ALL_PRESETS: Tuple[RegionalPreset, ...] = _COUNTRIES + _REGIONS
PRESETS_BY_ID: Dict[str, RegionalPreset] = {p.id: p for p in ALL_PRESETS}


def list_all_presets() -> List[RegionalPreset]:
	return list(ALL_PRESETS)


def get_preset_by_id(preset_id: str) -> Optional[RegionalPreset]:
	return PRESETS_BY_ID.get((preset_id or "").strip().lower())


def _dist_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
	p1, p2 = math.radians(lat1), math.radians(lat2)
	dp = math.radians(lat2 - lat1)
	dl = math.radians(lon2 - lon1)
	a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
	return 6371.0088 * 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def resolve_custom_country_preset(
	country_query: str,
	lang: str = "ar",
	max_cities: int = 8,
	min_spacing_km: float = 60.0,
	timeout: float = 12.0,
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
	language: Optional[str] = None,
) -> RegionalPreset:
	"""Resolves any country name worldwide via Open-Meteo Geocoding into geographically spread major cities."""
	eff_lang = language or lang
	q = (country_query or "").strip()
	if not q:
		raise ValueError("Country query is empty.")

	# Check curated presets first by Arabic/English name match
	q_low = q.lower()
	for p in ALL_PRESETS:
		if q_low in (p.id, p.name_en.lower(), p.name_ar.lower()) or q_low in p.name_ar.lower() or q_low in p.name_en.lower():
			return p

	params = urllib.parse.urlencode(
		{
			"name": q,
			"count": 30,
			"language": "ar" if eff_lang == "ar" else "en",
			"format": "json",
		}
	)
	req = urllib.request.Request(
		f"{GEOCODING_URL}?{params}",
		headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
	)
	with urlopen_fn(req, timeout=timeout) as resp:
		data = json.loads(resp.read().decode("utf-8", errors="replace"))

	results = data.get("results") if isinstance(data, dict) else None
	if not isinstance(results, list) or not results:
		raise ValueError(f"No cities found for '{q}'.")

	# Determine target country_code from top match
	target_cc = ""
	for r in results:
		if isinstance(r, dict) and r.get("country_code"):
			target_cc = str(r["country_code"]).upper()
			break

	filtered = [
		r for r in results
		if isinstance(r, dict)
		and r.get("latitude") is not None
		and r.get("longitude") is not None
		and (not target_cc or str(r.get("country_code") or "").upper() == target_cc)
	]
	if not filtered:
		filtered = [r for r in results if isinstance(r, dict) and r.get("latitude") is not None]

	# Prefer capitals & major administrative centers, then highest population
	filtered.sort(
		key=lambda r: (
			_FEATURE_PRIORITY.get(str(r.get("feature_code") or "").upper(), 9),
			-(int(r.get("population") or 0)),
		)
	)

	chosen: List[RegionalCity] = []
	for item in filtered:
		lat = float(item["latitude"])
		lon = float(item["longitude"])
		if any(_dist_km(lat, lon, c.latitude, c.longitude) < min_spacing_km for c in chosen):
			continue
		name = str(item.get("name") or "").strip()
		admin1 = str(item.get("admin1") or item.get("country") or q).strip()
		if not name:
			continue
		chosen.append(
			RegionalCity(
				name_ar=name,
				name_en=name,
				latitude=round(lat, 4),
				longitude=round(lon, 4),
				subregion_ar=admin1,
				subregion_en=admin1,
			)
		)
		if len(chosen) >= max(2, int(max_cities)):
			break

	if not chosen:
		raise ValueError(f"Could not extract representative cities for '{q}'.")

	country_label = str(filtered[0].get("country") or q).strip()
	slug = "custom_" + "".join(ch if ch.isalnum() else "_" for ch in q.lower()).strip("_")
	return RegionalPreset(
		id=slug or "custom_country",
		kind="country",
		name_ar=country_label,
		name_en=country_label,
		cities=tuple(chosen),
	)
