import unittest
from unittest import mock

import rbx_dom


class TestRbxmkRuntimeErrors(unittest.TestCase):
    def test_apple_silicon_bad_cpu_error_is_actionable(self):
        with mock.patch.object(rbx_dom.sys, "platform", "darwin"), mock.patch.object(
            rbx_dom.platform,
            "machine",
            return_value="arm64",
        ):
            message = rbx_dom._format_rbxmk_error("Bad CPU type in executable (os error 86)")

        self.assertIn("Intel-only", message)
        self.assertIn("Apple Silicon", message)
        self.assertIn("softwareupdate --install-rosetta --agree-to-license", message)
        self.assertIn("Original rbxmk error", message)

    def test_non_bad_cpu_error_is_unchanged(self):
        self.assertEqual(
            rbx_dom._format_rbxmk_error("some other rbxmk failure"),
            "some other rbxmk failure",
        )


if __name__ == "__main__":
    unittest.main()
