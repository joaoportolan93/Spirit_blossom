"""Unit tests for the backend architecture boundary checker."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.check_architecture_boundaries import check_boundaries


class ArchitectureBoundariesTests(unittest.TestCase):
    """Verify boundary enforcement, cycle detection, and real codebase compliance."""

    def test_real_backend_passes_boundaries(self) -> None:
        backend_root = Path(__file__).resolve().parent.parent
        config_path = backend_root / "architecture_boundaries.toml"
        violations, module_count, rule_count = check_boundaries(backend_root, config_path)
        self.assertGreater(module_count, 20)
        self.assertGreater(rule_count, 5)
        self.assertEqual(violations, [])

    def test_detects_forbidden_layer_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "core" / "models").mkdir(parents=True)
            (root / "core" / "services").mkdir(parents=True)
            (root / "core" / "__init__.py").write_text("", encoding="utf-8")
            (root / "core" / "models" / "__init__.py").write_text("", encoding="utf-8")
            (root / "core" / "services" / "__init__.py").write_text("", encoding="utf-8")
            (root / "core" / "services" / "posts.py").write_text("VALUE = 1\n", encoding="utf-8")
            (root / "core" / "models" / "posts.py").write_text(
                "from core.services.posts import VALUE\n",
                encoding="utf-8",
            )
            config = root / "boundaries.toml"
            config.write_text(
                """
[settings]
packages = ["core"]
enforce_no_cycles = true

[[rules]]
name = "models-no-services"
source = "core.models"
forbidden = ["core.services"]
""",
                encoding="utf-8",
            )

            violations, _, _ = check_boundaries(root, config)
            self.assertEqual(len(violations), 1)
            self.assertEqual(violations[0].kind, "BOUNDARY")
            self.assertIn("models-no-services", violations[0].message)

    def test_detects_circular_dependency(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "core" / "services").mkdir(parents=True)
            (root / "core" / "__init__.py").write_text("", encoding="utf-8")
            (root / "core" / "services" / "__init__.py").write_text("", encoding="utf-8")
            (root / "core" / "services" / "alpha.py").write_text(
                "from core.services import beta\n",
                encoding="utf-8",
            )
            (root / "core" / "services" / "beta.py").write_text(
                "from core.services import alpha\n",
                encoding="utf-8",
            )
            config = root / "boundaries.toml"
            config.write_text(
                """
[settings]
packages = ["core"]
enforce_no_cycles = true
""",
                encoding="utf-8",
            )

            violations, _, _ = check_boundaries(root, config)
            self.assertEqual(len(violations), 1)
            self.assertEqual(violations[0].kind, "CYCLE")
            self.assertIn("core.services.alpha", violations[0].message)
            self.assertIn("core.services.beta", violations[0].message)


if __name__ == "__main__":
    unittest.main()
