from typing import Final

SCENARIOS: Final[tuple[str, ...]] = (
    "responses",
    "management",
    "lifecycle",
    "permissions",
    "staff",
    "waiting",
    "conflict",
    "blocked",
    "accounts",
    "mobile",
    "layout",
)
ROLES: Final[tuple[str, ...]] = (
    "admin",
    "staff",
    "host",
    "helper",
    "attendee",
    "no_show",
    "outsider",
)
# Two orgs per scenario, clear of the on-demand explicit org pks (94).
ORG_PK_BASE: Final[int] = 1200
QUESTION_ID: Final[str] = "bca71127-bd0e-42ce-8f31-134dcfd08650"


def questionnaire(title: str = "Survey fixture feedback") -> dict[str, object]:
    return {
        "title": title,
        "description": "Synthetic offline feedback.",
        "questions": [
            {
                "id": QUESTION_ID,
                "type": "long_text",
                "label": "What worked?",
                "description": "",
                "required": True,
                "options": [],
            }
        ],
    }
