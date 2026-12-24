"""The words that new names are made of. Fictional. None is a name in the development data.

The shapes differ on purpose: short and long, one word and three, an apostrophe, an accent, a hyphen, and a
city that is also a surname.
"""

FIRST_NAMES = (
    "Bo", "Zoë", "Maximiliana", "Jean-Luc", "Aoife", "Dmitri", "Imani", "Kwame", "Beatrix", "Søren",
    "Tamsin", "Ulises", "Vera", "Xiomara", "Idris", "Leopold", "Nadia", "Oskar", "Pilar", "Quentin",
    "Ravi", "Sunniva", "Thaddeus", "Ursula", "Yusuf", "Anaïs", "Gideon", "Hana", "Jory", "Lucía",
)  # fmt: skip
CITY_SURNAMES = ("Lincoln", "Jackson", "Montgomery", "Orlando")
SURNAMES = (
    "O'Rourke", "Ng", "Van der Berg", "Featherstonehaugh", "Núñez", "Li", "Abernathy", "Björk", "Castellane",
    "Dvořák", "Eze", "Fitzgerald", "Grünwald", "Haldane", "Iqbal", "Janssens", "Kovacs", "Laurent",
    "MacAllister", "N'Diaye", "Oduya", "Pemberton", "Rasmussen", "Sato", "Tremblay", "Underhill", "Vance",
    "Winterbourne", "Yilmaz", "Zielinski",
)  # fmt: skip
CITIES = (
    "Ely", "São Paulo", "Coeur d'Alene", "Québec City", "Reykjavik", "St. John's", "Toledo", "Winston-Salem",
    "Boise", "Málaga", "Kansas City", "Oslo",
)  # fmt: skip

# The whole name, and the first part of it that projects and systems are named after.
ONE_WORD = (("Vantagemark", "Vantage"), ("Brightonia", "Brighton"), ("Quillhaven", "Quill"))
TWO_WORDS = (("Harrow Dynamics", "Harrow"), ("Nettle Foods", "Nettle"), ("Umber Logistics", "Umber"))
THREE_WORDS = (
    ("Ostrich Bay Timber", "Ostrich Bay"),
    ("Fox and Kestrel", "Fox"),
    ("Tall Pines Hospitality", "Tall Pines"),
)
APOSTROPHE = (("D'Arcy Pike", "D'Arcy"), ("Fenwick's Orchard", "Fenwick's"), ("O'Dowd Marine", "O'Dowd"))
ACCENT = (("Señal Norte", "Señal"), ("Brûlé Textiles", "Brûlé"), ("Älvdal Papier", "Älvdal"))

WORK = (
    "Ledger Migration", "Rollout", "Depot Refresh", "Pricing Study", "Tariff Engine Replacement",
    "Yield Forecasting", "Portal", "Vendor Consolidation", "Safety Review", "Warranty Insights",
)  # fmt: skip
OLD_WORK = (
    "Stage Zero launch", "Lighthouse", "Beacon transition", "Night-shift trial", "Parcel tracker",
    "Kiosk trial", "Gauge hub", "Second wave", "Blue folder", "Orchid programme",
)  # fmt: skip
SYSTEMS = ("Vault", "Scorecards", "Codebase", "Archive", "Planning Board", "Library", "Data Room", "Wiki")
OLD_SYSTEMS = ("team documents", "working papers", "old share", "handover pack", "site files", "binder")
QUEUES = (
    "Team Sites Permissions", "Reporting Entitlements", "Code Hosting", "Records Desk",
    "Files & Folders Access", "Data Products Onboarding",
)  # fmt: skip
# The policy states this one, and the product reads a queue there only when each word starts with a capital.
BROKEN_ACCESS = ("Help Centre - Sign-in Problems", "Support Desk", "Tech Bar - Lost Access")
POLICIES = ("ASSENT", "CLAIMS", "ENTRY", "KIT", "HOURS", "WEEK", "ROAM", "TRIPS", "LEDGER", "NORM")
INTERNAL = (("OPS", "OFFICE"), ("CORP", "GEN"), ("OVH", "HOUSE"))
DOMAINS = ("kestrelgrove", "tidewell", "larchandco")
MAILBOXES = ("homepost", "letterbox", "mypost")
