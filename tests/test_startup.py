"""Starting up, and saying why when it will not.

The service resolves exactly one name at boot -- the address it is about to
listen on -- and getting that wrong is the most confusing failure it has: the
deployment looks healthy right up to the crash loop, and the pod log holds one
line about a nodename nobody typed ("[Errno 8] nodename nor servname provided,
or not known" on BSD and macOS, "[Errno -2] Name or service not known" on
glibc). These pin the two things that turn that into an answer: the fatal case
names the variable, and the loopback case warns before it becomes a mystery.
"""

from __future__ import annotations

import logging
import os
import unittest
from unittest import mock

import main
from calltrees.settings import Settings


class TestListenAddress(unittest.TestCase):
    def test_an_ordinary_address_is_accepted_quietly(self):
        with self.assertNoLogs("calltrees", level="WARNING"):
            main.check_listen_address(Settings(host="127.0.0.1", port=8000))

    def test_every_interface_is_accepted(self):
        main.check_listen_address(Settings(host="0.0.0.0", port=8000))
        # uvicorn's own spelling of the same thing.
        main.check_listen_address(Settings(host="", port=8000))

    def test_a_name_that_does_not_resolve_names_the_variable(self):
        settings = Settings(host="calltrees.example.invalid", port=8000)
        with self.assertRaises(SystemExit) as raised:
            main.check_listen_address(settings)

        message = str(raised.exception)
        self.assertIn("CALLTREES_HOST", message)
        self.assertIn("calltrees.example.invalid", message)
        # The fix, not just the complaint.
        self.assertIn("0.0.0.0", message)

    def test_loopback_in_a_cluster_warns_that_nothing_can_reach_it(self):
        """The opposite mistake, and it resolves perfectly.

        127.0.0.1 is right on a laptop and wrong in a pod, where the only
        thing that can reach it is the pod itself -- so this cannot be fatal,
        and it cannot be silent either.
        """
        with (
            mock.patch.dict(os.environ, {main.IN_CLUSTER: "10.0.0.1"}),
            self.assertLogs("calltrees", level="WARNING") as logged,
        ):
            main.check_listen_address(Settings(host="127.0.0.1", port=8000))

        line = logged.records[0]
        self.assertEqual(getattr(line, "event", ""), "startup.loopback_bind")
        self.assertIn("CALLTREES_HOST=0.0.0.0", line.getMessage())

    def test_loopback_outside_a_cluster_is_the_normal_case(self):
        """On a laptop 127.0.0.1 is the right answer and says nothing."""
        without = {k: v for k, v in os.environ.items() if k != main.IN_CLUSTER}
        with (
            mock.patch.dict(os.environ, without, clear=True),
            self.assertNoLogs("calltrees", level="WARNING"),
        ):
            main.check_listen_address(Settings(host="localhost", port=8000))


if __name__ == "__main__":
    logging.basicConfig()
    unittest.main()
