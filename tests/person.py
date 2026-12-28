"""A fictional person with two jobs, and a letter as the writer gives it."""

from cover_letter_agent.inputs.load import Inputs, load_sample
from cover_letter_agent.inputs.me import Me, Place
from cover_letter_agent.writer.types import Paragraph

SAMPLE = load_sample()
CLINIC = Place(kind="work", employer="Muster Praxissoftware GmbH, Berlin")
DATA = Place(kind="work", employer="Beispiel Daten AG")
OWN = Place(kind="own_project")
STUDIES = Place(kind="education")
ABOUT_ME = Place(kind="about_me")

FACTS = {
    "F1": (
        CLINIC,
        "Von April 2020 bis Juni 2024 habe ich als Softwareentwicklerin bei der Muster "
        "Praxissoftware GmbH gearbeitet, erst als Werkstudentin, seit Mai 2022 in "
        "Vollzeit.",
    ),
    "F2": (
        CLINIC,
        "Ich habe eine Webanwendung mitentwickelt, mit der Arztpraxen ihre Termine "
        "planen (Vue 3, TypeScript, Nuxt).",
    ),
    "F3": (
        CLINIC,
        "Ich habe den Kalender gebaut, in dem die Praxen Termine mit der Maus "
        "verschieben (Vue 3, TypeScript).",
    ),
    "F4": (CLINIC, "Ich habe automatische Tests im Browser eingeführt (Playwright)."),
    "F5": (
        CLINIC,
        "Die Suche nach Patienten hat früher vier Sekunden gedauert. Ich habe sie auf "
        "unter eine Sekunde gebracht (PostgreSQL).",
    ),
    "F6": (
        CLINIC,
        "Ich habe die Anwendung mit Docker gebaut und über GitLab CI ausgeliefert.",
    ),
    "F7": (
        DATA,
        "Von 2015 bis 2018 habe ich bei der Beispiel Daten AG als Softwareentwicklerin "
        "gearbeitet.",
    ),
    "F8": (
        DATA,
        "Ich habe Programme gebaut, die jede Nacht Daten von 12 Kunden laden (Python, "
        "MySQL).",
    ),
    "F9": (
        OWN,
        "Ich habe RezeptRechner gebaut, eine App, die Rezepte auf die Zahl der "
        "Personen umrechnet (Nuxt, Supabase).",
    ),
    "F10": (
        OWN,
        "Ich habe ein Programm geschrieben, das die Werte meiner Wetterstation sammelt "
        "(Python, FastAPI).",
    ),
    "F11": (
        OWN,
        "Ich habe eine Suche gebaut, die Fragen zu Bedienungsanleitungen beantwortet "
        "(Python, RAG).",
    ),
    "F12": (
        STUDIES,
        "Ich schreibe gerade meine Masterarbeit in Medieninformatik und gebe sie im "
        "Mai 2027 ab.",
    ),
    "F13": (
        STUDIES,
        "2014 habe ich meinen Bachelor in Medieninformatik abgeschlossen.",
    ),
    "F14": (ABOUT_ME, "Ich frage gern die Leute, die ein Programm später benutzen."),
    "F15": (
        ABOUT_ME,
        "Ich erkläre gern. Für neue Kollegen habe ich ein kleines Handbuch "
        "geschrieben.",
    ),
}
SKILLS = (
    "Vue.js",
    "TypeScript",
    "Nuxt",
    "Python",
    "PostgreSQL",
    "Docker",
    "LangGraph",
    "MySQL",
)
INPUTS = Inputs(
    job=SAMPLE.job,
    profile=SAMPLE.profile.model_copy(update={"skills": SKILLS}),
    me=Me(
        contact=SAMPLE.me.contact,
        facts={fact_id: text for fact_id, (_, text) in FACTS.items()},
        places={fact_id: place for fact_id, (place, _) in FACTS.items()},
    ),
)

INTRO = Paragraph(
    facts=("F11",),
    text="in Ihrer Anzeige hat mich besonders angesprochen, dass Sie mit LLMs und RAG "
    "arbeiten. Genau das mache ich in einem eigenen Projekt: Ich habe eine Suche "
    "gebaut, die Fragen zu Bedienungsanleitungen beantwortet.",
)
JOB = Paragraph(
    facts=("F1", "F3", "F4"),
    text="Von 2020 bis 2024 habe ich bei Muster Praxissoftware gearbeitet. Dort habe "
    "ich mit Vue 3 und TypeScript den Kalender gebaut, in dem Praxen ihre Termine mit "
    "der Maus verschieben. Außerdem habe ich automatische Tests mit Playwright "
    "eingeführt.",
)
BEFORE = Paragraph(
    facts=("F7", "F8", "F9"),
    text="Vorher war ich drei Jahre bei Beispiel Daten und habe dort Programme mit "
    "Python und MySQL gebaut. In einem eigenen Projekt habe ich mit Nuxt und Supabase "
    "eine App entwickelt, die Rezepte auf die Zahl der Personen umrechnet.",
)
NOW = Paragraph(
    facts=("F12", "F15"),
    text="Ich erkläre gern, deshalb habe ich für neue Kollegen ein kleines Handbuch "
    "geschrieben. Im Mai 2027 gebe ich meine Masterarbeit ab, danach kann ich in "
    "Vollzeit bei Ihnen anfangen.",
)
LETTER = (INTRO, JOB, BEFORE, NOW)
