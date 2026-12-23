import importlib.util
import io
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "delete_workout", Path(__file__).resolve().parents[1] / "delete_workout.py"
)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class DeleteWorkoutTests(unittest.TestCase):
    def test_invalid_ids_cannot_become_sql(self):
        for value in ("", "0", "-1", "1; DELETE FROM workouts", "1.5", "9223372036854775808"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                helper.deletion_sql(value)

    def run_helper(self, answers, error=None, interactive=True):
        with patch.object(helper.sys.stdin, "isatty", return_value=interactive), \
             patch("builtins.input", side_effect=answers), \
             patch.object(helper.subprocess, "run", side_effect=error) as run, \
             patch("sys.stdout", new_callable=io.StringIO) as output, \
             patch("sys.stderr", new_callable=io.StringIO):
            status = helper.main()
        return status, run, output.getvalue()

    def test_cancel_and_noninteractive_do_not_run_docker(self):
        for answers, interactive in ((["1285", "yes"], True), ([], False), (["bad"], True)):
            with self.subTest(answers=answers):
                _, run, _ = self.run_helper(answers, interactive=interactive)
                run.assert_not_called()

    def test_confirmed_deletion_is_atomic_and_scoped(self):
        status, run, output = self.run_helper(["1285", "DELETE 1285"])
        self.assertEqual(status, 0)
        run.assert_called_once()
        command = run.call_args.args[0]
        self.assertIn("ON_ERROR_STOP=1", command)
        self.assertIn("-X", command)
        sql = run.call_args.kwargs["input"]
        self.assertTrue(sql.startswith("BEGIN;"))
        self.assertTrue(sql.endswith("COMMIT;\n"))
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("IF NOT FOUND", sql)
        deletions = [line for line in sql.splitlines() if line.startswith("DELETE")]
        self.assertEqual(len(deletions), 7)
        for line in deletions:
            self.assertIn("WHERE", line)
        self.assertEqual(deletions[-1], "DELETE FROM workouts WHERE id = 1285 RETURNING id;")
        self.assertIn("Deleted workout 1285.", output)

    def test_database_failure_does_not_report_success(self):
        status, _, output = self.run_helper(
            ["1285", "DELETE 1285"], subprocess.CalledProcessError(1, "docker")
        )
        self.assertEqual(status, 1)
        self.assertNotIn("Deleted workout", output)


if __name__ == "__main__":
    unittest.main()
