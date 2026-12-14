import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import launch_app


class LauncherCompatibilityTests(unittest.TestCase):
    def run_launcher(self, health):
        report = {'packages': {'numpy': {'ok': True, 'version': 'test'}}, 'cuda': False,
                  'default_model_exists': True, 'settings': {'halcon': {'installed': False}}}
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(launch_app, 'output_dir', return_value=Path(directory)), \
                patch.object(launch_app, 'diagnostics', return_value=report), \
                patch.object(launch_app, 'read_health', return_value=health), \
                patch.object(launch_app.sys, 'argv', ['launch_app.py', '--no-browser']), \
                patch.object(launch_app.subprocess, 'Popen') as spawn, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            status = launch_app.main()
            spawn.assert_not_called()
            return status, output.getvalue()

    def test_old_same_directory_service_is_not_silently_reused(self):
        health = {'application': 'pointcloud-vision', 'app_root': str(launch_app.ROOT), 'api_version': 6}
        status, message = self.run_launcher(health)
        self.assertEqual(status, 1)
        self.assertIn('旧版服务仍在运行', message)
        self.assertNotIn('Ready:', message)

    def test_matching_service_can_be_reused(self):
        health = {'application': 'pointcloud-vision', 'app_root': str(launch_app.ROOT),
                  'service_revision': launch_app.service_revision()}
        status, message = self.run_launcher(health)
        self.assertEqual(status, 0)
        self.assertIn('Ready:', message)

    def test_changed_backend_or_different_application_rejected(self):
        for health in ({'application': 'pointcloud-vision', 'app_root': str(launch_app.ROOT), 'service_revision': 'previous'},
                       {'application': 'another-app', 'app_root': str(launch_app.ROOT)}):
            with self.subTest(health=health):
                self.assertEqual(self.run_launcher(health)[0], 1)


if __name__ == '__main__':
    unittest.main()
