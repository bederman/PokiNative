import sys
import unittest
from pathlib import Path
from unittest.mock import mock_open, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import hostmem


class HostMemTests(unittest.TestCase):
    def test_linux_reports_mem_available(self):
        meminfo = "MemTotal:       16000000 kB\nMemFree:         1000000 kB\nMemAvailable:    8000000 kB\n"
        with patch.object(hostmem.sys, "platform", "linux"), patch("builtins.open", mock_open(read_data=meminfo)):
            self.assertEqual(hostmem.available_ram(), 8000000 * 1024)


if __name__ == "__main__":
    unittest.main()
