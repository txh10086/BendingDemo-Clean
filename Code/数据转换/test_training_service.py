# coding: utf-8
"""Service validation tests; --smoke also runs a tiny real one-epoch YOLO job."""
import base64
import io
import json
import os
import sys
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile
from pathlib import Path

import training_service as service


class TrainingValidation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_dataset_normalization(self):
        import yaml
        (self.directory / 'images/train').mkdir(parents=True)
        (self.directory / 'images/val').mkdir(parents=True)
        data = self.directory / 'source.yaml'
        data.write_text('train: images/train\nval: images/val\nnames: [part]\ndownload: echo must-not-run\n', encoding='utf-8')
        destination = service.prepare_dataset({'data_path': str(data)}, self.directory)
        config = yaml.safe_load(destination.read_text(encoding='utf-8'))
        self.assertNotIn('download', config)
        self.assertEqual(config['train'], str((self.directory / 'images/train').resolve()))

    def test_upload_rebase_and_traversal(self):
        import yaml
        encoded = lambda text: base64.b64encode(text.encode()).decode()
        files = [{'path': 'data.yaml', 'data': encoded('path: /old/location\ntrain: /old/images/train\nval: /old/images/val\nnames: [part]\n')},
                 {'path': 'images/train/one.jpg', 'data': encoded('image')}, {'path': 'images/val/one.jpg', 'data': encoded('image')}]
        output = service.prepare_dataset({'dataset_mode': 'upload', 'files': files}, self.directory)
        config = yaml.safe_load(output.read_text(encoding='utf-8'))
        self.assertIn(str(self.directory), config['train'])
        self.assertTrue(Path(config['train']).is_dir())
        with self.assertRaises(ValueError):
            service.prepare_dataset({'dataset_mode': 'upload', 'files': [{'path': '../escape', 'data': encoded('x')}]}, self.directory)

    def test_invalid_parameters(self):
        for value in ('nan', -1, 1.2, 10001):
            with self.assertRaises(ValueError):
                service.numeric({'epochs': value}, 'epochs', 100, 1, 10000)
        for job_id in ('../anything', '', None):
            with self.assertRaises(ValueError):
                service.job_directory(job_id)

    def test_unavailable_artifacts(self):
        original = service.JOBS
        try:
            service.JOBS = self.directory
            job = self.directory / ('a' * 32)
            job.mkdir()
            service.atomic_json(job / 'job.json', {'id': 'a'*32, 'config': {'epochs': 1}})
            service.atomic_json(job / 'status.json', {'state': 'completed'})
            with self.assertRaises(ValueError):
                service.artifact({'id': 'a'*32, 'name': '../../data.yaml'})
        finally:
            service.JOBS = original

    def test_cancel_managed_process(self):
        original = service.JOBS
        job_id = 'b' * 32
        process = None
        try:
            service.JOBS = self.directory
            job = self.directory / job_id
            job.mkdir()
            service.atomic_json(job / 'job.json', {'id': job_id, 'config': {'epochs': 2}})
            service.atomic_json(job / 'status.json', {'state': 'running'})
            process = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
            service.PROCESSES[job_id] = process
            self.assertTrue(service.pid_alive(process.pid))
            status = service.cancel_job(job_id)
            self.assertEqual(status['job']['state'], 'cancelled')
            self.assertIsNotNone(process.poll())
        finally:
            if process and process.poll() is None:
                process.kill()
                process.wait()
            service.PROCESSES.pop(job_id, None)
            service.JOBS = original

    def test_early_stop_and_continuation(self):
        import yaml
        original = service.JOBS
        job_id = 'c' * 32
        try:
            service.JOBS = self.directory
            job = self.directory / job_id
            (job / 'output/weights').mkdir(parents=True)
            (job / 'images/train').mkdir(parents=True)
            (job / 'images/val').mkdir(parents=True)
            (job / 'data.yaml').write_text(yaml.safe_dump({'path':str(job),'train':'images/train','val':'images/val','names':['part']}),encoding='utf-8')
            config={'data':str(job/'data.yaml'),'model':'old.pt','epochs':250,'imgsz':640,'batch':8,'device':'auto','seed':42,'lr0':.01,'patience':50}
            service.atomic_json(job/'job.json',{'id':job_id,'config':config})
            service.atomic_json(job/'status.json',{'state':'completed'})
            (job/'output/results.csv').write_text('epoch,metrics/mAP50(B)\n'+''.join(f'{i+1},0.5\n' for i in range(94)),encoding='utf-8')
            (job/'training.log').write_text('\x1b[34mEarlyStopping: \x1b[0mTraining stopped early as no improvement observed in last 50 epochs. Best results observed at epoch 44, best model saved as best.pt.\n',encoding='utf-8')
            last=job/'output/weights/last.pt';last.write_bytes(b'checkpoint')
            state=service.job_status(job_id)['job']
            self.assertTrue(state['early_stopped']);self.assertEqual(state['best_epoch'],44)
            self.assertNotIn('\x1b[',state['log'])
            options,metadata=service.continuation_plan({'id':job_id})
            self.assertEqual(options['epochs'],156);self.assertEqual(options['patience'],0)
            self.assertEqual(options['lr0'],.001);self.assertEqual(options['model'],str(last))
            self.assertEqual(metadata['mode'],'weights_only_new_stage');self.assertEqual(metadata['prior_total_epochs'],94)
            self.assertEqual(last.read_bytes(),b'checkpoint')
            with patch.object(service,'start_job',return_value={'ok':True}) as start:
                self.assertTrue(service.continue_job({'id':job_id,'additional_epochs':10})['ok'])
                self.assertEqual(start.call_args.args[0]['epochs'],10)
                self.assertEqual(start.call_args.kwargs['continuation']['parent_id'],job_id)
            for payload in ({'id':job_id,'additional_epochs':0},{'id':job_id,'checkpoint':'../best.pt'},{'id':job_id,'checkpoint':'best.pt'},{'id':None}):
                with self.assertRaises(ValueError):service.continuation_plan(payload)
            service.atomic_json(job/'status.json',{'state':'running','pid':os.getpid()})
            with self.assertRaises(ValueError):service.continuation_plan({'id':job_id})
        finally:
            service.JOBS=original

    def test_cooperative_stop_keeps_process_alive_until_checkpoint(self):
        original = service.JOBS
        job_id = 'e' * 32
        process = None
        try:
            service.JOBS = self.directory
            directory = self.directory / job_id
            directory.mkdir()
            service.atomic_json(directory / 'job.json', {'id':job_id,'config':{'epochs':10}})
            service.atomic_json(directory / 'status.json', {'state':'running','graceful_stop':True})
            process = subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'])
            service.PROCESSES[job_id] = process
            status = service.cancel_job(job_id)['job']
            self.assertTrue(status['stop_requested'])
            self.assertEqual(status['state'],'running')
            self.assertIsNone(process.poll())
            self.assertTrue((directory / 'stop_requested').is_file())
        finally:
            if process and process.poll() is None:process.terminate();process.wait(timeout=10)
            service.PROCESSES.pop(job_id,None)
            service.JOBS=original


def smoke():
    from PIL import Image, ImageDraw
    import yaml
    root = service.ROOT / '训练结果' / 'training_smoke_test'
    root.mkdir(parents=True, exist_ok=True)
    dataset = root / 'dataset'
    for split, count in (('train', 4), ('val', 2)):
        (dataset / 'images' / split).mkdir(parents=True, exist_ok=True)
        (dataset / 'labels' / split).mkdir(parents=True, exist_ok=True)
        for i in range(count):
            image = Image.new('RGB', (96, 96), (30 + i*5, 30, 30))
            draw = ImageDraw.Draw(image)
            draw.rectangle((24, 24, 72, 72), fill=(180, 200, 220))
            image.save(dataset / 'images' / split / f'{i}.jpg')
            (dataset / 'labels' / split / f'{i}.txt').write_text('0 0.5 0.5 0.5 0.5\n', encoding='utf-8')
    config = dataset / 'data.yaml'
    config.write_text(yaml.safe_dump({'path': str(dataset.resolve()), 'train': 'images/train', 'val': 'images/val', 'names': ['test_part']}), encoding='utf-8')
    result = service.start_job({'data_path': str(config.resolve()), 'model': str(service.ROOT / 'yolo26n.pt'),
                                'epochs': 1, 'imgsz': 64, 'batch': 2, 'device': 'cpu', 'patience': 1})
    job_id = result['job']['id']
    print('Smoke job:', job_id, flush=True)
    with unittest.TestCase().assertRaises(ValueError):
        service.start_job({'data_path': str(config.resolve())})
    deadline = time.time() + 180
    while time.time() < deadline:
        job = service.job_status(job_id)['job']
        print('Smoke:', job['state'], job['completed_epochs'], flush=True)
        if job['state'] in {'completed', 'failed', 'cancelled'}:
            break
        time.sleep(3)
    else:
        service.cancel_job(job_id)
        raise AssertionError('Smoke training exceeded 180 seconds')
    if job['state'] != 'completed':
        raise AssertionError(job['log'])
    assert job['completed_epochs'] == 1
    assert job['best_available'] and job['last_available']
    assert any('mAP' in key for key in job['headers'])
    assert 'results.png' in job['artifacts']
    package = service.artifact({'id': job_id, 'name': 'results.zip'})
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(package['data_base64']))) as archive:
        assert archive.testzip() is None
        assert 'weights/best.pt' in archive.namelist()
        assert 'results.csv' in archive.namelist()
    # Verify finished weights can actually be loaded into the detection runtime.
    import inference_service
    best = service.artifact({'id': job_id, 'name': 'best.pt'})
    model = inference_service.load_model({'name': 'smoke_best.pt', 'weights_base64': best['data_base64']})
    assert model['task'] == 'detect' and model['classes']['0'] == 'test_part'
    print('PASS: real one-epoch training, metrics/plots, ZIP weights and model handoff', flush=True)
    print('Output:', job['output'], flush=True)


if __name__ == '__main__':
    run_smoke = '--smoke' in sys.argv
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TrainingValidation)
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        raise SystemExit(1)
    if run_smoke:
        smoke()
