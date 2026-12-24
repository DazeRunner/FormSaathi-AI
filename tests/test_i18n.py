from __future__ import annotations

import re
from pathlib import Path

from services.rules import translations


def test_translation_files_have_matching_keys():
    data = translations()
    english = set(data["en"])
    hindi = set(data["hi"])
    assert english == hindi, f"missing hi: {sorted(english - hindi)}, missing en: {sorted(hindi - english)}"


def test_every_template_key_is_translated():
    root = Path(__file__).resolve().parents[1]
    used = set()
    for template in (root / "templates").glob("*.html"):
        used |= set(re.findall(r"t\('([a-zA-Z0-9_]+)'", template.read_text(encoding="utf-8")))
    used -= {"app", "status_"}  # regex artefacts from default('app') and status_~key
    data = translations()
    missing = sorted(key for key in used if key not in data["en"] or key not in data["hi"])
    assert not missing, f"untranslated template keys: {missing}"


def test_hindi_interface_switch(client):
    response = client.get("/")
    assert response.status_code == 200
    response = client.post(
        "/language", data={"lang": "hi", "next": "/"}, follow_redirects=True
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'lang="hi"' in html
    assert "सरकारी फॉर्म" in html
