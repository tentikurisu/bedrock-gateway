"""No credentials/models: prepare the runtime view or verify it inside Docker."""
from __future__ import annotations

import argparse
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare", type=Path)
    args = parser.parse_args()
    if args.prepare:
        from bedrock_gateway.demo import DemoBedrock, demo_config
        from bedrock_gateway.discovery import discover
        from bedrock_gateway.local_state import write_runtime_view
        from bedrock_gateway.render import yaml_text
        old_umask = os.umask(0o077)
        try:
            report = discover(demo_config(), DemoBedrock())
            write_runtime_view(args.prepare, report, yaml_text(report))
        finally:
            os.umask(old_umask)
    else:
        from bedrock_gateway.config import read_json
        from gateway_hook import ProjectPolicyHook
        assert os.geteuid() == 65532, "Recheck the image-user assumption after changing the pinned image"
        assert read_json(Path("/app/state/catalog.json"))["projects"]
        assert Path("/app/state/litellm.yaml").read_text()
        assert ProjectPolicyHook().catalog()["projects"]
        print("Non-root runtime catalogue and hook import passed; no AWS request was made.")


if __name__ == "__main__":
    main()
