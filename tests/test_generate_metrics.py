import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import generate_metrics
from generate_metrics import load_organization_sources
from github_metrics import GithubMetrics


class GenerateMetricsTests(unittest.TestCase):
    def test_load_organization_sources_returns_orgs_and_exclusions(self):
        config = {
            "DSACMS": {"exclude": ["skip-this"]},
            "GSA-SHARE-IT": {"exclude": []},
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "repository_sources.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")

            self.assertEqual(
                {
                    "DSACMS": ["skip-this"],
                    "GSA-SHARE-IT": [],
                },
                load_organization_sources(config_path),
            )

    def test_get_data_skips_excluded_repositories(self):
        class Repo:
            def __init__(self, name):
                self.name = name
                self.archived = False
                self.html_url = f"https://github.com/DSACMS/{name}"
                self.description = ""

        class Organization:
            def get_repos(self, type):
                return [Repo("keep-this"), Repo("skip-this")]

        metrics = GithubMetrics.__new__(GithubMetrics)
        metrics.g = Mock()
        metrics.g.get_organization.return_value = Organization()
        metrics.now = datetime.now(timezone.utc)
        metrics.log_history_start = "2026-01-01"
        metrics.log_history_end = "2026-12-09"
        metrics._check_rate_limit = Mock()
        metrics._get_repo_stats = Mock(return_value={})
        metrics.get_commit_data = Mock(
            side_effect=lambda repo_data, stats: repo_data.update(total_commit_count=1)
        )
        metrics.get_contributors = Mock()
        metrics.get_light_metrics = Mock()
        metrics.get_love_metrics = Mock()

        data = metrics.get_data("DSACMS", excluded_repositories=["skip-this"])

        self.assertEqual(["keep-this"], [repo["name"] for repo in data["repos"]])
        self.assertEqual(1, data["total_repo_count"])
        metrics._get_repo_stats.assert_called_once()

    def test_main_saves_one_snapshot_keyed_by_org(self):
        requested_organizations = {}

        class FakeMetrics:
            def __init__(self, token, filename, log_history_start, log_history_end):
                self.filename = filename

            def get_data(self, org_name, excluded_repositories):
                requested_organizations[org_name] = excluded_repositories
                return {"repos": [{"name": org_name}]}

            def save_data(self, data):
                Path(self.filename).parent.mkdir(parents=True, exist_ok=True)
                Path(self.filename).write_text(json.dumps(data), encoding="utf-8")
                return self.filename

        old_cwd = os.getcwd()
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                os.chdir(temp_dir)
                with patch.dict(
                    generate_metrics.os.environ,
                    {
                        "START_DATE": "2026-01-01",
                        "END_DATE": "2026-12-09",
                        "GH_TOKEN": "test-token",
                    },
                    clear=True,
                ):
                    with patch.object(
                        generate_metrics,
                        "load_organization_sources",
                        return_value={"DSACMS": ["skip-this"], "GSA-SHARE-IT": []},
                    ):
                        with patch.object(generate_metrics, "GithubMetrics", FakeMetrics):
                            generate_metrics.main()

                output_path = Path(
                    temp_dir,
                    "metrics_data",
                    "data",
                    "metrics_2026-01-01_to_2026-12-09.json",
                )
                output = json.loads(output_path.read_text(encoding="utf-8"))
                self.assertEqual(
                    {"DSACMS", "GSA-SHARE-IT"},
                    set(output),
                )
                self.assertEqual(
                    {"DSACMS": ["skip-this"], "GSA-SHARE-IT": []},
                    requested_organizations,
                )
                self.assertEqual([{"name": "DSACMS"}], output["DSACMS"]["repos"])
                self.assertEqual([{"name": "GSA-SHARE-IT"}], output["GSA-SHARE-IT"]["repos"])
        finally:
            os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
