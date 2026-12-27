"""The parts that need neither a display nor the system."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "waybar"))

import containers  # noqa: E402
import hotspot  # noqa: E402
import markdown  # noqa: E402
import metrics  # noqa: E402
import ports  # noqa: E402


class Logic(unittest.TestCase):
    def test_typed_markers_become_styles(self):
        self.assertEqual(markdown.parse("a **b** c"), ("a b c", [("bold", 2, 3)]))

    def test_projects_with_something_up_come_first(self):
        lines = "1\ta\texited\tExited\tz\tweb\n2\tb\trunning\tUp\ty\tdb"
        self.assertEqual([name for name, _ in containers.parse(lines)], ["y", "z"])

    def test_one_port_per_socket(self):
        output = 'LISTEN 0 1 0.0.0.0:80 0.0.0.0:*\nLISTEN 0 1 [::]:80 [::]:* users:(("a",pid=7,fd=1))'
        self.assertEqual(ports.parse_sockets(output), {80: 7})

    def test_memory_in_gigabytes(self):
        text = "MemTotal: 2097152 kB\nMemAvailable: 1048576 kB\nCached: 0 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB"
        self.assertEqual(metrics.parse_memory(text)["used"], 1)

    def test_the_card_itself_shares_nothing(self):
        self.assertIsNone(hotspot.shared_from([{"dev": hotspot.device()}]))


if __name__ == "__main__":
    unittest.main()
