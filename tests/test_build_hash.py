from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from webkiosk.build_hash import MODULE_PATHS, build_hash, module_commits


class BuildHashTests(unittest.TestCase):
    def test_hashes_the_seven_commits_in_declared_order(self) -> None:
        commits = [f"{index:040x}" for index in range(1, len(MODULE_PATHS) + 1)]
        source_graph = "".join(
            f"{name}={commit}\n"
            for (name, _path), commit in zip(MODULE_PATHS, commits, strict=True)
        )
        compact = hashlib.sha256(source_graph.encode("ascii")).hexdigest()[:16]
        expected = "-".join(compact[index:index + 4] for index in range(0, 16, 4))

        with mock.patch("webkiosk.build_hash._commit_at_path", side_effect=commits) as read_commit:
            actual = build_hash(Path("/artemis"))

        self.assertEqual(actual, expected)
        self.assertEqual(
            [call.args[0] for call in read_commit.call_args_list],
            [Path("/artemis") / relative_path for _name, relative_path in MODULE_PATHS],
        )

    def test_returns_none_when_any_component_commit_is_unavailable(self) -> None:
        commits: list[str | None] = ["a" * 40] * len(MODULE_PATHS)
        commits[2] = None

        with mock.patch("webkiosk.build_hash._commit_at_path", side_effect=commits):
            self.assertIsNone(build_hash(Path("/artemis")))

    def test_rejects_non_commit_output(self) -> None:
        completed = mock.Mock(returncode=0, stdout="/artemis/src/artemis-fw\nnot-a-commit\n")
        with mock.patch("webkiosk.build_hash.subprocess.run", return_value=completed):
            with mock.patch.object(Path, "is_dir", return_value=True):
                self.assertIsNone(module_commits(Path("/artemis")))

    def test_uses_image_manifest_when_git_metadata_is_absent(self) -> None:
        commits = {
            name: f"{index:040x}"
            for index, (name, _path) in enumerate(MODULE_PATHS, start=1)
        }
        with tempfile.TemporaryDirectory() as temporary:
            manifest = Path(temporary) / "build-commits.json"
            manifest.write_text(
                json.dumps({"format": 1, "commits": commits}),
                encoding="utf-8",
            )
            with mock.patch("webkiosk.build_hash._commit_at_path", return_value=None):
                actual = module_commits(Path("/artemis"), manifest)

        self.assertEqual(actual, tuple(commits.items()))


if __name__ == "__main__":
    unittest.main()
