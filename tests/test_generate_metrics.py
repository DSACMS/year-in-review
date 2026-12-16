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
from generate_metrics import load_organization_sources, load_project_config, split_project_arg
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
            def __init__(self, token, filename, log_history_start, log_history_end, **kwargs):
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

    def write_project(self, temp_dir, config):
        path = Path(temp_dir) / "project.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        return path

    def test_load_project_config_accepts_orgs_and_single_repos(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = self.write_project(temp_dir, {
                "display_name": "Mixed",
                "sources": [
                    {"org": "DSACMS", "exclude": ["skip-this"]},
                    {"repo": "FertigLab/dominoSignal"},
                ],
            })
            config = load_project_config(path)

        self.assertEqual(
            [
                {"type": "org", "name": "DSACMS", "exclude": ["skip-this"]},
                {"type": "repo", "name": "FertigLab/dominoSignal", "exclude": []},
            ],
            config["sources"],
        )
        self.assertTrue(config["exclude_bots"])

    def test_load_project_config_rejects_bad_sources(self):
        bad_sources = [
            [],
            [{"repo": "no-owner"}],
            [{"org": "A", "repo": "A/b"}],
            [{"org": "Owner/repo"}],
            [{"org": "A", "exclude": "not-a-list"}],
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            for sources in bad_sources:
                with self.subTest(sources=sources):
                    path = self.write_project(temp_dir, {"sources": sources})
                    with self.assertRaises(ValueError):
                        load_project_config(path)

    def test_checked_in_project_configs_are_valid(self):
        for path in sorted((ROOT / "projects").glob("*/project.json")):
            with self.subTest(project=path.parent.name):
                load_project_config(path)

    def test_split_project_arg(self):
        self.assertEqual(("x", ["2026-01-01"]), split_project_arg(["--project", "x", "2026-01-01"]))
        self.assertEqual(("x", ["a", "b"]), split_project_arg(["a", "--project=x", "b"]))
        self.assertEqual((None, ["a"]), split_project_arg(["a"]))

    def test_get_repo_data_fetches_one_repository(self):
        class Repo:
            name = "dominoSignal"
            html_url = "https://github.com/FertigLab/dominoSignal"
            description = ""

        metrics = GithubMetrics.__new__(GithubMetrics)
        metrics.g = Mock()
        metrics.g.get_repo.return_value = Repo()
        metrics.now = datetime.now(timezone.utc)
        metrics.log_history_start = "2026-01-01"
        metrics.log_history_end = "2026-12-09"
        metrics._check_rate_limit = Mock()
        metrics._get_repo_stats = Mock(return_value=[])
        metrics.get_commit_data = Mock(
            side_effect=lambda repo_data, stats: repo_data.update(total_commit_count=5)
        )
        metrics.get_contributors = Mock()
        metrics.get_light_metrics = Mock()
        metrics.get_love_metrics = Mock()

        data = metrics.get_repo_data("FertigLab/dominoSignal")

        metrics.g.get_repo.assert_called_once_with("FertigLab/dominoSignal")
        self.assertEqual(["dominoSignal"], [repo["name"] for repo in data["repos"]])
        self.assertEqual(1, data["total_repo_count"])
        self.assertEqual(["dominoSignal"], data["top_repos_by_commits"])

    def make_contributor(self, login, user_type, commits):
        week = Mock(c=commits, w=datetime(2026, 3, 2, tzinfo=timezone.utc))
        author = Mock(login=login, type=user_type, location=None, company=None)
        return Mock(author=author, weeks=[week])

    def test_exclude_bots_drops_bot_commits_and_committers(self):
        stats = [
            self.make_contributor("maintainer", "User", 10),
            self.make_contributor("copilot-swe-agent[bot]", "Bot", 3),
            self.make_contributor("renamed-bot", "Bot", 2),
        ]
        for exclude_bots, commits, committers in [(True, 10, 1), (False, 15, 3)]:
            with self.subTest(exclude_bots=exclude_bots):
                metrics = GithubMetrics(
                    "token",
                    log_history_start="2026-01-01",
                    log_history_end="2026-12-09",
                    exclude_bots=exclude_bots,
                )
                repo_data = {"name": "r", "errors": []}
                metrics.get_commit_data(repo_data, stats)
                metrics.get_contributors(Mock(), repo_data, stats)
                self.assertEqual(commits, repo_data["total_commit_count"])
                self.assertEqual(committers, repo_data["committer_count"])

    def test_main_with_project_writes_snapshot_keyed_by_source(self):
        calls = []

        class FakeMetrics:
            def __init__(self, token, filename, log_history_start, log_history_end, exclude_bots=False):
                self.filename = filename
                calls.append(("init", exclude_bots))

            def get_data(self, org_name, excluded_repositories):
                calls.append(("org", org_name, excluded_repositories))
                return {"repos": [{"name": org_name}]}

            def get_repo_data(self, full_name):
                calls.append(("repo", full_name))
                return {"repos": [{"name": full_name.split("/")[1]}]}

            def save_data(self, data):
                Path(self.filename).parent.mkdir(parents=True, exist_ok=True)
                Path(self.filename).write_text(json.dumps(data), encoding="utf-8")
                return self.filename

        old_cwd = os.getcwd()
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                projects_dir = Path(temp_dir, "projects")
                (projects_dir / "campus").mkdir(parents=True)
                (projects_dir / "campus" / "project.json").write_text(json.dumps({
                    "sources": [
                        {"org": "SomeLab", "exclude": ["old"]},
                        {"repo": "FertigLab/dominoSignal"},
                    ],
                }), encoding="utf-8")
                os.chdir(temp_dir)
                with patch.dict(
                    generate_metrics.os.environ,
                    {"START_DATE": "2026-01-01", "END_DATE": "2026-12-09", "GH_TOKEN": "t"},
                    clear=True,
                ), patch.object(sys, "argv", ["generate_metrics.py", "--project", "campus"]), \
                        patch.object(generate_metrics, "PROJECTS_DIR", projects_dir), \
                        patch.object(generate_metrics, "GithubMetrics", FakeMetrics):
                    generate_metrics.main()

                output = json.loads(Path(
                    temp_dir, "metrics_data", "data", "campus",
                    "metrics_2026-01-01_to_2026-12-09.json",
                ).read_text(encoding="utf-8"))
        finally:
            os.chdir(old_cwd)

        self.assertEqual({"SomeLab", "FertigLab/dominoSignal"}, set(output))
        self.assertEqual(
            [("init", True), ("org", "SomeLab", ["old"]), ("repo", "FertigLab/dominoSignal")],
            calls,
        )


if __name__ == "__main__":
    unittest.main()
