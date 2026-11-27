"""Seed data for businesses, POIs, and rural Andhra Pradesh locations."""

from sqlalchemy.orm import Session

from app.models import BusinessProfile, LandmarkPOI


SEED_BUSINESSES: list[dict] = [
    {
        "business_id": "BUS_042",
        "business_name": "Sri Venkateswara Carpentry & Woodworks",
        "owner_name": "Ramesh Babu",
        "phone": "+91-9848012345",
        "address_line": "Near Ramalayam Temple Street, Pedakakani",
        "village_or_town": "Pedakakani",
        "mandal": "Pedakakani",
        "district": "Guntur",
        "state": "Andhra Pradesh",
        "lat": 16.3422,
        "lng": 80.4914,
        "is_remote_off_road": True,
        "max_vehicle_access": "two_wheeler",
        "preferred_landmark_id": "LM_102",
        "usual_product_type": "wooden_table",
    },
    {
        "business_id": "BUS_099",
        "business_name": "Annapurna Homemade Pickles",
        "owner_name": "Lakshmi Devi",
        "phone": "+91-9848099887",
        "address_line": "Main Bazaar Road, Tenali",
        "village_or_town": "Tenali",
        "mandal": "Tenali",
        "district": "Guntur",
        "state": "Andhra Pradesh",
        "lat": 16.2428,
        "lng": 80.6400,
        "is_remote_off_road": False,
        "max_vehicle_access": "auto_or_mini_truck",
        "preferred_landmark_id": None,
        "usual_product_type": "pickle_box",
    },
]


SEED_POIS: list[dict] = [
    {
        "option_id": "LM_102",
        "name": "Pedakakani NH-16 Bus Stop",
        "mode": "landmark_handoff",
        "max_vehicle_access": "large_truck",
        "mandal": "Pedakakani",
        "district": "Guntur",
        "lat": 16.3480,
        "lng": 80.4990,
        "handoff_type": "highway_layby_handoff",
        "lead_time_minutes": 15,
        "contact_phone": "+91-9848000102",
        "operating_hours": "24x7",
    },
    {
        "option_id": "RTC_014",
        "name": "Pedakakani APSRTC Bus Stand",
        "mode": "rtc_bus_cargo",
        "max_vehicle_access": "large_truck",
        "mandal": "Pedakakani",
        "district": "Guntur",
        "lat": 16.3510,
        "lng": 80.4895,
        "handoff_type": "rtc_cargo_counter",
        "lead_time_minutes": 25,
        "contact_phone": "+91-8632220014",
        "operating_hours": "05:30-22:00",
    },
    {
        "option_id": "MH_008",
        "name": "Sri Lakshmi Rice Mill Micro-Hub",
        "mode": "micro_hub",
        "max_vehicle_access": "auto_or_mini_truck",
        "mandal": "Pedakakani",
        "district": "Guntur",
        "lat": 16.3395,
        "lng": 80.5021,
        "handoff_type": "micro_hub_drop",
        "lead_time_minutes": 20,
        "contact_phone": "+91-9848000008",
        "operating_hours": "07:00-20:00",
    },
    {
        "option_id": "POST_021",
        "name": "Pedakakani Branch Post Office",
        "mode": "india_post",
        "max_vehicle_access": "two_wheeler",
        "mandal": "Pedakakani",
        "district": "Guntur",
        "lat": 16.3440,
        "lng": 80.4930,
        "handoff_type": "india_post_counter",
        "lead_time_minutes": 30,
        "contact_phone": "+91-8632290021",
        "operating_hours": "09:00-17:00",
    },
]


def seed_database(db: Session) -> None:
    """Idempotently populate initial businesses and POIs."""
    for biz_data in SEED_BUSINESSES:
        if not db.get(BusinessProfile, biz_data["business_id"]):
            db.add(BusinessProfile(**biz_data))

    for poi_data in SEED_POIS:
        if not db.get(LandmarkPOI, poi_data["option_id"]):
            db.add(LandmarkPOI(**poi_data))

    db.commit()
