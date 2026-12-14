import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import cv2
import numpy as np
import stitch_service as service


class StitchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = self.root / '中文采集'
        (self.data / 'color').mkdir(parents=True)
        (self.data / 'depth').mkdir()
        for index in range(2):
            (self.data / 'color' / f'rgb_image_{index:05d}.jpg').write_bytes(b'test')
            (self.data / 'depth' / f'depth_image_{index:05d}.png').write_bytes(b'test')
        intrinsic = {'intrinsic': [1000, 1000, 100, 80], 'dist_coefficients': [0]*5}
        self.intrinsics = {'intrinsic_2d_camera': intrinsic, 'intrinsic_3d_camera': intrinsic,
                           'intrinsic_cam3d_in_cam2d': [0, 0, 0, 1, 0, 0, 0]}
        (self.data / 'intri_param.json').write_text(json.dumps(self.intrinsics))
        self.payload = {'input_directory': str(self.data)}
        self.patcher = patch.object(service, 'output_dir', return_value=self.root / 'outputs')
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    def test_discovery_validation_and_intrinsic_alignment(self):
        info = service.inspect_input(self.payload)
        self.assertEqual(info['frame_count'], 2)
        self.assertEqual(info['missing_depth'], [])
        engine = service.load_engine()
        service.configure_engine(engine, service.validated_config(self.payload), self.root / 'result')
        self.assertIsNone(engine.ROI_MIN_MM)
        self.assertEqual(engine.DEPTH_SCALE, .001)
        other = json.loads(json.dumps(self.intrinsics))
        other['intrinsic_2d_camera']['intrinsic'][0] = 2000
        (self.data / 'intri_param.json').write_text(json.dumps(other))
        with self.assertRaisesRegex(ValueError, 'pixel-aligned'):
            service.configure_engine(engine, service.validated_config(self.payload), self.root / 'result')

    def test_missing_depth_and_invalid_parameters(self):
        (self.data / 'depth/depth_image_00001.png').unlink()
        with self.assertRaisesRegex(ValueError, '缺少'):
            service.validated_config(self.payload)
        (self.data / 'depth/depth_image_00001.png').write_bytes(b'test')
        for key, value in [('voxel_mm', 0), ('depth_scale', float('nan')), ('min_depth_m', 2), ('normal_radius_mm', 'bad'), ('cleanup_mode', 'invalid')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                service.validated_config({**self.payload, key: value})

    def test_enhanced_cleanup_independent_of_fixed_roi(self):
        engine = service.load_engine()
        config = service.validated_config({**self.payload, 'cleanup_mode': 'enhanced'})
        service.configure_engine(engine, config, self.root / 'out')
        self.assertTrue(engine.COMPONENT_ATTACH_WITHOUT_ROI)
        self.assertFalse(engine._roi_enabled())
        self.assertEqual(engine.STATISTICAL_NEIGHBORS, 24)
        # Isolate topology here: a nearby disconnected feature must survive;
        # an equally dense distant fragment must be removed with ROI disabled.
        engine.OUTLIER_MIN_NEIGHBORS = 0
        engine.STATISTICAL_NEIGHBORS = 0
        engine.COMPONENT_VOXEL_MM = .25
        engine.COMPONENT_MIN_POINTS = 20
        engine.COMPONENT_ANCHOR_POINTS = 200
        engine.COMPONENT_ATTACH_MM = 1.1
        y, x = np.mgrid[0:40, 0:40]
        main = np.column_stack((x.ravel()*.0002, y.ravel()*.0002, np.ones(1600)))
        y, x = np.mgrid[0:10, 0:5]
        near = np.column_stack((.0085+x.ravel()*.0002, y.ravel()*.0002, np.ones(50)))
        far = near + [.02, 0, 0]
        points = np.vstack((main, near, far))
        result, colors, report = engine._clean_fused_points(points, np.ones((1700, 3), np.uint8), lambda _: None)
        self.assertEqual(len(result), 1650)
        self.assertEqual(report['components']['detached_fragment_points'], 50)
        self.assertFalse(report['roi']['enabled'])
        np.testing.assert_array_equal(result, np.vstack((main, near)))
        self.assertEqual(len(colors), len(result))

    def test_statistical_filter_rejects_isolated_points_and_retains_surface(self):
        engine = service.load_engine()
        y, x = np.mgrid[0:40, 0:40]
        surface = np.column_stack((x.ravel()*.0002, y.ravel()*.0002, np.ones(1600)))
        outliers = np.array([[1., 0., 1.], [-1., 0., 1.], [0., 1., 1.]])
        keep, report = engine._statistical_inlier_mask(np.vstack((surface, outliers)), 24, 2.)
        self.assertTrue(keep[:len(surface)].all())
        self.assertFalse(keep[-3:].any())
        self.assertTrue(report['enabled'])
        self.assertEqual(report['neighbors'], 24)

    def test_both_depth_encodings_and_chinese_paths(self):
        engine = service.load_engine()
        expected = np.array([[1000., 1010.], [0, 800.]], np.float32)
        packed = expected.view(np.uint8).reshape(2, 2, 4)
        for image in (expected.astype(np.uint16), packed):
            ok, encoded = cv2.imencode('.png', image)
            self.assertTrue(ok)
            path = self.root / '深度.png'
            encoded.tofile(str(path))
            np.testing.assert_allclose(engine.read_depth(path), expected * .001, atol=1e-6)

    def test_no_overwrite_and_artifact_scope(self):
        out = self.root / 'result'
        out.mkdir()
        (out / 'fused_cloud.ply').write_bytes(b'original')
        with self.assertRaisesRegex(ValueError, '已有拼接结果'):
            service.start({**self.payload, 'output_directory': str(out)})
        self.assertEqual((out / 'fused_cloud.ply').read_bytes(), b'original')
        with self.assertRaises(ValueError):
            service.artifact_path('../escape', 'fused_cloud.ply')
        with self.assertRaises(ValueError):
            service.artifact_path('a'*32, '../portable_config.json')
        result = service.dispatch('intrinsics', {'content': json.dumps(self.intrinsics)})
        self.assertTrue(Path(result['intrinsics_file']).is_file())
        with self.assertRaises(ValueError):
            service.dispatch('intrinsics', {'content': '{}'})

    def test_completed_job_http_preview_and_artifacts(self):
        import threading
        import urllib.request
        import urllib.error
        from http.server import ThreadingHTTPServer
        from inference_service import Handler
        job_id = 'a'*32
        work = service.job_path(job_id)
        work.mkdir(parents=True)
        result = self.root / 'result'
        result.mkdir()
        service.write_job(work, {'id': job_id, 'state': 'completed', 'point_count': 1, 'output_directory': str(result)})
        np.save(work / 'preview.npy', np.array([[0., 0., 1., 0., 0., 1.]]), allow_pickle=False)
        (result / 'fused_cloud.ply').write_bytes(b'ply\ntest output')
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = 'http://127.0.0.1:' + str(server.server_address[1])
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            request = urllib.request.Request(base + '/api/stitch/preview', data=json.dumps({'id':job_id}).encode(), headers={'Content-Type':'application/json'})
            with opener.open(request) as response:
                cloud = json.load(response)['cloud']
                self.assertEqual(cloud['unit'], 'm')
                self.assertEqual(cloud['normals'], [[0, 0, 1]])
            with opener.open(base + '/api/stitch/files/' + job_id + '/fused_cloud.ply') as response:
                self.assertIn('fused_cloud.ply', response.headers['Content-Disposition'])
                self.assertEqual(response.read(), b'ply\ntest output')
            with self.assertRaises(urllib.error.HTTPError) as caught:
                opener.open(base + '/api/stitch/files/' + job_id + '/portable_config.json')
            self.assertEqual(caught.exception.code, 400)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_legacy_sparse_preview_rebuilds_from_complete_ply(self):
        import sys
        sys.path.insert(0, str(service.ROOT / '点云脚本'))
        from crop_cloud_by_boxes import write_ply, read_ply
        job_id = 'b'*32
        work = service.job_path(job_id)
        work.mkdir(parents=True)
        result = self.root / 'dense_result'
        result.mkdir()
        fields = [(name, '<f4') for name in ('x', 'y', 'z', 'nx', 'ny', 'nz', 'curvature')]
        vertices = np.zeros(100, dtype=fields)
        vertices['x'] = np.linspace(0, 1, 100)
        vertices['z'] = vertices['nz'] = 1
        file = result / 'fused_cloud.ply'
        write_ply(file, vertices, [('float', key) for key, _ in fields])
        original = file.read_bytes()
        job = {'id': job_id, 'state': 'completed', 'point_count': 100, 'output_directory': str(result)}
        service.write_job(work, job)
        np.save(work / 'preview.npy', np.array([[0, 0, 1, 0, 0, 1]], np.float32))
        cloud = service.dispatch('preview', {'id': job_id, 'limit': 75})['cloud']
        self.assertEqual(cloud['preview_points'], 75)
        self.assertEqual(cloud['total_points'], 100)
        self.assertEqual(cloud['points'][0], [0, 0, 1])
        self.assertEqual(cloud['points'][-1], [1, 0, 1])
        self.assertEqual(file.read_bytes(), original)
        with patch('crop_cloud_by_boxes.read_ply', side_effect=AssertionError('cache must be reused')):
            self.assertEqual(service.dispatch('preview', {'id': job_id, 'limit': 100})['cloud']['preview_points'], 100)
        for limit in (0, -1, 1000001, 1.5, True):
            with self.subTest(limit=limit), self.assertRaisesRegex(ValueError, '预览点数'):
                service.dispatch('preview', {'id': job_id, 'limit': limit})


if __name__ == '__main__':
    unittest.main()
