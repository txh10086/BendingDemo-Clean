# coding: utf-8
"""Hardware-free contract tests; fake SDK methods follow the supplied 2.6 samples."""
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import camera_service as service


class Status:
    def __init__(self, ok=True):
        self.ok = ok

    def is_ok(self):
        return self.ok

    def error_description(self):
        return 'device offline'


class Array:
    def __init__(self, data):
        self.value = data

    def data(self):
        return self.value


class Frame2D:
    mono = False

    def color_type(self):
        return 0 if self.mono else 1

    def get_gray_scale_image(self):
        return Array(np.full((3, 4), 123, np.uint8))

    def get_color_image(self):
        return Array(np.full((3, 4, 3), (0, 0, 255), np.uint8))


class Frame3D:
    def get_depth_map(self):
        return Array(np.array([[100, 150], [np.nan, 0]], dtype=np.float32))

    def get_untextured_point_cloud_with_normals(self):
        return Array(np.array([[[0, 0, 100, 0, 0, 1, .1], [1, 2, 150, 0, 1, 0, .2]],
                               [[0, 0, np.nan, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0, 0]]], dtype=np.float32))

    def save_untextured_point_cloud_with_normals(self, format, path):
        Path(path).write_text('ply\nformat ascii 1.0\nelement vertex 2\nproperty float x\nproperty float y\nproperty float z\nproperty float nx\nproperty float ny\nproperty float nz\nend_header\n0 0 100 0 0 1\n1 2 150 0 1 0\n', encoding='ascii')
        return Status()


class Camera:
    def __init__(self):
        self.connected = False
        self.capture_count = 0
        self.fail_3d = False

    @staticmethod
    def discover_cameras():
        return [types.SimpleNamespace(model='Mech-Eye', ip_address='192.168.1.10', serial_number='TEST')]

    def connect(self, ip):
        self.connected = True
        return Status()

    def get_camera_status(self, status):
        return Status(self.connected)

    def disconnect(self):
        self.connected = False  # Real SDK returns void.

    def capture_2d(self, frame):
        return Status(self.connected)

    def capture_3d(self, frame):
        self.capture_count += 1
        return Status(self.connected and not self.fail_3d)


SDK = types.SimpleNamespace(Camera=Camera, Frame2D=Frame2D, Frame3D=Frame3D, CameraStatus=object,
                            ColorTypeOf2DCamera_Monochrome=0, FileFormat_PLY=0)


class CameraTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='camera-test-')
        self.directory = Path(self.temp.name) / '中文目录'
        self.patcher = patch.object(service, 'output_dir', return_value=self.directory)
        self.patcher.start()
        self.camera = service.CameraService()
        self.camera.sdk = SDK

    def tearDown(self):
        self.camera.close()
        self.patcher.stop()
        self.temp.cleanup()

    def connect(self):
        result = self.camera.dispatch('discover', {})
        self.assertEqual(result['devices'][0]['serial_number'], 'TEST')
        self.assertTrue(self.camera.dispatch('connect', {'ip': '192.168.1.10'})['connected'])

    def test_all_capture_files_and_shared_3d_frame(self):
        self.connect()
        result = self.camera.dispatch('capture', {'kind': 'all'})
        self.assertTrue(result['ok'], result['errors'])
        self.assertEqual(self.camera.camera.capture_count, 1)
        self.assertEqual(set(result['products']), {'image', 'depth', 'cloud'})
        self.assertEqual(result['products']['cloud']['total_points'], 2)
        self.assertEqual(result['products']['cloud']['normals'][0], [0, 0, 1])
        json.dumps(result, allow_nan=False)
        directory = Path(result['directory'])
        self.assertEqual(result['index'], 0)
        self.assertTrue((directory / 'color/rgb_image_00000.jpg').is_file())
        self.assertTrue((directory / 'depth/depth_image_00000.png').is_file())
        self.assertTrue((directory / 'ply/point_cloud_00000.ply').is_file())
        depth = cv2.imdecode(np.fromfile(service.artifact_path(result['id'], 'depth.tiff'), np.uint8), cv2.IMREAD_UNCHANGED)
        self.assertEqual(depth.dtype, np.float32)
        self.assertTrue(np.isnan(depth[1, 0]))
        self.assertEqual(depth[0, 1], 150)
        png = cv2.imdecode(np.fromfile(directory / 'depth/depth_image_00000.png', np.uint8), cv2.IMREAD_UNCHANGED)
        self.assertEqual(png.dtype, np.uint16)
        np.testing.assert_array_equal(png, [[100, 150], [0, 0]])
        image = cv2.imdecode(np.fromfile(directory / 'color/rgb_image_00000.jpg', np.uint8), cv2.IMREAD_UNCHANGED)
        np.testing.assert_allclose(image[0, 0], [0, 0, 255], atol=2)
        self.assertIn('property float nx', (directory / 'ply/point_cloud_00000.ply').read_text())
        self.assertTrue(service.artifact_path(result['id'], 'image.jpg').is_file())
        self.assertFalse(self.camera.dispatch('disconnect', {})['connected'])

    def test_monochrome_and_individual_capture(self):
        self.connect()
        with patch.object(Frame2D, 'mono', True):
            result = self.camera.dispatch('capture', {'kind': 'image'})
        self.assertTrue(result['ok'])
        self.assertEqual(set(result['products']), {'image'})
        image = cv2.imdecode(np.fromfile(Path(result['products']['image']['path']), np.uint8), cv2.IMREAD_UNCHANGED)
        self.assertEqual(image.shape, (3, 4))
        result = self.camera.dispatch('capture', {'kind': 'cloud'})
        self.assertEqual(set(result['products']), {'cloud'})

    def test_offline_partial_failure_and_request_validation(self):
        with self.assertRaisesRegex(ValueError, '未连接'):
            self.camera.dispatch('capture', {'kind': 'all'})
        with self.assertRaisesRegex(ValueError, 'IPv4'):
            self.camera.dispatch('connect', {'ip': 'bad'})
        self.connect()
        self.camera.camera.fail_3d = True
        result = self.camera.dispatch('capture', {'kind': 'all'})
        self.assertFalse(result['ok'])
        self.assertEqual(set(result['products']), {'image'})
        self.assertIn('device offline', result['errors'][0])
        self.camera.camera.connected = False
        self.assertFalse(self.camera.dispatch('status', {})['connected'])
        self.assertIsNone(self.camera.camera)
        with self.assertRaisesRegex(ValueError, '采集类型'):
            self.camera.dispatch('capture', {'kind': 'bad'})
        with self.assertRaises(ValueError):
            service.artifact_path('../etc', 'image.png')
        with self.assertRaises(ValueError):
            service.artifact_path('a'*32, '../portable_config.json')

    def test_missing_sdk_and_busy_lock(self):
        self.camera.sdk = None
        with patch.object(service.importlib, 'import_module', side_effect=ImportError('missing')):
            with self.assertRaisesRegex(ValueError, 'MechEyeAPI'):
                self.camera.dispatch('discover', {})
        self.assertFalse(self.camera.dispatch('status', {})['connected'])
        with self.camera.lock:
            with self.assertRaisesRegex(ValueError, '正在处理'):
                self.camera.dispatch('status', {})

    def test_custom_directory_numbering_restart_and_existing_files(self):
        self.connect()
        folder = self.directory / 'MechImage' / 'DN300' / '2026-11-19'
        (folder / 'depth').mkdir(parents=True)
        existing = folder / 'depth/depth_image_00003.png'
        existing.write_bytes(b'keep existing data')
        first = self.camera.dispatch('capture', {'kind': 'all', 'save_directory': str(folder)})
        self.assertTrue(first['ok'], first['errors'])
        self.assertEqual(first['directory'], str(folder.resolve()))
        self.assertEqual(first['index'], 4)
        for product in first['products'].values():
            self.assertIn('00004', product['filename'])
        self.assertEqual(existing.read_bytes(), b'keep existing data')
        self.camera.close()
        self.camera = service.CameraService()
        self.camera.sdk = SDK
        self.connect()
        second = self.camera.dispatch('capture', {'kind': 'image', 'save_directory': str(folder)})
        self.assertEqual(second['index'], 5)
        self.assertEqual(second['products']['image']['filename'], 'rgb_image_00005.jpg')
        self.assertTrue((folder / 'color/rgb_image_00004.jpg').is_file())
        with self.assertRaises(FileExistsError):
            service.publish(Path(second['products']['image']['path']), existing)
        self.assertEqual(existing.read_bytes(), b'keep existing data')
        with self.assertRaisesRegex(ValueError, '绝对路径'):
            self.camera.dispatch('capture', {'kind': 'all', 'save_directory': 'relative/directory'})

    def test_depth_png_encoding(self):
        depth = np.array([[12.25, 12.75, .1], [np.nan, np.inf, -1]], dtype=np.float32)
        png = service.depth_png(depth)
        self.assertEqual(png.dtype, np.uint16)
        np.testing.assert_array_equal(png, [[12, 13, 1], [0, 0, 0]])
        with self.assertRaisesRegex(ValueError, '65535'):
            service.depth_png(np.array([[65536.]]))

    def test_choose_directory_selected_cancelled_and_busy(self):
        selected = self.directory / "中文文件夹' $test"
        selected.mkdir(parents=True)
        process = types.SimpleNamespace(returncode=0, stdout=json.dumps({'directory': str(selected)}), stderr='')
        with patch.object(service.subprocess, 'run', return_value=process) as run:
            # The dialog works without an SDK or camera, including while camera work is busy.
            with self.camera.lock:
                result = self.camera.dispatch('choose-directory', {'initial_directory': str(selected / 'not-created')})
            self.assertEqual(result, {'ok': True, 'cancelled': False, 'directory': str(selected)})
            arguments = run.call_args
            self.assertEqual(json.loads(arguments.kwargs['input'])['initial_directory'], str(selected))
            self.assertNotIn(str(selected), ' '.join(arguments.args[0]))
            self.assertEqual(arguments.args[0][0], service.sys.executable)
            self.assertIn('-c', arguments.args[0])
            compile(service.FOLDER_DIALOG_SCRIPT, '<folder-dialog>', 'exec')
        with patch.object(service.subprocess, 'run', return_value=types.SimpleNamespace(returncode=0, stdout='{"directory":""}', stderr='')):
            result = self.camera.dispatch('choose-directory', {})
            self.assertTrue(result['cancelled'])
            self.assertEqual(result['directory'], '')
        with self.camera.folder_dialog_lock:
            with self.assertRaisesRegex(ValueError, '已打开'):
                self.camera.dispatch('choose-directory', {})
        with patch.object(service.subprocess, 'run', return_value=types.SimpleNamespace(returncode=1, stdout='', stderr='dialog error')):
            with self.assertRaisesRegex(ValueError, '无法打开'):
                self.camera.dispatch('choose-directory', {})

    def test_http_capture_and_numbered_downloads(self):
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        from inference_service import Handler
        self.connect()
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = 'http://127.0.0.1:' + str(server.server_address[1])
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with patch.object(service, 'CAMERA', self.camera):
                with patch.object(service, 'choose_save_directory', return_value={'ok': True, 'cancelled': False, 'directory': str(self.directory)}):
                    request = urllib.request.Request(base + '/api/camera/choose-directory', data=b'{}',
                                                     headers={'Content-Type': 'application/json'})
                    with opener.open(request) as response:
                        self.assertEqual(json.load(response)['directory'], str(self.directory))
                payload = {'kind': 'all', 'save_directory': str(self.directory / '用户保存目录')}
                request = urllib.request.Request(base + '/api/camera/capture',
                                                 data=json.dumps(payload).encode(),
                                                 headers={'Content-Type': 'application/json'})
                with opener.open(request) as response:
                    result = json.load(response)
                self.assertTrue(result['ok'], result['errors'])
                for key in ('image', 'depth', 'cloud'):
                    product = result['products'][key]
                    path = product.get('raw_url', product['url'])
                    with opener.open(base + path + '?filename=' + product['filename']) as response:
                        self.assertIn(product['filename'], response.headers['Content-Disposition'])
                        self.assertEqual(response.read(), Path(product['path']).read_bytes())
                with opener.open(base + result['products']['depth']['float_url']) as response:
                    self.assertGreater(len(response.read()), 0)
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    opener.open(base + '/api/camera/files/not-a-uuid/depth.png')
                self.assertEqual(caught.exception.code, 400)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_preview_filters_invalid_data_and_bounds_size(self):
        array = np.tile([1., 2., 3., 0., 0., 2.], (100, 1))
        array[0, 0] = np.nan
        array[1, 3] = np.nan
        result = service.cloud_preview(array, limit=10)
        self.assertEqual(result['total_points'], 99)
        self.assertEqual(result['preview_points'], 10)
        self.assertEqual(result['normals'][0], [0, 0, 0])
        self.assertEqual(result['normals'][-1], [0, 0, 1])
        json.dumps(result, allow_nan=False)
        dtype = [('point', [('x', 'f4'), ('y', 'f4'), ('z', 'f4')]),
                 ('normal', [('x', 'f4'), ('y', 'f4'), ('z', 'f4'), ('curvature', 'f4')])]
        nested = np.zeros((2, 2), dtype=dtype)
        nested['point']['z'] = 10
        nested['normal']['z'] = 1
        self.assertEqual(service.cloud_preview(nested)['total_points'], 4)
        with self.assertRaisesRegex(ValueError, '没有有效'):
            service.depth_preview(np.full((2, 2), np.nan))
        preview, stats = service.depth_preview(np.array([[10, 10], [np.nan, 0]], dtype=np.float32))
        self.assertEqual(stats['min_mm'], stats['max_mm'])
        np.testing.assert_array_equal(preview[1, 0], [0, 0, 0])


if __name__ == '__main__':
    unittest.main()
