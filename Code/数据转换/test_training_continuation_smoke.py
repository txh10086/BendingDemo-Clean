# coding: utf-8
"""Run a real one-epoch continuation on the retained synthetic fixture only."""
import hashlib
import json
import shutil
import time
import uuid
from pathlib import Path

import training_service as service


def main():
    fixture = service.ROOT / '训练结果/training_smoke_test'
    checkpoints = list(fixture.glob('verified_*/output/weights/last.pt'))
    if not checkpoints:
        raise RuntimeError('先运行 test_training_service.py --smoke 生成测试数据')
    checkpoint = checkpoints[0]
    data = fixture / 'dataset/data.yaml'
    assert data.is_file()
    service.JOBS = service.ROOT / '训练结果/continuation_smoke_test/jobs'
    parent_id = uuid.uuid4().hex
    parent = service.JOBS / parent_id
    (parent / 'output/weights').mkdir(parents=True)
    shutil.copy2(checkpoint, parent / 'output/weights/last.pt')
    (parent / 'output/results.csv').write_text('epoch,metrics/mAP50(B)\n1,0.1\n', encoding='utf-8')
    config = {'data': str(data), 'model': str(service.ROOT / 'yolo26n.pt'), 'epochs': 2,
              'imgsz': 64, 'batch': 2, 'patience': 50, 'device': 'cpu', 'lr0': .01, 'seed': 42}
    service.atomic_json(parent / 'job.json', {'id': parent_id, 'config': config})
    service.atomic_json(parent / 'status.json', {'state': 'completed'})
    original_hash = hashlib.sha256((parent / 'output/weights/last.pt').read_bytes()).hexdigest()
    job = service.continue_job({'id': parent_id, 'additional_epochs': 1})['job']
    print('Synthetic continuation job:', job['id'], flush=True)
    deadline = time.time() + 180
    while time.time() < deadline:
        job = service.job_status(job['id'])['job']
        print(job['state'], job['completed_epochs'], flush=True)
        if job['state'] in {'completed', 'failed', 'cancelled'}:
            break
        time.sleep(3)
    else:
        service.cancel_job(job['id'])
        raise AssertionError('Continuation smoke timed out')
    assert job['state'] == 'completed', job['log']
    assert job['completed_epochs'] == 1 and job['best_available'] and job['last_available']
    assert job['config']['patience'] == 0 and job['config']['lr0'] == .001
    assert job['continuation']['parent_id'] == parent_id
    assert job['continuation']['mode'] == 'weights_only_new_stage'
    assert job['id'] != parent_id
    assert hashlib.sha256((parent / 'output/weights/last.pt').read_bytes()).hexdigest() == original_hash
    print('PASS: real new-stage continuation from stripped last.pt; original weights unchanged; metrics and best/last weights generated', flush=True)
    print('Output:', job['output'], flush=True)

    # Ask a real new worker to stop, wait for a complete checkpoint, then continue.
    stopped = service.start_job({'data_path':str(data),'model':str(service.ROOT/'yolo26n.pt'),
                                'epochs':20,'imgsz':64,'batch':2,'device':'cpu','patience':0})['job']
    time.sleep(.5)
    stopped = service.cancel_job(stopped['id'])['job']
    assert stopped['stop_requested']
    deadline = time.time()+120
    while time.time()<deadline:
        stopped=service.job_status(stopped['id'])['job']
        if stopped['state'] in {'cancelled','completed','failed'}:break
        time.sleep(1)
    assert stopped['state']=='cancelled',stopped['log']
    assert stopped['last_available'] and stopped['completed_epochs']>=1
    assert stopped['completed_epochs']<20
    options,metadata=service.continuation_plan({'id':stopped['id']})
    assert options['epochs']==20-stopped['completed_epochs']
    print('PASS: real graceful stop saves last.pt, then plans remaining epochs for continuation',flush=True)


if __name__ == '__main__':
    main()
