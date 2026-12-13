"""Offline hassfest-style checks."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from custom_components.airthings_wave2_history.const import DOMAIN

PKG = Path(__file__).parents[2] / "custom_components" / DOMAIN


def test_manifest_keys():
    m = json.loads((PKG / "manifest.json").read_text())
    for key in ("domain", "name", "version", "documentation", "issue_tracker", "codeowners",
                "config_flow", "integration_type", "iot_class", "requirements", "dependencies"):
        assert key in m, key
    assert m["domain"] == DOMAIN == PKG.name
    assert re.fullmatch(r"\d+\.\d+\.\d+", m["version"])
    assert m["integration_type"] in {"device", "hub", "service", "helper", "entity", "hardware", "system", "virtual"}
    assert m["iot_class"] in {"local_polling", "local_push", "cloud_polling", "cloud_push", "calculated"}
    assert set(m["dependencies"]) == {"bluetooth_adapters", "recorder"}
    assert m["bluetooth"][0]["manufacturer_id"] == 820


def test_services_yaml_matches_registered_services():
    services = yaml.safe_load((PKG / "services.yaml").read_text())
    src = (PKG / "__init__.py").read_text()
    registered = set(re.findall(r'async_register\(DOMAIN, "(\w+)"', src))
    assert registered == set(services)
    strings = json.loads((PKG / "strings.json").read_text())
    assert set(strings["services"]) == set(services)
    for name, svc in services.items():
        assert set(svc.get("fields", {})) == set(strings["services"][name]["fields"])


def test_translations_match_strings():
    strings = json.loads((PKG / "strings.json").read_text())
    en = json.loads((PKG / "translations" / "en.json").read_text())
    assert strings == en


def test_flow_errors_and_steps_are_translated():
    strings = json.loads((PKG / "strings.json").read_text())
    src = (PKG / "config_flow.py").read_text()
    for step in re.findall(r'step_id="(\w+)"', src):
        assert step in strings["config"]["step"] or step in strings["options"]["step"], step
    for err in re.findall(r'= "(\w+)"\n', src):
        if err.startswith("invalid"):
            assert err in strings["config"]["error"]
