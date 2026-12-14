"""Full rigid RGB-D registration, NumPy/SciPy; Python 3.6 compatible.

All transforms map column coordinates source -> target: p_target=R*p_source+t.
Camera poses map each camera -> first camera. No robot/encoder poses required.
"""
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation
from scipy.optimize import least_squares
from scipy.sparse import lil_matrix


def transform(points, matrix):
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def inverse(matrix):
    result = np.eye(4)
    result[:3, :3] = matrix[:3, :3].T
    result[:3, 3] = -result[:3, :3] @ matrix[:3, 3]
    return result


def fit_rigid(source, target):
    if len(source) < 3 or source.shape != target.shape:
        raise ValueError('Need at least three paired 3D points')
    a, b = source - source.mean(0), target - target.mean(0)
    u, singular, vt = np.linalg.svd(a.T @ b)
    if singular[1] <= max(singular[0] * 1e-8, 1e-16):
        raise ValueError('Collinear or collapsed RGB-D correspondences')
    correction = np.eye(3)
    correction[-1, -1] = np.linalg.det(vt.T @ u.T)
    matrix = np.eye(4)
    matrix[:3, :3] = vt.T @ correction @ u.T
    matrix[:3, 3] = target.mean(0) - matrix[:3, :3] @ source.mean(0)
    return matrix


def rigid_consensus(source, target, threshold=.003, minimum=12,
                    min_ratio=.25, max_trials=1500):
    if len(source) < minimum or not np.isfinite(source).all() or not np.isfinite(target).all():
        raise ValueError('Too few or nonfinite RGB-D correspondences: %d' % len(source))
    rng = np.random.RandomState(42)
    best = np.zeros(len(source), dtype=bool)
    best_error, limit = np.inf, max_trials
    trial = 0
    while trial < limit:
        trial += 1
        sample = rng.choice(len(source), 3, replace=False)
        try:
            matrix = fit_rigid(source[sample], target[sample])
        except ValueError:
            continue
        residual = np.linalg.norm(transform(source, matrix) - target, axis=1)
        mask = residual < threshold
        error = float(residual[mask].sum())
        if mask.sum() > best.sum() or (mask.sum() == best.sum() and error < best_error):
            best, best_error = mask, error
            probability = float(mask.mean()) ** 3
            if probability >= 1:
                limit = min(limit, max(trial, 30))
            elif probability > 0:
                limit = min(limit, max(30, int(np.ceil(np.log(.001) / np.log1p(-probability)))))
    for _ in range(8):
        if best.sum() < minimum or best.mean() < min_ratio:
            raise ValueError('Insufficient rigid RANSAC support: %d/%d' % (best.sum(), len(best)))
        matrix = fit_rigid(source[best], target[best])
        residual = np.linalg.norm(transform(source, matrix) - target, axis=1)
        mask = residual < threshold
        if np.array_equal(mask, best):
            break
        best = mask
    if best.sum() < minimum or best.mean() < min_ratio:
        raise ValueError('Rigid refinement lost support')
    matrix = fit_rigid(source[best], target[best])
    rmse = float(np.sqrt(np.mean(np.sum((transform(source[best], matrix) - target[best]) ** 2, axis=1))))
    return matrix, best, rmse


def solve_poses(count, edges, anchors=60, max_rmse=.003):
    """Robust bundle of matched 3D anchors, first pose fixed to identity.

    Spatial anchors couple rotation/translation at the observed surface, avoiding
    arbitrary conversion between radians and meters in a pose graph residual.
    """
    poses = [None] * count
    poses[0] = np.eye(4)
    for _ in range(count):
        for e in sorted(edges, key=lambda edge: -edge['inliers']):
            i, j = e['i'], e['j']
            relative = np.asarray(e['matrix'])
            if poses[i] is not None and poses[j] is None:
                poses[j] = poses[i] @ relative
            elif poses[j] is not None and poses[i] is None:
                poses[i] = poses[j] @ inverse(relative)
    missing = [i for i, p in enumerate(poses) if p is None]
    if missing:
        raise ValueError('Frame graph disconnected; unreachable frame indices: %s' % missing)
    initial = np.array(poses)
    blocks, row = [], 0
    for e in edges:
        source, target = e['_source'], e['_target']
        selected = np.linspace(0, len(source) - 1, min(anchors, len(source))).astype(int)
        blocks.append((e['i'], e['j'], source[selected], target[selected]))
    sparsity = lil_matrix((sum(len(b[2]) * 3 for b in blocks), (count - 1) * 6), dtype=int)
    for i, j, source, target in blocks:
        n = len(source) * 3
        for index in (i, j):
            if index:
                sparsity[row:row + n, (index - 1) * 6:index * 6] = 1
        row += n
    def unpack(x):
        result = np.repeat(np.eye(4)[None], count, axis=0)
        values = x.reshape(-1, 6)
        result[1:, :3, :3] = Rotation.from_rotvec(values[:, :3]).as_matrix()
        result[1:, :3, 3] = values[:, 3:]
        return result
    def residual(x):
        current = unpack(x)
        return np.concatenate([(transform(source, current[j]) - transform(target, current[i])).ravel()
                               for i, j, source, target in blocks])
    x0 = np.column_stack((Rotation.from_matrix(initial[1:, :3, :3]).as_rotvec(), initial[1:, :3, 3])).ravel()
    fit = least_squares(residual, x0, jac_sparsity=sparsity.tocsr(), loss='soft_l1',
                        f_scale=.001, x_scale='jac', max_nfev=100, ftol=1e-7)
    if not fit.success or not np.isfinite(fit.x).all():
        raise ValueError('Global rigid optimization failed: ' + str(fit.message))
    poses = unpack(fit.x)
    for e in edges:
        difference = transform(e['_source'], poses[e['j']]) - transform(e['_target'], poses[e['i']])
        e['global_feature_rmse_m'] = float(np.sqrt(np.mean(np.sum(difference ** 2, axis=1))))
        if e['global_feature_rmse_m'] > max_rmse:
            raise ValueError('Inconsistent rigid edge %d<-%d: %.3f mm' %
                             (e['i'], e['j'], e['global_feature_rmse_m'] * 1000))
    return poses, dict(success=bool(fit.success), evaluations=int(fit.nfev),
                       initial_anchor_rmse_m=float(np.sqrt(np.mean(residual(x0) ** 2) * 3)),
                       final_anchor_rmse_m=float(np.sqrt(np.mean(residual(fit.x) ** 2) * 3)))


def rigid_icp(source, target, initial, query_threads, max_translation=.002, max_rotation_deg=1.):
    """Optional bounded point-to-point refinement, anchored to feature initialization."""
    tree = cKDTree(target)
    matrix = initial.copy()
    for gate in (.006, .003, .0015):
        for _ in range(15):
            moved = transform(source, matrix)
            distance, index = tree.query(moved, **query_threads)
            good = distance < gate
            if good.sum() < 100:
                break
            good &= distance <= np.percentile(distance[good], 75)
            try:
                delta = fit_rigid(moved[good], target[index[good]])
            except ValueError:
                break
            proposal = delta @ matrix
            correction = proposal @ inverse(initial)
            angle = np.degrees(np.linalg.norm(Rotation.from_matrix(correction[:3, :3]).as_rotvec()))
            # Bound motion of the observed surface, not only of camera origin.
            surface_shift = np.linalg.norm(transform(source, proposal) - transform(source, initial), axis=1).mean()
            if angle > max_rotation_deg or surface_shift > max_translation:
                break
            matrix = proposal
            if np.linalg.norm(delta[:3, 3]) < 1e-6 and np.linalg.norm(delta[:3, :3] - np.eye(3)) < 1e-5:
                break
    return matrix


def overlap_metrics(source, target, matrix, query_threads, threshold=.003):
    moved = transform(source, matrix)
    ds, _ = cKDTree(target).query(moved, **query_threads)
    dt, _ = cKDTree(moved).query(target, **query_threads)
    good_s, good_t = ds < threshold, dt < threshold
    good = np.r_[ds[good_s], dt[good_t]]
    return dict(source_overlap=float(good_s.mean()), target_overlap=float(good_t.mean()),
                overlap_rmse_m=float(np.sqrt(np.mean(good ** 2))) if len(good) else None)
