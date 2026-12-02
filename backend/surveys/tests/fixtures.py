from typing import Any
from uuid import uuid4


def body_data() -> dict[str, Any]:
    return {
        "title": "Event feedback",
        "description": "",
        "questions": [
            {
                "id": str(uuid4()),
                "type": "short_text",
                "label": "What worked?",
                "description": "",
                "required": True,
                "options": [],
            }
        ],
    }
