"""Demo farms and seed memories for the before/after evaluation."""

from __future__ import annotations

RICH_FARM_ID = "ramesh_nalgonda_2025"
EMPTY_FARM_ID = "ramesh_empty_demo"

RICH_FARM = {
    "farm_id": RICH_FARM_ID,
    "name": "Ramesh Paddy Plot",
    "location": "Nalgonda, Telangana",
    "primary_crop": "paddy",
    "soil_type": "red sandy loam",
    "plot_size_acres": 4,
    "created_at": "2025-01-15T10:00:00Z",
    "farmer_language": "telugu_english_mix",
    "is_demo": True,
}

EMPTY_FARM = {
    "farm_id": EMPTY_FARM_ID,
    "name": "Ramesh Paddy Plot (Empty Memory Demo)",
    "location": "Nalgonda, Telangana",
    "primary_crop": "paddy",
    "soil_type": "red sandy loam",
    "plot_size_acres": 4,
    "created_at": "2025-01-15T10:00:00Z",
    "farmer_language": "telugu_english_mix",
    "is_demo": True,
}

DEMO_FARMS = [RICH_FARM, EMPTY_FARM]

# Each item has a fixed document_id so re-seeding replaces instead of duplicating.
DEMO_MEMORIES = [
    {
        "farm_id": RICH_FARM_ID,
        "document_id": "seed-ramesh-01-soil-test",
        "timestamp": "2025-06-05T09:30:00Z",
        "context": "Soil test report, Nalgonda lab, June 2025",
        "content": (
            "Soil test on Ramesh's 4 acre paddy plot in Nalgonda, June 2025: red sandy loam, "
            "pH 6.8, organic carbon 0.42%, available nitrogen LOW (180 kg/ha), phosphorus medium, "
            "potassium medium, zinc slightly low."
        ),
    },
    {
        "farm_id": RICH_FARM_ID,
        "document_id": "seed-ramesh-02-urea-advice",
        "timestamp": "2025-06-12T08:15:00Z",
        "context": "Advisory chat: urea top-dressing at tillering",
        "content": (
            "On 12 June 2025 Ramesh asked whether to apply urea. The advisor recommended 25 kg/acre "
            "urea top-dressing at tillering (about 25 days after transplanting), applied after rain "
            "or irrigation on moist soil, instead of a heavy basal dose."
        ),
    },
    {
        "farm_id": RICH_FARM_ID,
        "document_id": "seed-ramesh-03-urea-outcome",
        "timestamp": "2025-07-10T17:40:00Z",
        "context": "Farmer reported outcome of the June urea top-dressing",
        "content": (
            "Outcome reported on 10 July 2025: Ramesh said the paddy showed good tillering and no "
            "yellowing after the 25 kg/acre urea top-dressing. He was happy with the low cost and "
            "said the rain came one day after application."
        ),
    },
    {
        "farm_id": RICH_FARM_ID,
        "document_id": "seed-ramesh-04-pest",
        "timestamp": "2025-07-28T11:00:00Z",
        "context": "Advisory chat: dead hearts in paddy",
        "content": (
            "On 28 July 2025 Ramesh reported dead hearts in paddy about 45 days after transplanting. "
            "The advisor suggested hand collection of egg masses and need-based chlorantraniliprole "
            "spray. Ramesh chose hand collection first to save cost and asked to avoid costly sprays."
        ),
    },
    {
        "farm_id": RICH_FARM_ID,
        "document_id": "seed-ramesh-05-preference",
        "timestamp": "2025-08-20T16:20:00Z",
        "context": "Advisory chat: micronutrient preference",
        "content": (
            "Preference stated on 20 August 2025: Ramesh avoids chelated micronutrient sprays "
            "because of the price. He prefers low-cost single-product treatments, and he is willing "
            "to spend on a product only when it prevents a bigger loss. Advisor noted soil zinc was "
            "slightly low and Ramesh rejected a zinc chelate spray that month."
        ),
    },
    {
        "farm_id": RICH_FARM_ID,
        "document_id": "seed-ramesh-06-yield",
        "timestamp": "2025-10-30T18:00:00Z",
        "context": "Season result: kharif paddy harvest October 2025",
        "content": (
            "Harvest result October 2025: Ramesh harvested about 24 bags (75 kg each) per acre of paddy, "
            "up from 19 bags per acre the year before. He said better tillering was the main improvement "
            "and credited the timely urea top-dressing after rain."
        ),
    },
    {
        "farm_id": RICH_FARM_ID,
        "document_id": "seed-ramesh-07-plan",
        "timestamp": "2025-11-05T10:00:00Z",
        "context": "Farmer plan for next season",
        "content": (
            "On 5 November 2025 Ramesh said he will grow BPT 5204 paddy again on the same 4 acres next "
            "season and wants to repeat the 25 kg/acre urea top-dressing at tillering after rain if "
            "nitrogen is low again."
        ),
    },
]
