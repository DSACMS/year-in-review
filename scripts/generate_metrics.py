"""
Year in Review Metrics Data Generation Script
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

from github_metrics import GithubMetrics  # type: ignore


def load_organization_sources(config_path: Path) -> Dict[str, List[str]]:
    """Load organization names and their excluded repositories."""
    try:
        with config_path.open(encoding="utf-8") as config_file:
            config = json.load(config_file)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Unable to load organization config {config_path}: {exc}") from exc

    if not isinstance(config, dict) or not config:
        raise ValueError(f"Organization config {config_path} must be a non-empty object.")

    organizations: Dict[str, List[str]] = {}
    for org_name, org_config in config.items():
        if not isinstance(org_name, str) or not org_name.strip():
            raise ValueError("Organization config keys must be non-empty strings.")
        if not isinstance(org_config, dict):
            raise ValueError(f"Configuration for {org_name} must be an object.")

        excluded = org_config.get("exclude", [])
        if not isinstance(excluded, list) or not all(
            isinstance(repo_name, str) and repo_name.strip() for repo_name in excluded
        ):
            raise ValueError(f"The exclude list for {org_name} must contain repository names.")

        organizations[org_name] = excluded

    return organizations


def parse_dates(value: str, label: str) -> str:
    """Validate an ISO date string."""
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ValueError(
            f"Invalid {label} date format: '{value}'. Expected format: YYYY-MM-DD"
        )
    return value


def main() -> None:
    """Main function to generate Year in Review metrics data."""
    start_raw = os.getenv("START_DATE") or (sys.argv[1] if len(sys.argv) > 1 else None)
    end_raw = os.getenv("END_DATE") or (sys.argv[2] if len(sys.argv) > 2 else None)

    if not start_raw or not start_raw.strip():
        print(
            "Error: START_DATE is required. \n"
            "Provide it as an environment variable or pass it as the first input argument:\n"
            "python scripts/generate_metrics.py <start_date> [end_date]"
        )
        sys.exit(1)

    try:
        start_date = parse_dates(start_raw.strip(), "START_DATE")
    except ValueError as e:
        print(f"Error: {e}")
        sys.exit(1)

    if end_raw and end_raw.strip():
        try:
            end_date = parse_dates(end_raw.strip(), "END_DATE")
        except ValueError as e:
            print(f"Error: {e}")
            sys.exit(1)
    else:
        end_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        print(f"END_DATE not provided. Defaulting to current date: {end_date}")

    if start_date >= end_date:
        print(f"Error: START_DATE ({start_date}) must be earlier than END_DATE ({end_date}).")
        sys.exit(1)

    token = os.getenv("GH_TOKEN") or os.getenv("REPOLINTER_AUTO_TOKEN")
    if not token:
        print("Error: GitHub token not found. Please set GH_TOKEN or REPOLINTER_AUTO_TOKEN environment variable.")
        sys.exit(1)

    config_path = Path(__file__).resolve().parent.parent / "sources" / "repository_sources.json"
    try:
        organizations = load_organization_sources(config_path)
    except ValueError as e:
        print(f"Error: {e}")
        sys.exit(1)

    output_dir = "metrics_data/data"
    os.makedirs(output_dir, exist_ok=True)
    filename = os.path.join(output_dir, f"metrics_{start_date}_to_{end_date}.json")

    print(f"Generating Year in Review metrics data for {len(organizations)} organizations...")
    print(f"Period: {start_date} to {end_date}")
    print(f"Output file: {filename}")
    print("-" * 60)

    gen = GithubMetrics(token, filename=filename, log_history_start=start_date, log_history_end=end_date)
    combined_data = {}
    for org_name, excluded_repositories in organizations.items():
        print(f"Organization: {org_name}")
        combined_data[org_name] = gen.get_data(
            org_name,
            excluded_repositories=excluded_repositories,
        )

    saved = gen.save_data(combined_data)

    if saved:
        print("-" * 60)
        print(
            f"Year in Review metrics data for {len(organizations)} organizations "
            f"generated and saved to {filename}"
        )
    else:
        print("Failed to generate Year in Review metrics data.")
        sys.exit(1)


if __name__ == "__main__":
    main()
