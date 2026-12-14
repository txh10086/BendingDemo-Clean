# coding: utf-8
"""Run the supplied RGB-D algorithm outside the HTTP process."""
import sys
import traceback
from datetime import datetime
import numpy as np
import stitch_service as service


def run(job_id):
    job = service.read_job(job_id)
    directory = service.job_path(job_id)
    job['state'] = 'running'
    service.write_job(directory, job)
    try:
        engine = service.load_engine()
        service.configure_engine(engine, job['config'], job['output_directory'])
        cloud, image, mapping = engine.stitch_rail_rgbd_node()
        selected = cloud[np.linspace(0, len(cloud) - 1, min(len(cloud), service.PREVIEW_LIMIT), dtype=int)]
        np.save(directory / 'preview.npy', selected[:, :6], allow_pickle=False)
        job.update(state='completed', point_count=len(cloud), image_width=image.shape[1], image_height=image.shape[0])
    except Exception as exc:
        traceback.print_exc()
        job.update(state='failed', error=str(exc))
    job['finished_at'] = datetime.now().astimezone().isoformat()
    service.write_job(directory, job)


if __name__ == '__main__':
    run(sys.argv[1])
