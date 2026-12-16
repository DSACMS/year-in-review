"""
Year in Review Metrics Data Generation Script
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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


ROOT = Path(__file__).resolve().parent.parent
PROJECTS_DIR = ROOT / "projects"


def load_project_config(config_path: Path) -> dict:
    """Load a per-project config (projects/<slug>/project.json).

    Each entry in "sources" is either a whole organization,
    {"org": "DSACMS", "exclude": ["repo-to-skip"]}, or a single repository,
    {"repo": "FertigLab/dominoSignal"}. A project can mix both.
    Returns the config with "sources" normalized to
    {"type": "org" | "repo", "name": ..., "exclude": [...]}.
    """
    try:
        with config_path.open(encoding="utf-8") as config_file:
            config = json.load(config_file)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Unable to load project config {config_path}: {exc}") from exc

    if not isinstance(config, dict):
        raise ValueError(f"Project config {config_path} must be an object.")

    sources = config.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError(f"Project config {config_path} needs a non-empty \"sources\" list.")

    normalized = []
    for source in sources:
        if not isinstance(source, dict) or ("org" in source) == ("repo" in source):
            raise ValueError(
                f"Each source in {config_path} needs exactly one of \"org\" or \"repo\": {source!r}"
            )
        if "org" in source:
            name = source["org"]
            if not isinstance(name, str) or not name.strip() or "/" in name:
                raise ValueError(f"Invalid organization name in {config_path}: {name!r}")
            excluded = source.get("exclude", [])
            if not isinstance(excluded, list) or not all(
                isinstance(repo_name, str) and repo_name.strip() for repo_name in excluded
            ):
                raise ValueError(f"The exclude list for {name} must contain repository names.")
            normalized.append({"type": "org", "name": name.strip(), "exclude": excluded})
        else:
            name = source["repo"]
            parts = name.split("/") if isinstance(name, str) else []
            if len(parts) != 2 or not all(part.strip() for part in parts):
                raise ValueError(
                    f"Repository sources in {config_path} must look like \"owner/name\": {name!r}"
                )
            normalized.append({"type": "repo", "name": name.strip(), "exclude": []})

    config["sources"] = normalized
    config.setdefault("exclude_bots", True)
    return config


def legacy_sources(organizations: Dict[str, List[str]]) -> List[dict]:
    """Convert sources/repository_sources.json entries to project sources."""
    return [
        {"type": "org", "name": org_name, "exclude": excluded}
        for org_name, excluded in organizations.items()
    ]


def split_project_arg(argv: List[str]) -> Tuple[Optional[str], List[str]]:
    """Pull --project <slug> (or --project=<slug>) out of the argument list."""
    project = None
    rest = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--project" and i + 1 < len(argv):
            project = argv[i + 1]
            i += 2
            continue
        if arg.startswith("--project="):
            project = arg.split("=", 1)[1]
        else:
            rest.append(arg)
        i += 1
    return project, rest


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
    project_arg, args = split_project_arg(sys.argv[1:])
    project = os.getenv("PROJECT") or project_arg
    start_raw = os.getenv("START_DATE") or (args[0] if len(args) > 0 else None)
    end_raw = os.getenv("END_DATE") or (args[1] if len(args) > 1 else None)

    if not start_raw or not start_raw.strip():
        print(
            "Error: START_DATE is required. \n"
            "Provide it as an environment variable or pass it as the first input argument:\n"
            "python scripts/generate_metrics.py [--project <slug>] <start_date> [end_date]"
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

    output_dir = "metrics_data/data"
    exclude_bots = False
    if project:
        config_path = PROJECTS_DIR / project / "project.json"
        try:
            project_config = load_project_config(config_path)
        except ValueError as e:
            print(f"Error: {e}")
            sys.exit(1)
        sources = project_config["sources"]
        exclude_bots = bool(project_config.get("exclude_bots"))
        output_dir = os.path.join(output_dir, project)
    else:
        config_path = ROOT / "sources" / "repository_sources.json"
        try:
            sources = legacy_sources(load_organization_sources(config_path))
        except ValueError as e:
            print(f"Error: {e}")
            sys.exit(1)

    os.makedirs(output_dir, exist_ok=True)
    filename = os.path.join(output_dir, f"metrics_{start_date}_to_{end_date}.json")

    print(f"Generating Year in Review metrics data for {len(sources)} sources"
          + (f" (project: {project})" if project else "") + "...")
    print(f"Period: {start_date} to {end_date}")
    print(f"Output file: {filename}")
    print("-" * 60)

    gen = GithubMetrics(
        token,
        filename=filename,
        log_history_start=start_date,
        log_history_end=end_date,
        exclude_bots=exclude_bots,
    )
    combined_data = {}
    for source in sources:
        if source["type"] == "repo":
            print(f"Repository: {source['name']}")
            combined_data[source["name"]] = gen.get_repo_data(source["name"])
        else:
            print(f"Organization: {source['name']}")
            combined_data[source["name"]] = gen.get_data(
                source["name"],
                excluded_repositories=source["exclude"],
            )

    saved = gen.save_data(combined_data)

    if saved:
        print("-" * 60)
        print(
            f"Year in Review metrics data for {len(sources)} sources "
            f"generated and saved to {filename}"
        )
    else:
        print("Failed to generate Year in Review metrics data.")
        sys.exit(1)


if __name__ == "__main__":
    main()
