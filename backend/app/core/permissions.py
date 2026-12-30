"""Role lists shared by the endpoints. The reference is AGENTS.md › Access Control."""

LESSON_READ_ROLES = ["reader", "editor", "publisher", "admin"]

THEME_READ_ROLES = ["reader", "editor", "publisher", "admin"]
THEME_WRITE_ROLES = ["publisher", "admin"]

SPEAKER_READ_ROLES = ["reader", "editor", "publisher", "admin"]
SPEAKER_WRITE_ROLES = ["publisher", "admin"]

GLOSSARY_READ_ROLES = ["editor", "publisher", "admin"]
GLOSSARY_WRITE_ROLES = ["publisher", "admin"]

CONFIGURATION_READ_ROLES = ["publisher", "admin"]

# Editors: only the tasks of the lessons they are assigned to. The endpoints check it in addition to the role.
TASK_READ_ROLES = ["editor", "publisher", "admin"]
TASK_CREATE_ROLES = ["editor", "publisher", "admin"]

# Readers use dedicated endpoints, limited to the syntheses of the booklets that are ready.
SYNTHESIS_PUBLISHED_READ_ROLES = ["reader", "editor", "publisher", "admin"]
SYNTHESIS_READ_ROLES = ["editor", "publisher", "admin"]
SYNTHESIS_UPDATE_ROLES = ["editor", "publisher", "admin"]
SYNTHESIS_GENERATE_ROLES = ["publisher", "admin"]

# A user only reads and updates their own preferences.
PREFERENCES_ROLES = ["reader", "editor", "publisher", "admin"]
