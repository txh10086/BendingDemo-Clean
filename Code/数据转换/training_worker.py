# coding: utf-8
"""One independent, single-device Ultralytics detection training worker."""
import json
import os
import sys
import time
import traceback
from pathlib import Path

from training_service import atomic_json


def train(directory):
    from ultralytics import YOLO
    import torch
    config = json.loads((directory / 'job.json').read_text(encoding='utf-8'))['config']
    state = {'state': 'running', 'epoch': 0, 'epochs': config['epochs'], 'pid': os.getpid(), 'started_at': time.time(), 'graceful_stop': True}
    def write(**updates):
        state.update(updates)
        atomic_json(directory / 'status.json', state)
    try:
        device = ('0' if torch.cuda.is_available() else 'cpu') if config['device'] == 'auto' else config['device']
        if device == '0' and not torch.cuda.is_available():
            raise ValueError('选择了 GPU 0，但当前环境 CUDA 不可用，请改用 CPU 或自动')
        write(device=device)
        model = YOLO(config['model'], task='detect')
        if model.task != 'detect':
            raise ValueError('当前训练只支持 YOLO 目标检测模型')
        def epoch_end(trainer):
            if (directory / 'stop_requested').exists():
                trainer.stop = True
            write(epoch=int(trainer.epoch) + 1, state='running')
        model.add_callback('on_fit_epoch_end', epoch_end)
        model.add_callback('on_train_end', lambda trainer: write(state='validating', epoch=int(trainer.epoch) + 1))
        model.train(data=config['data'], epochs=config['epochs'], imgsz=config['imgsz'], batch=config['batch'],
                    patience=config['patience'], lr0=config['lr0'], seed=config['seed'], device=device,
                    project=str(directory), name='output', exist_ok=False, workers=0,
                    optimizer='AdamW', amp=False, plots=True, save=True, val=True, cache=False, verbose=True)
        stopped = (directory / 'stop_requested').exists()
        if stopped:
            (directory / 'cancelled').write_text('stopped after saving current epoch', encoding='utf-8')
        write(state='cancelled' if stopped else 'completed', finished_at=time.time())
    except BaseException as exc:
        traceback.print_exc()
        write(state='cancelled' if (directory / 'cancelled').exists() else 'failed', error=str(exc), finished_at=time.time())
        raise


if __name__ == '__main__':
    train(Path(sys.argv[1]).resolve())
