"""Verify accessible labels and native form behavior."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
def test_form_labels_descriptions_and_native_props():
    from html.parser import HTMLParser

    class Elements(HTMLParser):
        def __init__(self):
            super().__init__()
            self.nodes = []

        def handle_starttag(self, tag, attrs):
            self.nodes.append((tag, dict(attrs)))

    html = subprocess.check_output(["node", "tests/form_render.cjs"], cwd=ROOT, text=True)
    parsed = Elements()
    parsed.feed(html)
    nodes = parsed.nodes
    ids = {attrs["id"] for _, attrs in nodes if "id" in attrs}
    controls = [attrs for tag, attrs in nodes if tag in {"input", "select", "textarea"}]
    for _, attrs in nodes:
        if "for" in attrs:
            assert attrs["for"] in ids
    name = next(attrs for attrs in controls if attrs.get("name") == "name")
    assert name["id"] == "kept-id" and name["value"] == "draft" and "readonly" in name and name["maxLength".lower()] == "120"
    descriptions = name["aria-describedby"].split()
    assert descriptions[0] == "external" and len(descriptions) == 3
    assert set(descriptions[1:]) <= ids and name["aria-invalid"] == "true"
    # All generated field IDs label their native control; selection and browser props survive wrappers.
    for key in ["pick", "notes"]:
        control = next(attrs for attrs in controls if attrs.get("name") == key)
        assert any(tag == "label" and attrs.get("for") == control["id"] for tag, attrs in nodes)
    assert any(tag == "option" and "selected" in attrs for tag, attrs in nodes)
    assert any(tag == "fieldset" and "disabled" in attrs for tag, attrs in nodes)
    assert any(attrs.get("role") == "radiogroup" and attrs.get("aria-label") == "Mode" for _, attrs in nodes)
    for key in ["flags", "mode", "versions"]:
        control = next(attrs for attrs in controls if attrs.get("name") == key)
        assert "checked" in control and "ui-control" in control["class"]


def test_filter_chips_keep_native_checkbox_ids_labels_and_checked_state():
    subprocess.run(["node", "tests/filter_chip.cjs"], cwd=ROOT, check=True)
