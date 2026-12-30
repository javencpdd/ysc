"""Check real response bodies against the browser contract in the local simulator."""

import os
from pathlib import Path

import httpx
from jsonschema import Draft202012Validator
import yaml


ROOT = Path(__file__).resolve().parents[2]
DOC = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text())
READS = {
    "/live": "Live",
    "/auth/session": "User",
    "/health": "Health",
    "/clock": "RobotClock",
    "/snapshot": "Snapshot",
    "/sources": "Sources",
    "/publishers": "Publishers",
    "/diagnostics": "Diagnostics",
    "/diagnostics/raw": "RawFrames",
    "/video/cameras": "Camera",
    "/control/status": "Control",
    "/control/presets": "Preset",
    "/control/audit": "AuditRow",
}


def verify(name, data):
    schema = {"components": DOC["components"], "$ref": "#/components/schemas/" + name}
    Draft202012Validator(schema).validate(data)


def main():
    origin = "http://127.0.0.1:" + str(int(os.environ["LAB_PORT"]))
    headers = {"Origin": origin, "X-Lite3-Tab": "contract-lab"}
    with httpx.Client(base_url=origin + "/api/v2", headers=headers, trust_env=False) as c:
        assert c.get("/live").json()["build"] == "dev"
        verify(
            "User",
            c.post("/auth/login", json={"name": "ops", "password": "simulation-only"})
            .raise_for_status()
            .json(),
        )
        for endpoint, schema in READS.items():
            values = c.get(endpoint).raise_for_status().json()
            if schema in ("Preset", "AuditRow"):
                assert isinstance(values, list)
                for item in values:
                    verify(schema, item)
            else:
                verify(schema, values)
        verify("OK", c.post("/auth/logout").raise_for_status().json())
        verify("Error", c.get("/snapshot").json())
    print("PASS OpenAPI response bodies (loopback only)")


if __name__ == "__main__":
    main()
