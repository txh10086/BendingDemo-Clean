"""Native Mech-Vision 1.8.2 / Python3.6, NumPy + OpenCV + SciPy 1.5.4.

6-DoF RGB-D registration: moving and rotating cameras, static scene.
Function stitch_rail_rgbd_node(), no inputs.
Outputs: Cloud(XYZ-Normal);Image;NumberList;
Cloud=float32 Nx7 [x,y,z,nx,ny,nz,curvature], meters in first camera coordinates.
Image=uint8 BGR XY orthographic preview.
NumberList=[min_x_m,min_y_m,resolution_m,width_px,height_px].
Computation stays in-process. No subprocess or external Python.
Disk PLY: seven float32 fields XYZ/normals/PCA curvature, no RGB.
"""
import csv
import json
from pathlib import Path
import time
import sys
import importlib.util
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import cv2
try:
    import scipy
    from scipy.spatial import cKDTree
except ImportError as error:
    raise ImportError('Install scipy==1.5.4 into Mech-Vision/python before loading this script: ' + str(error))
from scipy.spatial.transform import Rotation
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
# Load the neighboring helper by exact path; Mech-Vision's cwd may be different.
# Reload on each script load so 'reload required files' also picks up the helper.
_rigid_spec = importlib.util.spec_from_file_location('_mech_rigid_rgbd',
    str(Path(__file__).resolve().with_name('rigid_rgbd_registration.py')))
rigid = importlib.util.module_from_spec(_rigid_spec)
_rigid_spec.loader.exec_module(rigid)


DATA_DIR = r"D:\Desktop\点云拼接\MechImage\DN50_16\2026-11-19"
COLOR_SUBDIR = "NEM12251A413C008-color"
DEPTH_SUBDIR = "NEM12251A413C008-depth"
INTRINSICS_FILE = r"D:\Desktop\点云拼接\MechImage\DN50_16\2026-11-19\NEM12251A413C008\intri_param.json"
OUTPUT_DIR = r"D:\Desktop\点云拼接\scripts\DN50_16\rail_result"
MIN_DEPTH_M, MAX_DEPTH_M = 0.45, 1.50
DEPTH_SCALE = 0.001
VOXEL_MM = 0.3
REGISTRATION_VOXEL_MM = 1.5
# Fusion-only cleanup: registration still uses the original RGB-D observations.
# Zero EDGE_JUMP / MIN_SUPPORT / MIN_NEIGHBORS / MIN_POINTS disables that
# respective filter. Depth edges are rejected, never interpolated.
DEPTH_EDGE_JUMP_MM = 10.0
DEPTH_SUPPORT_MM = 5.0
DEPTH_MIN_SUPPORT = 2  # Other pixels in the 8-connected image neighborhood.
OUTLIER_RADIUS_MM = 2.0
OUTLIER_MIN_NEIGHBORS = 8  # Other points, excluding the query itself.
COMPONENT_VOXEL_MM = 2.0
COMPONENT_MIN_POINTS = 500  # Keep every component above this size.
# Medium-size dense fragments also fail unless near a substantial surface.
# Set ANCHOR_POINTS=0 to revert to size-only component filtering.
COMPONENT_ANCHOR_POINTS = 20000
COMPONENT_ATTACH_MM = 5.0
# A viewer profile can enable attachment without applying a dataset-specific ROI.
COMPONENT_ATTACH_WITHOUT_ROI = False
# Optional local KNN density test; dense disconnected islands still need components.
STATISTICAL_NEIGHBORS = 0
STATISTICAL_STD_RATIO = 2.0
# Robust local tangent-plane projection. No mesh/fill or tangential averaging.
SMOOTH_ITERATIONS = 2
SMOOTH_RADIUS_MM = 2.5
SMOOTH_MAX_NN = 80
SMOOTH_MIN_NN = 15
SMOOTH_MAX_STEP_MM = 0.35
SMOOTH_MAX_TOTAL_MM = 0.60
SMOOTH_MAX_SURFACE_VARIATION = 0.045
SMOOTH_MIN_TANGENT_RATIO = 0.15
# Dataset-specific central valve ROI, in FIRST camera XYZ millimeters.
# Set BOTH to None to retain the full scene. Recheck for a new acquisition.
# Bind all fixed ROI/exclusion volumes AND aggressive fragment attachment to
# this exact acquisition. Changing DATA_DIR must not silently crop a new scene.
# To configure another acquisition, update this path together with its bounds.
ROI_DATA_DIR = r"D:\Desktop\点云拼接\MechImage\DN50-16\data\2026-12-01"
ROI_MIN_MM = [-290.0, -215.0, 760.0]
ROI_MAX_MM = [180.0, 300.0, 1080.0]
# Explicit background support volumes for THIS acquisition. Applied only when
# ROI is enabled. Cylinders are infinite axes; the outer ROI bounds their reach.
# (name, axis point XYZ mm, direction XYZ, radius mm)
ROI_EXCLUDE_CYLINDERS_MM = [
    ('right_support', [91.1, 0.0, 1063.0], [-0.015, 1.0, 0.198], 23.0),
    ('rear_support', [-90.0, 0.0, 1133.0], [-0.02, 1.0, 0.20], 25.0),
]
# (name, minimum XYZ mm, maximum XYZ mm)
ROI_EXCLUDE_BOXES_MM = [
    ('bottom_crossbar', [-290.0, 140.0, 1040.0], [180.0, 300.0, 1200.0]),
    ('left_background', [-290.0, -215.0, 760.0], [-245.0, -125.0, 1080.0]),
]
NORMAL_RADIUS_MM = 3.0
NORMAL_MAX_NN = 30
NORMAL_BATCH_SIZE = 16384
# HQ rendering closes only one-pixel raster gaps before inverse RGB sampling.
PREVIEW_RESOLUTION_MM = 0.25
PREVIEW_RAW_TEXTURE = True
PREVIEW_SURFACE_TOLERANCE_MM = 1.0
PREVIEW_HIGH_QUALITY = True
PREVIEW_VISIBILITY_MM = 2.0
PREVIEW_CLOSE_GAP_MM = 0.35
PAIR_WINDOW = 2
SIFT_MAX_FEATURES = 4000
MIN_INLIERS = 12
MATCH_RATIO = 0.75
RANSAC_MM = 3.0
MIN_OVERLAP = 0.20
RANSAC_MAX_TRIALS = 1500
MIN_INLIER_RATIO = 0.25
GLOBAL_ANCHORS_PER_PAIR = 60
GLOBAL_MAX_RMSE_MM = 3.0
# Feature-based full rigid registration + global graph is the default.
# Optional trimmed 6-DoF ICP is bounded and checked against RGB-D inliers.
USE_RIGID_ICP = False
ICP_LIMIT_MM = 2.0
ICP_LIMIT_DEG = 1.0
SEARCH_THREADS = 4
NORMAL_THREADS = 4
_QUERY_THREAD_KEY = 'n_jobs' if tuple(int(x) for x in scipy.__version__.split('.')[:2]) < (1, 6) else 'workers'


def _read_image(path, flag):
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), flag)
    if image is None:
        raise ValueError("Cannot decode image: " + str(path))
    return image


def _write_png(path, image):
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("Cannot encode PNG: " + str(path))
    # Python's Unicode file handling avoids NumPy tofile's Windows filename
    # edge cases. Replace only after the full PNG has been written.
    temporary = Path(str(path) + '.tmp')
    temporary.write_bytes(encoded.tobytes())
    temporary.replace(path)


def read_depth(path):
    # OpenCV already returns BGRA, i.e. this dataset's little-endian float32
    # byte order. Do not swap R/B again as in the old Pillow reader.
    a = _read_image(path, cv2.IMREAD_UNCHANGED)
    if a.ndim == 2 and (a.dtype == np.uint16 or a.dtype.kind == 'f'):
        return a.astype(np.float64) * DEPTH_SCALE
    if a.dtype != np.uint8 or a.ndim != 3 or a.shape[2] != 4:
        raise ValueError("Expected uint16 depth or packed BGRA float32 depth PNG: " + str(path))
    return np.ascontiguousarray(a).view("<f4").reshape(a.shape[:2]).astype(np.float64) * DEPTH_SCALE


def _validate_parameters():
    values = [MIN_DEPTH_M, MAX_DEPTH_M, DEPTH_SCALE, VOXEL_MM, REGISTRATION_VOXEL_MM,
              NORMAL_RADIUS_MM, PREVIEW_RESOLUTION_MM, PREVIEW_SURFACE_TOLERANCE_MM, MATCH_RATIO, RANSAC_MM,
              MIN_OVERLAP, ICP_LIMIT_MM, ICP_LIMIT_DEG, MIN_INLIER_RATIO, GLOBAL_MAX_RMSE_MM]
    values += [DEPTH_EDGE_JUMP_MM, DEPTH_SUPPORT_MM, DEPTH_MIN_SUPPORT,
               OUTLIER_RADIUS_MM, OUTLIER_MIN_NEIGHBORS, COMPONENT_VOXEL_MM, COMPONENT_MIN_POINTS,
               COMPONENT_ANCHOR_POINTS, COMPONENT_ATTACH_MM, SMOOTH_ITERATIONS, SMOOTH_RADIUS_MM,
               SMOOTH_MAX_NN, SMOOTH_MIN_NN, SMOOTH_MAX_STEP_MM, SMOOTH_MAX_TOTAL_MM,
               SMOOTH_MAX_SURFACE_VARIATION, SMOOTH_MIN_TANGENT_RATIO]
    values += [PREVIEW_VISIBILITY_MM, PREVIEW_CLOSE_GAP_MM]
    if (not np.isfinite(values).all() or MIN_DEPTH_M <= 0 or MAX_DEPTH_M <= MIN_DEPTH_M
            or DEPTH_SCALE <= 0 or VOXEL_MM < 0 or REGISTRATION_VOXEL_MM <= 0
            or NORMAL_RADIUS_MM <= 0 or PREVIEW_RESOLUTION_MM <= 0 or PREVIEW_SURFACE_TOLERANCE_MM <= 0
            or not 0 < MATCH_RATIO < 1 or RANSAC_MM <= 0
            or not 0 < MIN_OVERLAP < 1 or ICP_LIMIT_MM < 0 or ICP_LIMIT_DEG <= 0
            or not 0 < MIN_INLIER_RATIO <= 1 or RANSAC_MAX_TRIALS < 1
            or GLOBAL_ANCHORS_PER_PAIR < 6 or GLOBAL_MAX_RMSE_MM <= 0
            or NORMAL_MAX_NN < 3 or NORMAL_BATCH_SIZE < 1 or MIN_INLIERS < 6 or PAIR_WINDOW < 1
            or SEARCH_THREADS < 1 or NORMAL_THREADS < 1):
        raise ValueError("Invalid native stitch parameter")
    if (min(DEPTH_EDGE_JUMP_MM, DEPTH_SUPPORT_MM, OUTLIER_RADIUS_MM, COMPONENT_MIN_POINTS) < 0
            or not 0 <= DEPTH_MIN_SUPPORT <= 8 or int(DEPTH_MIN_SUPPORT) != DEPTH_MIN_SUPPORT
            or OUTLIER_MIN_NEIGHBORS < 0 or int(OUTLIER_MIN_NEIGHBORS) != OUTLIER_MIN_NEIGHBORS
            or COMPONENT_VOXEL_MM <= 0 or int(COMPONENT_MIN_POINTS) != COMPONENT_MIN_POINTS):
        raise ValueError('Invalid denoise parameter')
    if (COMPONENT_ANCHOR_POINTS < 0 or int(COMPONENT_ANCHOR_POINTS) != COMPONENT_ANCHOR_POINTS
            or COMPONENT_ATTACH_MM <= 0 or SMOOTH_ITERATIONS < 0 or int(SMOOTH_ITERATIONS) != SMOOTH_ITERATIONS
            or not 3 <= SMOOTH_MIN_NN <= SMOOTH_MAX_NN
            or int(SMOOTH_MIN_NN) != SMOOTH_MIN_NN or int(SMOOTH_MAX_NN) != SMOOTH_MAX_NN
            or min(SMOOTH_RADIUS_MM, SMOOTH_MAX_STEP_MM, SMOOTH_MAX_TOTAL_MM) <= 0
            or not 0 < SMOOTH_MAX_SURFACE_VARIATION < 1. / 3
            or not 0 < SMOOTH_MIN_TANGENT_RATIO < 1):
        raise ValueError('Invalid component attachment / surface smoothing parameter')
    if PREVIEW_VISIBILITY_MM <= 0 or PREVIEW_CLOSE_GAP_MM < 0:
        raise ValueError('Invalid high quality preview parameter')
    if (not np.isfinite([STATISTICAL_NEIGHBORS, STATISTICAL_STD_RATIO]).all()
            or STATISTICAL_NEIGHBORS < 0 or int(STATISTICAL_NEIGHBORS) != STATISTICAL_NEIGHBORS
            or STATISTICAL_STD_RATIO <= 0):
        raise ValueError('Invalid statistical outlier parameter')
    if (ROI_MIN_MM is None) != (ROI_MAX_MM is None):
        raise ValueError('Set both ROI bounds, or set both to None')
    if ROI_MIN_MM is not None:
        bounds = np.asarray([ROI_MIN_MM, ROI_MAX_MM], dtype=float)
        if bounds.shape != (2, 3) or not np.isfinite(bounds).all() or np.any(bounds[0] >= bounds[1]):
            raise ValueError('ROI must have finite increasing XYZ bounds in millimeters')
    for name, low, high in ROI_EXCLUDE_BOXES_MM:
        bounds = np.asarray([low, high], dtype=float)
        if bounds.shape != (2, 3) or not np.isfinite(bounds).all() or np.any(bounds[0] >= bounds[1]):
            raise ValueError('Invalid ROI exclusion box: ' + name)
    for name, origin, direction, radius in ROI_EXCLUDE_CYLINDERS_MM:
        vectors = np.asarray([origin, direction], dtype=float)
        if (vectors.shape != (2, 3) or not np.isfinite(vectors).all()
                or np.linalg.norm(vectors[1]) <= 0 or not np.isfinite(radius) or radius <= 0):
            raise ValueError('Invalid ROI exclusion cylinder: ' + name)


def _load_intrinsics():
    with open(INTRINSICS_FILE, "r", encoding="utf-8-sig") as stream:
        params = json.load(stream)
    intrinsic = np.asarray(params["intrinsic_3d_camera"]["intrinsic"], dtype=float)
    if intrinsic.shape != (4,) or not np.isfinite(intrinsic).all() or np.any(intrinsic[:2] <= 0):
        raise ValueError("Invalid fx,fy,cx,cy")
    for kind in ("intrinsic_2d_camera", "intrinsic_3d_camera"):
        if not np.allclose(params[kind].get("dist_coefficients", [0]), 0):
            raise ValueError("Images must be rectified (zero distortion)")
    if (not np.allclose(params["intrinsic_2d_camera"]["intrinsic"], intrinsic)
            or not np.allclose(params.get("intrinsic_cam3d_in_cam2d", [0, 0, 0, 1, 0, 0, 0]), [0, 0, 0, 1, 0, 0, 0])):
        raise ValueError("RGB and depth must already be pixel-aligned")
    return intrinsic


def _project(uv, z, intrinsic):
    fx, fy, cx, cy = intrinsic
    return np.column_stack(((uv[:, 0] - cx) * z / fx, (uv[:, 1] - cy) * z / fy, z))


def _features(color, depth, intrinsic, detector):
    keypoints, descriptors = detector.detectAndCompute(cv2.cvtColor(color, cv2.COLOR_BGR2GRAY), None)
    xyz, selected = [], []
    if descriptors is None:
        raise ValueError("No SIFT image features found")
    h, w = depth.shape
    for k, point in enumerate(keypoints):
        u, v = point.pt
        x, y = int(round(u)), int(round(v))
        if not (2 <= x < w - 2 and 2 <= y < h - 2):
            continue
        patch = depth[y - 2:y + 3, x - 2:x + 3]
        good = patch[np.isfinite(patch) & (patch >= MIN_DEPTH_M) & (patch <= MAX_DEPTH_M)]
        if len(good) < 15 or np.percentile(good, 90) - np.percentile(good, 10) > .004:
            continue
        xyz.append(_project(np.array([[u, v]]), np.array([np.median(good)]), intrinsic)[0])
        selected.append(k)
    if len(xyz) < MIN_INLIERS:
        raise ValueError("Not enough image features with valid depth")
    return np.asarray(xyz), descriptors[selected].copy()


def _depth_fusion_mask(depth):
    """Reject depth jumps and unsupported pixels; retain valid thin silhouettes.

    Invalid/missing neighbors do not count as jumps. No erosion around holes,
    no depth smoothing, and no changes to the measured XYZ coordinates.
    """
    valid = np.isfinite(depth) & (depth >= MIN_DEPTH_M) & (depth <= MAX_DEPTH_M)
    support = np.zeros(depth.shape, dtype=np.uint8)
    edge = np.zeros(depth.shape, dtype=bool)
    h, w = depth.shape
    for dy, dx in ((0, 1), (1, -1), (1, 0), (1, 1)):
        a = (slice(0, h - dy), slice(max(0, -dx), min(w, w - dx)))
        b = (slice(dy, h), slice(max(0, dx), min(w, w + dx)))
        paired = valid[a] & valid[b]
        # Subtraction only on finite valid pairs, including NaN/Inf inputs.
        difference = np.zeros(depth[a].shape, dtype=float)
        np.subtract(depth[a], depth[b], out=difference, where=paired)
        np.abs(difference, out=difference)
        close = paired & (difference <= DEPTH_SUPPORT_MM / 1000.)
        support[a] += close
        support[b] += close
        if DEPTH_EDGE_JUMP_MM > 0:
            jump = paired & (difference > DEPTH_EDGE_JUMP_MM / 1000.)
            edge[a] |= jump
            edge[b] |= jump
    good = valid & ~edge & (support >= DEPTH_MIN_SUPPORT)
    return good, dict(valid_pixels=int(valid.sum()), edge_pixels=int((valid & edge).sum()),
                      unsupported_pixels=int((valid & ~edge & (support < DEPTH_MIN_SUPPORT)).sum()),
                      kept_pixels=int(good.sum()))


def _frame_points(color, depth, intrinsic, stride=1, mask=None):
    y, x = np.mgrid[0:depth.shape[0]:stride, 0:depth.shape[1]:stride]
    z = depth[::stride, ::stride]
    good = np.isfinite(z) & (z >= MIN_DEPTH_M) & (z <= MAX_DEPTH_M)
    if mask is not None:
        good &= mask[::stride, ::stride]
    return (_project(np.column_stack((x[good], y[good])), z[good], intrinsic), color[::stride, ::stride][good].copy())


def voxel_reduce(points, colors=None, voxel_m=.0003):
    """Origin-aligned centroid voxels, float64 centroid calculations."""
    if voxel_m <= 0 or not len(points):
        return points, colors
    key = np.floor(points / voxel_m).astype(np.int64)
    low, high = key.min(axis=0), key.max(axis=0)
    spans = [int(high[a]) - int(low[a]) + 1 for a in range(3)]
    # Mixed-radix keys preserve the original lexicographic voxel order.
    # Python ints check the full product before any int64 multiplication.
    if spans[0] * spans[1] * spans[2] <= np.iinfo(np.int64).max:
        packed = ((key[:, 0] - low[0]) * (spans[1] * spans[2])
                  + (key[:, 1] - low[1]) * spans[2] + key[:, 2] - low[2])
        _, inverse = np.unique(packed, return_inverse=True)
    else:
        _, inverse = np.unique(key, axis=0, return_inverse=True)
    del key
    count = np.bincount(inverse)
    size = len(count)
    xyz = np.empty((size, 3), dtype=np.float64)
    for axis in range(3):
        xyz[:, axis] = np.bincount(inverse, weights=points[:, axis], minlength=size) / count
    bgr = None
    if colors is not None:
        bgr = np.empty((size, 3), dtype=np.uint8)
        for axis in range(3):
            bgr[:, axis] = np.rint(np.bincount(inverse, weights=colors[:, axis], minlength=size) / count).astype(np.uint8)
    return xyz, bgr


def _radius_inlier_mask(points, radius_m, minimum):
    """Bounded, batched exact KNN; minimum excludes the query itself."""
    keep = np.ones(len(points), dtype=bool)
    if radius_m <= 0 or minimum <= 0:
        return keep
    if len(points) <= minimum:
        return np.zeros(len(points), dtype=bool)
    tree = cKDTree(points)
    for start in range(0, len(points), NORMAL_BATCH_SIZE):
        stop = min(start + NORMAL_BATCH_SIZE, len(points))
        distance, _ = tree.query(points[start:stop], k=minimum + 1,
                                 distance_upper_bound=radius_m, **{_QUERY_THREAD_KEY: SEARCH_THREADS})
        keep[start:stop] = np.isfinite(distance[:, -1])
    return keep


def _statistical_inlier_mask(points, neighbors, std_ratio):
    if neighbors <= 0 or len(points) <= 3:
        return np.ones(len(points), dtype=bool), dict(enabled=False)
    k = min(neighbors + 1, len(points))
    tree = cKDTree(points)
    mean_distance = np.empty(len(points), dtype=np.float64)
    for start in range(0, len(points), NORMAL_BATCH_SIZE):
        stop = min(start + NORMAL_BATCH_SIZE, len(points))
        distance, _ = tree.query(points[start:stop], k=k, **{_QUERY_THREAD_KEY: SEARCH_THREADS})
        mean_distance[start:stop] = distance[:, 1:].mean(axis=1)
    threshold = float(mean_distance.mean() + std_ratio * mean_distance.std())
    return mean_distance <= threshold, dict(enabled=True, neighbors=k - 1,
        std_ratio=float(std_ratio), threshold_mm=threshold * 1000.)


def _component_mask(points, voxel_m, minimum, anchor_minimum=0, attach_distance=0.):
    """Sparse 26-connected occupied voxels; keep all sufficiently large parts.

    Voxel connectivity is approximate (not an exact Euclidean distance test).
    Component size counts original points, not occupied voxels. Sparse storage
    avoids allocating a full XYZ volume or Python lists of neighbors per point.
    """
    if minimum <= 0 or not len(points):
        return np.ones(len(points), dtype=bool), dict(enabled=False)
    key = np.floor(points / voxel_m).astype(np.int64)
    key -= key.min(axis=0)
    spans = [int(v) + 1 for v in key.max(axis=0)]
    if spans[0] * spans[1] * spans[2] > np.iinfo(np.int64).max:
        raise ValueError('Component voxel coordinate range exceeds int64')
    packed = (key[:, 0] * spans[1] + key[:, 1]) * spans[2] + key[:, 2]
    occupied, first, inverse, weights = np.unique(packed, return_index=True,
                                                 return_inverse=True, return_counts=True)
    cells = key[first]
    del key, packed
    rows, columns = [], []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if (dx, dy, dz) <= (0, 0, 0):
                    continue
                neighbor = cells + [dx, dy, dz]
                inside = np.all((neighbor >= 0) & (neighbor < spans), axis=1)
                source = np.flatnonzero(inside)
                neighbor = neighbor[inside]
                target_key = (neighbor[:, 0] * spans[1] + neighbor[:, 1]) * spans[2] + neighbor[:, 2]
                target = np.searchsorted(occupied, target_key)
                found = target < len(occupied)
                found[found] &= occupied[target[found]] == target_key[found]
                rows.append(source[found])
                columns.append(target[found])
    row, column = np.concatenate(rows), np.concatenate(columns)
    graph = coo_matrix((np.ones(len(row), dtype=np.uint8), (row, column)),
                       shape=(len(occupied), len(occupied))).tocsr()
    count, labels = connected_components(graph, directed=False)
    sizes = np.bincount(labels, weights=weights).astype(np.int64)
    accepted = sizes >= minimum
    point_labels = labels[inverse]
    attachment_removed = 0
    if anchor_minimum > 0:
        anchors = sizes >= max(minimum, anchor_minimum)
        if not anchors.any():
            # Do not silently select one component when no substantial surface
            # exists: scale/configuration may be wrong for this acquisition.
            raise ValueError('No component reaches COMPONENT_ANCHOR_POINTS; lower the threshold or disable attachment')
        small = np.flatnonzero(accepted[point_labels] & ~anchors[point_labels])
        nearest = np.full(count, np.inf)
        if len(small):
            tree = cKDTree(points[anchors[point_labels]])
            for start in range(0, len(small), NORMAL_BATCH_SIZE):
                selection = small[start:start + NORMAL_BATCH_SIZE]
                distance, _ = tree.query(points[selection], k=1, **{_QUERY_THREAD_KEY: SEARCH_THREADS})
                np.minimum.at(nearest, point_labels[selection], distance)
        detached = accepted & ~anchors & (nearest > attach_distance)
        attachment_removed = int(sizes[detached].sum())
        accepted[detached] = False
    return accepted[labels[inverse]], dict(enabled=True, voxel_mm=voxel_m * 1000,
        connectivity=26, minimum_points=minimum, components=int(count),
        kept_components=int(accepted.sum()), removed_components=int((~accepted).sum()),
        anchor_minimum_points=anchor_minimum, attach_distance_mm=attach_distance * 1000,
        detached_fragment_points=attachment_removed,
        largest_component_points=sorted(sizes.tolist(), reverse=True)[:10])


def _roi_enabled():
    return (ROI_MIN_MM is not None and ROI_MAX_MM is not None
            and (ROI_DATA_DIR is None or Path(DATA_DIR).resolve() == Path(ROI_DATA_DIR).resolve()))


def _roi_mask(points):
    keep = np.ones(len(points), dtype=bool)
    if not _roi_enabled():
        return keep
    keep &= np.all((points >= np.asarray(ROI_MIN_MM) / 1000.) &
                   (points <= np.asarray(ROI_MAX_MM) / 1000.), axis=1)
    for _, low, high in ROI_EXCLUDE_BOXES_MM:
        keep &= ~np.all((points >= np.asarray(low) / 1000.) &
                        (points <= np.asarray(high) / 1000.), axis=1)
    for _, origin, direction, radius in ROI_EXCLUDE_CYLINDERS_MM:
        selected = np.flatnonzero(keep)
        delta = points[selected] - np.asarray(origin) / 1000.
        axis = np.asarray(direction, dtype=float)
        axis /= np.linalg.norm(axis)
        along = delta @ axis
        perpendicular = delta - along[:, None] * axis
        keep[selected] &= np.einsum('ij,ij->i', perpendicular, perpendicular) > (radius / 1000.) ** 2
    return keep


def _clean_fused_points(points, colors, log):
    roi_enabled = _roi_enabled()
    attachment_enabled = roi_enabled or COMPONENT_ATTACH_WITHOUT_ROI
    report = dict(input_points=len(points), roi_min_mm=ROI_MIN_MM if roi_enabled else None,
                  roi_max_mm=ROI_MAX_MM if roi_enabled else None,
                  configured_roi_data_dir=ROI_DATA_DIR)
    if not roi_enabled:
        log('Fixed acquisition ROI / support exclusions disabled; retaining full scene bounds')
    # Filters are sequential: density and component sizes use the cropped cloud.
    for name in ('roi', 'radius', 'statistical', 'components'):
        if name == 'roi':
            keep = _roi_mask(points)
            detail = dict(enabled=roi_enabled,
                          exclusion_boxes_mm=ROI_EXCLUDE_BOXES_MM if roi_enabled else [],
                          exclusion_cylinders_mm=ROI_EXCLUDE_CYLINDERS_MM if roi_enabled else [])
        elif name == 'radius':
            keep = _radius_inlier_mask(points, OUTLIER_RADIUS_MM / 1000., OUTLIER_MIN_NEIGHBORS)
            detail = dict(radius_mm=OUTLIER_RADIUS_MM, minimum_other_neighbors=OUTLIER_MIN_NEIGHBORS)
        elif name == 'statistical':
            keep, detail = _statistical_inlier_mask(points, STATISTICAL_NEIGHBORS, STATISTICAL_STD_RATIO)
        else:
            keep, detail = _component_mask(points, COMPONENT_VOXEL_MM / 1000., COMPONENT_MIN_POINTS,
                                          COMPONENT_ANCHOR_POINTS if attachment_enabled else 0, COMPONENT_ATTACH_MM / 1000.)
        detail.update(input_points=len(points), removed_points=int((~keep).sum()), kept_points=int(keep.sum()))
        report[name] = detail
        log('Cleanup %s: %d -> %d points (removed %d)' %
            (name, len(points), detail['kept_points'], detail['removed_points']))
        points, colors = points[keep], colors[keep]
        if len(points) < 3:
            raise ValueError('Cleanup %s leaves fewer than 3 points; check ROI/denoise thresholds' % name)
    report['output_points'] = len(points)
    return points, colors, report


def _smooth_batch(points, start, stop, tree):
    """Robust weighted local plane; move only along its normal.

    Two covariance fits suppress distant surface samples. Nonplanar, linear,
    poorly supported and strongly one-sided neighborhoods remain untouched.
    All queries use the same frozen input, so batches cannot affect each other.
    """
    query = points[start:stop]
    radius = SMOOTH_RADIUS_MM / 1000.
    k = min(SMOOTH_MAX_NN, len(points))
    distance, index = tree.query(query, k=k, distance_upper_bound=radius, **{_QUERY_THREAD_KEY: 1})
    valid = np.isfinite(distance)
    index = np.minimum(index, len(points) - 1)
    neighbor = points[index] - query[:, None, :]
    weights = np.exp(-2. * (distance / radius) ** 2)

    def plane(weight):
        mass = np.maximum(weight.sum(axis=1), 1e-30)
        mean = (neighbor * weight[:, :, None]).sum(axis=1) / mass[:, None]
        centered = (neighbor - mean[:, None, :]) * np.sqrt(weight[:, :, None])
        covariance = np.matmul(centered.transpose(0, 2, 1), centered) / mass[:, None, None]
        eigenvalues, vectors = np.linalg.eigh(covariance)
        return mean, np.maximum(eigenvalues, 0), vectors[:, :, 0]

    mean, eigenvalues, normal = plane(weights)
    signed = np.einsum('bni,bi->bn', neighbor - mean[:, None, :], normal)
    residual = np.where(valid, np.abs(signed), np.nan)
    # Every row contains at least its own point; the median is always defined.
    scale = np.maximum(np.nanmedian(residual, axis=1) * 1.4826, .00008)
    ratio = signed / (4.685 * scale[:, None])
    robust = np.maximum(0., 1. - ratio ** 2) ** 2
    robust[np.abs(ratio) >= 1.] = 0.
    weights *= robust
    mean, eigenvalues, normal = plane(weights)
    total = eigenvalues.sum(axis=1)
    variation = eigenvalues[:, 0] / np.maximum(total, 1e-30)
    tangent_ratio = eigenvalues[:, 1] / np.maximum(eigenvalues[:, 2], 1e-30)
    offset = np.einsum('bi,bi->b', mean, normal)
    tangent_centroid = mean - offset[:, None] * normal
    supported = ((valid.sum(axis=1) >= SMOOTH_MIN_NN)
                 & ((weights > .01).sum(axis=1) >= SMOOTH_MIN_NN)
                 & (total > 0) & (variation < SMOOTH_MAX_SURFACE_VARIATION)
                 & (tangent_ratio > SMOOTH_MIN_TANGENT_RATIO)
                 & (np.linalg.norm(tangent_centroid, axis=1) < radius * .35))
    step = np.clip(offset, -SMOOTH_MAX_STEP_MM / 1000., SMOOTH_MAX_STEP_MM / 1000.)
    step[~supported] = 0.
    return query + step[:, None] * normal, int(supported.sum())


def smooth_surfaces(points, log=None):
    """Bounded robust tangent-plane smoothing, with audit of actual XYZ moves."""
    original = np.asarray(points, dtype=np.float64)
    current = original.copy()
    report = dict(enabled=SMOOTH_ITERATIONS > 0, method='robust_weighted_local_tangent_plane',
                  iterations=SMOOTH_ITERATIONS, radius_mm=SMOOTH_RADIUS_MM, max_nn=SMOOTH_MAX_NN,
                  min_nn=SMOOTH_MIN_NN, max_step_mm=SMOOTH_MAX_STEP_MM, max_total_mm=SMOOTH_MAX_TOTAL_MM,
                  max_surface_variation=SMOOTH_MAX_SURFACE_VARIATION,
                  min_tangent_ratio=SMOOTH_MIN_TANGENT_RATIO, passes=[])
    if len(points) < SMOOTH_MIN_NN or SMOOTH_ITERATIONS == 0:
        report.update(moved_points=0, rms_displacement_mm=0., max_displacement_mm=0.)
        return current, report
    started = time.perf_counter()
    for iteration in range(SMOOTH_ITERATIONS):
        tree = cKDTree(current)
        output = np.empty_like(current)
        supported = 0
        with ThreadPoolExecutor(max_workers=NORMAL_THREADS) as pool:
            pending = deque()
            starts = iter(range(0, len(current), NORMAL_BATCH_SIZE))
            def enqueue():
                start = next(starts, None)
                if start is not None:
                    stop = min(start + NORMAL_BATCH_SIZE, len(current))
                    pending.append((start, stop, pool.submit(_smooth_batch, current, start, stop, tree)))
            for _ in range(NORMAL_THREADS):
                enqueue()
            last_message = time.perf_counter()
            while pending:
                start, stop, future = pending.popleft()
                output[start:stop], number = future.result()
                supported += number
                enqueue()
                if log is not None and time.perf_counter() - last_message > 10:
                    log('Surface smoothing %d/%d: %d/%d points' %
                        (iteration + 1, SMOOTH_ITERATIONS, stop, len(current)))
                    last_message = time.perf_counter()
        delta = output - original
        displacement = np.linalg.norm(delta, axis=1)
        limit = SMOOTH_MAX_TOTAL_MM / 1000.
        factor = np.minimum(1., limit / np.maximum(displacement, 1e-30))
        output = original + delta * factor[:, None]
        step_mm = np.linalg.norm(output - current, axis=1) * 1000
        report['passes'].append(dict(pass_index=iteration + 1, supported_points=supported,
            rms_step_mm=float(np.sqrt(np.mean(step_mm ** 2))), max_step_mm=float(step_mm.max())))
        current = output
        if log is not None:
            log('Surface smoothing %d/%d: %d supported points; RMS step %.4f mm; elapsed %.1fs' %
                (iteration + 1, SMOOTH_ITERATIONS, supported, report['passes'][-1]['rms_step_mm'],
                 time.perf_counter() - started))
    displacement = np.linalg.norm(current - original, axis=1) * 1000
    report.update(moved_points=int((displacement > 1e-6).sum()),
                  rms_displacement_mm=float(np.sqrt(np.mean(displacement ** 2))),
                  max_displacement_mm=float(displacement.max()),
                  p95_displacement_mm=float(np.percentile(displacement, 95)))
    report['local_plane_noise'] = _surface_noise_comparison(original, current)
    return current, report


def _surface_noise_comparison(before, after):
    """Local plane RMS on identical sample points and frozen neighborhoods.

    This measures local roughness, including real curvature; it is not distance
    to a calibrated reference and must not be reported as absolute accuracy.
    """
    selected = np.linspace(0, len(before) - 1, min(len(before), 12000)).astype(np.int64)
    radius = SMOOTH_RADIUS_MM / 1000.
    distance, neighbors = cKDTree(before).query(before[selected], k=min(SMOOTH_MAX_NN, len(before)),
        distance_upper_bound=radius, **{_QUERY_THREAD_KEY: SEARCH_THREADS})
    valid = np.isfinite(distance)
    neighbors = np.minimum(neighbors, len(before) - 1)
    weights = np.exp(-2. * (distance / radius) ** 2)
    mass = np.maximum(weights.sum(axis=1), 1e-30)
    spectra = []
    for cloud in (before, after):
        delta = cloud[neighbors] - cloud[selected, None, :]
        mean = (delta * weights[:, :, None]).sum(axis=1) / mass[:, None]
        centered = (delta - mean[:, None, :]) * np.sqrt(weights[:, :, None])
        covariance = np.matmul(centered.transpose(0, 2, 1), centered) / mass[:, None, None]
        spectra.append(np.maximum(np.linalg.eigvalsh(covariance), 0))
    old, new = spectra
    supported = ((valid.sum(axis=1) >= SMOOTH_MIN_NN)
                 & (old[:, 0] / np.maximum(old.sum(axis=1), 1e-30) < SMOOTH_MAX_SURFACE_VARIATION)
                 & (old[:, 1] > old[:, 2] * SMOOTH_MIN_TANGENT_RATIO) & (old[:, 2] > 0))
    result = dict(sampled_points=len(selected), compared_neighborhoods=int(supported.sum()),
                  method='Weighted plane RMS, same samples/neighbors/weights selected before smoothing; includes curvature')
    if supported.any():
        a, b = np.sqrt(old[supported, 0]) * 1000, np.sqrt(new[supported, 0]) * 1000
        result.update(before_median_mm=float(np.median(a)), after_median_mm=float(np.median(b)),
                      before_p90_mm=float(np.percentile(a, 90)), after_p90_mm=float(np.percentile(b, 90)))
    return result


def _match(source, target):
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    forward, reverse = matcher.knnMatch(source, target, k=2), matcher.knnMatch(target, source, k=2)
    backward = {a.queryIdx: a.trainIdx for pair in reverse if len(pair) == 2
                for a, b in [pair] if a.distance < MATCH_RATIO * b.distance}
    matches = []
    for pair in forward:
        if len(pair) == 2:
            a, b = pair
            if a.distance < MATCH_RATIO * b.distance and backward.get(a.trainIdx) == a.queryIdx:
                matches.append((a.queryIdx, a.trainIdx))
    return np.asarray(matches, dtype=int).reshape(-1, 2)


def _frame_components(count, edges):
    """Connected components, including cameras with no accepted edges."""
    neighbors = [[] for _ in range(count)]
    for edge in edges:
        neighbors[edge['i']].append(edge['j'])
        neighbors[edge['j']].append(edge['i'])
    labels = [-1] * count
    groups = []
    for start in range(count):
        if labels[start] >= 0:
            continue
        labels[start] = len(groups)
        pending, group = deque([start]), []
        while pending:
            current = pending.popleft()
            group.append(current)
            for neighbor in neighbors[current]:
                if labels[neighbor] < 0:
                    labels[neighbor] = labels[start]
                    pending.append(neighbor)
        groups.append(sorted(group))
    return labels, groups


def _register_pair(i, j, features, registration):
    """Use identical geometric acceptance checks for local and recovery pairs."""
    pairs = _match(features[j][1], features[i][1])
    source, target = features[j][0][pairs[:, 0]], features[i][0][pairs[:, 1]]
    matrix, mask, rmse = rigid.rigid_consensus(source, target, RANSAC_MM / 1000,
        MIN_INLIERS, MIN_INLIER_RATIO, RANSAC_MAX_TRIALS)
    metrics = rigid.overlap_metrics(registration[j], registration[i], matrix,
        {_QUERY_THREAD_KEY: SEARCH_THREADS})
    if min(metrics['source_overlap'], metrics['target_overlap']) < MIN_OVERLAP:
        raise ValueError('Insufficient rigid depth overlap: %.3f / %.3f' %
                         (metrics['source_overlap'], metrics['target_overlap']))
    if USE_RIGID_ICP:
        refined = rigid.rigid_icp(registration[j], registration[i], matrix,
            {_QUERY_THREAD_KEY: SEARCH_THREADS}, ICP_LIMIT_MM / 1000, ICP_LIMIT_DEG)
        check = rigid.transform(source[mask], refined) - target[mask]
        if np.sqrt(np.mean(np.sum(check ** 2, axis=1))) <= rmse + .0002:
            matrix = refined
    angle = float(np.degrees(np.linalg.norm(Rotation.from_matrix(matrix[:3, :3]).as_rotvec())))
    edge = dict(i=i, j=j, matrix=matrix.tolist(), inliers=int(mask.sum()), matches=len(pairs),
                feature_rmse_m=rmse, rotation_deg=angle,
                _source=source[mask], _target=target[mask])
    edge.update(metrics)
    return edge


def _build_registration_graph(ids, features, registration, log):
    """Try the normal window, then untested pairs across disconnected groups."""
    edges, rejected, attempted = [], [], set()

    def attempt(i, j):
        attempted.add((i, j))
        try:
            edge = _register_pair(i, j, features, registration)
        except ValueError as error:
            rejected.append(dict(i=i, j=j, reason=str(error)))
            log('Rejected %s<-%s: %s' % (ids[i], ids[j], error))
            return
        edges.append(edge)
        log('Rigid pair %s<-%s: %d/%d; rotation %.3f deg; t mm %s; RMSE %.3f mm' %
            (ids[i], ids[j], edge['inliers'], edge['matches'], edge['rotation_deg'],
             np.round(np.asarray(edge['matrix'])[:3, 3] * 1000, 3), edge['feature_rmse_m'] * 1000))

    for i in range(len(ids)):
        for j in range(i + 1, min(len(ids), i + PAIR_WINDOW + 1)):
            attempt(i, j)
    labels, groups = _frame_components(len(ids), edges)
    if len(groups) > 1:
        log('Frame graph disconnected after local search: %s; trying pairs beyond PAIR_WINDOW=%d' %
            ([[ids[k] for k in group] for group in groups], PAIR_WINDOW))
        # Visit increasing frame gaps without allocating all O(N^2) pairs.
        for gap in range(PAIR_WINDOW + 1, len(ids)):
            for i in range(len(ids) - gap):
                j = i + gap
                if (i, j) in attempted or labels[i] == labels[j]:
                    continue
                log('Recovery pair %s<-%s' % (ids[i], ids[j]))
                attempt(i, j)
                labels, groups = _frame_components(len(ids), edges)
                if len(groups) == 1:
                    break
            if len(groups) == 1:
                break
    if len(groups) > 1:
        raise ValueError('Frame graph disconnected after checking all cross-component pairs; '
                         'frame ID groups: %s. Capture bridging views with more shared texture '
                         'and valid depth, or check RGB/depth alignment.' %
                         [[ids[k] for k in group] for group in groups])
    return edges, rejected


class _SearchTree:
    """Exact SciPy KD-tree with explicit release at existing call sites."""
    def __init__(self, points):
        self.index = cKDTree(points)

    def release(self):
        self.index = None


def _tree(points):
    data = np.ascontiguousarray(points, dtype=np.float64)
    return _SearchTree(data), data


def _nearest(tree, points, k=1):
    distance, indices = tree.index.query(np.ascontiguousarray(points, dtype=np.float64), k=k,
                                        **{_QUERY_THREAD_KEY: SEARCH_THREADS})
    if k == 1:
        distance, indices = distance[:, None], indices[:, None]
    return indices, distance ** 2


def _normal_batch(points, start, stop, tree, camera_tree, cameras, radius_m, k):
    """Read-only shared trees; each worker performs serial native queries/PCA."""
    query = points[start:stop]
    batch_started = time.perf_counter()
    distance, indices = tree.index.query(query, k=k, **{_QUERY_THREAD_KEY: 1})
    good = distance ** 2 <= radius_m ** 2
    search_seconds = time.perf_counter() - batch_started
    batch_started = time.perf_counter()
    neighbors = points[indices] - query[:, None, :]
    neighbors *= good[:, :, None]
    number = good.sum(axis=1)
    mean = neighbors.sum(axis=1) / np.maximum(number[:, None], 1)
    cov = np.matmul(neighbors.transpose(0, 2, 1), neighbors) / np.maximum(number[:, None, None], 1)
    cov -= mean[:, :, None] * mean[:, None, :]
    eigenvalues, vectors = np.linalg.eigh(cov)
    eigenvalues = np.maximum(eigenvalues, 0)
    total = eigenvalues.sum(axis=1)
    supported = ((number >= 3) & (total > 0) & (eigenvalues[:, 1] > total * 1e-10)
                 & np.isfinite(eigenvalues).all(axis=1))
    normals = vectors[:, :, 0]
    _, camera = camera_tree.query(query)
    direction = cameras[camera] - query
    normals[np.einsum('ij,ij->i', normals, direction) < 0] *= -1
    curvature = np.full(len(query), np.nan, dtype=np.float32)
    curvature[supported] = eigenvalues[supported, 0] / total[supported]
    return (normals.astype(np.float32), curvature, supported,
            search_seconds, time.perf_counter() - batch_started)


def estimate_normals_curvature(points, camera_positions, radius_m=.003, max_nn=30, log=None):
    """PCA on fused-cloud exact KNN within radius; return N, curvature, valid.

    Unsupported/collinear neighborhoods are invalid and removed from output,
    rather than assigned invented normals or placeholder zero curvature.
    """
    cameras = np.asarray(camera_positions, dtype=float)
    if len(points) < 3 or cameras.ndim != 2 or cameras.shape[1] != 3 or not len(cameras):
        raise ValueError("Need at least 3 points and finite Nx3 camera positions")
    if not np.isfinite(cameras).all() or radius_m <= 0 or max_nn < 3:
        raise ValueError("Invalid normal neighborhood/camera parameters")
    count, k = len(points), min(max_nn, len(points))
    normals = np.zeros((count, 3), dtype=np.float32)
    curvature = np.full(count, np.nan, dtype=np.float32)
    valid = np.zeros(count, dtype=bool)
    started = time.perf_counter()
    if log is not None:
        log('Building exact SciPy KD-tree for %d points' % count)
    tree, training = _tree(points)
    camera_tree = cKDTree(cameras)
    batches_started = time.perf_counter()
    search_seconds, pca_seconds = 0., 0.
    last_message = 0
    try:
        with ThreadPoolExecutor(max_workers=NORMAL_THREADS) as pool:
            pending = deque()
            starts = iter(range(0, count, NORMAL_BATCH_SIZE))
            def enqueue():
                start = next(starts, None)
                if start is None:
                    return
                stop = min(start + NORMAL_BATCH_SIZE, count)
                future = pool.submit(_normal_batch, points, start, stop, tree, camera_tree, cameras, radius_m, k)
                pending.append((start, stop, future))
            for _ in range(NORMAL_THREADS):
                enqueue()
            while pending:
                start, stop, future = pending.popleft()
                n, c, v, search_time, pca_time = future.result()
                normals[start:stop], curvature[start:stop], valid[start:stop] = n, c, v
                search_seconds += search_time
                pca_seconds += pca_time
                enqueue()
                if log is not None and (time.time() - last_message > 5 or stop == count):
                    elapsed = time.perf_counter() - started
                    eta = (time.perf_counter() - batches_started) * (count - stop) / stop
                    log('Normals/curvature: %d/%d (%.1f%%); elapsed %.1fs; ETA %.1fs' %
                        (stop, count, 100. * stop / count, elapsed, eta))
                    last_message = time.time()
    finally:
        tree.release()
    if log is not None:
        log('Normals timing: summed worker search %.2fs; summed worker PCA %.2fs; wall total %.2fs' %
            (search_seconds, pca_seconds, time.perf_counter() - started))
    return normals, curvature, valid


def write_ply(path, cloud, curvature):
    if cloud.shape != (len(curvature), 6) or not len(cloud):
        raise ValueError("Invalid PLY cloud/curvature count")
    temporary = Path(str(path) + ".tmp")
    header = ["ply", "format binary_little_endian 1.0",
              "comment Native Mech-Vision NumPy/OpenCV; PCA curvature=lambda_min/trace", "element vertex %d" % len(cloud)]
    header += ["property float " + f for f in ("x", "y", "z", "nx", "ny", "nz", "curvature")]
    header.append("end_header")
    with temporary.open("wb") as stream:
        stream.write(("\n".join(header) + "\n").encode("ascii"))
        for start in range(0, len(cloud), 250000):
            data = np.column_stack((cloud[start:start + 250000], curvature[start:start + 250000])).astype("<f4")
            if (not np.isfinite(data).all() or not np.allclose(np.linalg.norm(data[:, 3:6], axis=1), 1., atol=1e-6, rtol=0)
                    or np.any(data[:, 6] < 0) or np.any(data[:, 6] > 1. / 3 + 1e-7)):
                raise ValueError("Invalid PLY geometry, unit normals, or PCA curvature")
            data.tofile(stream)
    temporary.replace(path)


def _preview_grid(points, resolution_m):
    if not np.isfinite(resolution_m) or resolution_m <= 0:
        raise ValueError('Preview resolution must be finite and positive')
    origin = points[:, :2].min(axis=0)
    last = np.floor((points[:, :2].max(axis=0) - origin) / resolution_m).astype(np.int64)
    width, height = int(last[0] + 1), int(last[1] + 1)
    if width * height > 25000000:
        raise ValueError("Preview too large; check units and pixel resolution")
    grid = dict(resolution_m=resolution_m, pixel_0_0_min_xy_m=origin.tolist(),
                pixel_0_0_center_xy_m=(origin + resolution_m / 2).tolist(), width=width, height=height,
                mapping="X = center_x + column * resolution; Y = center_y + row * resolution; nearest Z visible")
    return origin, width, height, grid


def make_preview(points, bgr, resolution_m=.0005):
    origin, width, height, grid = _preview_grid(points, resolution_m)
    uv = np.floor((points[:, :2] - origin) / resolution_m).astype(np.int64)
    pixel = uv[:, 1] * width + uv[:, 0]
    nearest = np.full(width * height, np.inf)
    np.minimum.at(nearest, pixel, points[:, 2])
    front = points[:, 2] <= nearest[pixel] + .001
    total = np.bincount(pixel[front], minlength=width * height)
    image = np.zeros((width * height, 3), dtype=np.uint8)
    visible = total > 0
    for channel in range(3):
        summed = np.bincount(pixel[front], weights=bgr[front, channel], minlength=width * height)
        image[visible, channel] = np.rint(summed[visible] / total[visible]).astype(np.uint8)
    image = image.reshape(height, width, 3)
    alpha = visible.reshape(height, width).astype(np.uint8) * 255
    return image, alpha, grid


def _raw_texture_samples(color_file, depth_file, pose, intrinsic, origin, resolution_m):
    color = _read_image(color_file, cv2.IMREAD_COLOR)
    depth = read_depth(depth_file)
    if color.shape[:2] != depth.shape:
        raise ValueError('Color/depth dimensions differ: ' + str(color_file))
    good, _ = _depth_fusion_mask(depth)
    y, x = np.nonzero(good)
    source_uv = np.column_stack((x, y))
    camera_z = depth[good]
    points = rigid.transform(_project(source_uv, camera_z, intrinsic), pose)
    # Match final-cloud pixels exactly: floor((XY - origin) / resolution).
    xy = (points[:, :2] - origin) / resolution_m
    return color, source_uv, camera_z, points[:, 2], xy


def make_raw_texture_preview(points, paths, camera_poses, intrinsic, resolution_m=.00025,
                             log=None, fallback_bgr=None):
    """Texture exact final-cloud pixels from one original RGB-D view.

    RGB-D samples use the same floor-based grid as final cloud projection, with
    no subpixel splatting. The alpha mask is always the exact final-cloud mask.
    Within each occupied pixel, select a raw sample near the cloud's front Z;
    where no raw sample matches, retain the voxel color when available.
    """
    origin, width, height, grid = _preview_grid(points, resolution_m)
    size = width * height
    cloud_uv = np.floor((points[:, :2] - origin) / resolution_m).astype(np.int64)
    cloud_pixel = cloud_uv[:, 1] * width + cloud_uv[:, 0]
    nearest = np.full(size, np.inf, dtype=np.float64)
    np.minimum.at(nearest, cloud_pixel, points[:, 2])
    occupied = np.zeros(size, dtype=bool)
    occupied[cloud_pixel] = True
    image = np.zeros((size, 3), dtype=np.uint8)
    if fallback_bgr is not None:
        if np.asarray(fallback_bgr).shape != (len(points), 3):
            raise ValueError('Fallback colors must be Nx3 and match final cloud points')
        image, _, _ = make_preview(points, fallback_bgr, resolution_m)
        image = image.reshape(size, 3)
    best_score = np.full(size, -np.inf, dtype=np.float32)
    tolerance = PREVIEW_SURFACE_TOLERANCE_MM / 1000.
    for k, (color_file, depth_file) in enumerate(paths):
        color, source_uv, camera_z, z, xy = _raw_texture_samples(
            color_file, depth_file, camera_poses[k], intrinsic, origin, resolution_m)
        uv = np.floor(xy).astype(np.int64)
        inside = ((uv[:, 0] >= 0) & (uv[:, 0] < width) &
                  (uv[:, 1] >= 0) & (uv[:, 1] < height))
        index = np.flatnonzero(inside)
        pixel = uv[index, 1] * width + uv[index, 0]
        depth_error = np.abs(z[index] - nearest[pixel])
        visible = occupied[pixel] & (depth_error <= tolerance)
        index, pixel, depth_error = index[visible], pixel[visible], depth_error[visible]
        if len(pixel):
            # A pixel gets one candidate from this frame: closest to the final
            # cloud front surface, then a stable source-index tie break.
            order = np.lexsort((index, depth_error, pixel))
            ordered_pixels = pixel[order]
            first = np.r_[True, ordered_pixels[1:] != ordered_pixels[:-1]]
            chosen = order[first]
            index, pixel, depth_error = index[chosen], pixel[chosen], depth_error[chosen]
            quality = abs(camera_poses[k, 2, 2])
            score = quality - .1 * depth_error / tolerance
            better = score > best_score[pixel]
            image[pixel[better]] = color[source_uv[index[better], 1], source_uv[index[better], 0]]
            best_score[pixel[better]] = score[better]
        if log is not None:
            log('Raw texture frame %d/%d: %d cloud-aligned pixels' % (k + 1, len(paths), int((best_score > -np.inf).sum())))
    alpha = occupied.reshape(height, width).astype(np.uint8) * 255
    grid.update(renderer='raw_rgbd_uv_cloud_aligned_single_view_texture', texture_source='Original RGB images before voxel reduction',
                surface_tolerance_m=tolerance, pixel_assignment='floor((XY-origin)/resolution), exact final-cloud occupancy',
                hole_policy='No splatting or filling; alpha is projected final-cloud occupancy')
    return image.reshape(height, width, 3), alpha, grid


def _preview_surface(points, resolution_m):
    """Z-buffer plus bounded closing of tiny raster gaps, not missing surfaces.

    The closed pixels are a display surface, never added to the output cloud.
    Each interpolated pixel borrows Z from its nearest occupied grid pixel;
    absolute XY pixel coordinates still follow the reported orthographic grid.
    """
    origin, width, height, grid = _preview_grid(points, resolution_m)
    uv = np.floor((points[:, :2] - origin) / resolution_m).astype(np.int64)
    pixel = uv[:, 1] * width + uv[:, 0]
    z = np.full(width * height, np.inf)
    np.minimum.at(z, pixel, points[:, 2])
    z = z.reshape(height, width)
    occupied = np.isfinite(z)
    # Closing stays inside the old silhouette, except very small raster gaps.
    # A physical cap prevents coarser resolutions from bridging real holes.
    radius = min(2, int(np.floor(PREVIEW_CLOSE_GAP_MM / 1000. / resolution_m)))
    added = np.zeros_like(occupied)
    if radius > 0:
        kernel = np.ones((2 * radius + 1, 2 * radius + 1), np.uint8)
        closed = cv2.morphologyEx(occupied.astype(np.uint8), cv2.MORPH_CLOSE, kernel,
                                  borderType=cv2.BORDER_CONSTANT, borderValue=0).astype(bool)
        distance, labels = cv2.distanceTransformWithLabels((~occupied).astype(np.uint8),
            cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        added = closed & ~occupied & (distance * resolution_m <= PREVIEW_CLOSE_GAP_MM / 1000.)
        table = np.zeros(int(labels.max()) + 1, dtype=float)
        table[labels[occupied]] = z[occupied]
        z[added] = table[labels[added]]
    mask = occupied | added
    grid.update(geometry_pixels=int(occupied.sum()), interpolated_raster_pixels=int(added.sum()),
                hole_policy='Close only submillimeter raster gaps within the surface; larger missing regions stay transparent',
                maximum_raster_gap_m=PREVIEW_CLOSE_GAP_MM / 1000.)
    return origin, z, mask, grid


def make_high_quality_preview(points, paths, camera_poses, intrinsic, resolution_m=.00025,
                              log=None, fallback_bgr=None):
    """Inverse texture mapping with source depth visibility and stable view choice.

    Each orthographic surface pixel is projected back into the original RGB
    image and bilinearly sampled. Depth residual is an occlusion gate, never a
    texture-ranking term; this avoids alternating cameras at every noisy pixel.
    Scores depend smoothly on source resolution, view direction and borders.
    """
    origin, z, mask, grid = _preview_surface(points, resolution_m)
    height, width = mask.shape
    rows, columns = np.nonzero(mask)
    surface = np.column_stack((origin[0] + (columns + .5) * resolution_m,
                               origin[1] + (rows + .5) * resolution_m, z[mask]))
    image = np.zeros((height, width, 3), dtype=np.uint8)
    if fallback_bgr is not None:
        if np.asarray(fallback_bgr).shape != (len(points), 3):
            raise ValueError('Fallback colors must be Nx3 and match final cloud points')
        image, _, _ = make_preview(points, fallback_bgr, resolution_m)
    sampled = image[rows, columns].copy()
    best = np.full(len(rows), -np.inf, dtype=np.float64)
    selected_view = np.full(len(rows), -1, dtype=np.int16)
    fx, fy, cx, cy = intrinsic
    tolerance = PREVIEW_VISIBILITY_MM / 1000.
    for frame, (color_file, depth_file) in enumerate(paths):
        color, depth = _read_image(color_file, cv2.IMREAD_COLOR), read_depth(depth_file)
        if color.shape[:2] != depth.shape:
            raise ValueError('Color/depth dimensions differ: ' + str(color_file))
        source_h, source_w = depth.shape
        valid_depth = np.isfinite(depth) & (depth >= MIN_DEPTH_M) & (depth <= MAX_DEPTH_M)
        confidence_image = valid_depth.astype(np.float32)
        finite_depth = np.where(valid_depth, depth, 0).astype(np.float32)
        camera = rigid.transform(surface, rigid.inverse(camera_poses[frame]))
        positive = camera[:, 2] > 0
        denom = np.maximum(camera[:, 2], 1e-12)
        u = fx * camera[:, 0] / denom + cx
        v = fy * camera[:, 1] / denom + cy
        valid = positive & (u >= 0) & (v >= 0) & (u <= source_w - 1) & (v <= source_h - 1)
        index = np.flatnonzero(valid)
        # OpenCV remap dimensions must each be smaller than 32767. Batches
        # bound memory and work in Mech-Vision's older OpenCV as well.
        accepted_count = 0
        for start in range(0, len(index), 24000):
            batch = index[start:start + 24000]
            map_x = u[batch].astype(np.float32).reshape(-1, 1)
            map_y = v[batch].astype(np.float32).reshape(-1, 1)
            confidence = cv2.remap(confidence_image, map_x, map_y, cv2.INTER_LINEAR).ravel()
            observed = cv2.remap(finite_depth, map_x, map_y, cv2.INTER_LINEAR).ravel()
            observed /= np.maximum(confidence, 1e-12)
            visible = (confidence > .99) & (np.abs(observed - camera[batch, 2]) <= tolerance)
            border = np.minimum.reduce((u[batch], v[batch], source_w - 1 - u[batch], source_h - 1 - v[batch]))
            # Higher source pixel density and front-facing views are preferred.
            quality = (abs(camera_poses[frame, 2, 2]) * fx / denom[batch]
                       * np.minimum(1., .5 + border / 160.))
            choose = visible & (quality > best[batch])
            if choose.any():
                bgr = cv2.remap(color, map_x, map_y, cv2.INTER_LINEAR).reshape(-1, 3)
                chosen = batch[choose]
                sampled[chosen] = bgr[choose]
                best[chosen] = quality[choose]
                selected_view[chosen] = frame
            accepted_count += int(visible.sum())
        if log is not None:
            log('HQ texture frame %d/%d: %d visible surface samples; %d textured pixels' %
                (frame + 1, len(paths), accepted_count, int((selected_view >= 0).sum())))
    image[rows, columns] = sampled
    alpha = mask.astype(np.uint8) * 255
    grid.update(renderer='inverse_rgbd_bilinear_stable_view', texture_source='Original RGB images',
                visibility_tolerance_m=tolerance, rgb_sampling='bilinear in original RGB; no resizing of old preview',
                view_selection='smooth source pixel density / angle / border score; depth error only gates visibility',
                textured_pixels=int((selected_view >= 0).sum()), fallback_pixels=int((selected_view < 0).sum()),
                view_pixel_counts=[int((selected_view == k).sum()) for k in range(len(paths))])
    return image, alpha, grid


def _pack_node_cloud(cloud, curvature):
    """Mech-Vision Cloud(XYZ-Normal) requires all seven PCL fields."""
    if cloud.ndim != 2 or cloud.shape[1] != 6 or curvature.shape != (len(cloud),):
        raise ValueError('Expected Nx6 XYZ/normals and N PCA curvature values')
    output = np.empty((len(cloud), 7), dtype=np.float32)
    output[:, :6] = cloud
    output[:, 6] = curvature
    if not np.isfinite(output).all():
        raise ValueError('Nonfinite Cloud(XYZ-Normal) output')
    return output


def _resolve_rgbd_directories(data, log=None):
    """Accept the configured camera pair or the legacy color/depth layout.

    Resolve both folders together within DATA_DIR; never mix layouts or search
    another acquisition when a configured directory is missing.
    """
    data = Path(data)
    configured = (data / COLOR_SUBDIR, data / DEPTH_SUBDIR)
    legacy = (data / 'color', data / 'depth')
    for pair in (configured, legacy):
        if all(folder.is_dir() for folder in pair):
            if pair != configured and log is not None:
                log('Using legacy RGB-D layout: %s; %s' % pair)
            return pair
    raise ValueError('Missing RGB-D directories in %s. Expected a complete pair: %s + %s, or color + depth' %
                     (data, COLOR_SUBDIR, DEPTH_SUBDIR))


def _calculate(out, log):
    _validate_parameters()
    if not hasattr(cv2, 'SIFT_create'):
        raise ValueError('Requires OpenCV SIFT_create')
    log('In-process Python: ' + sys.executable)
    log('Native runtime: NumPy %s, OpenCV %s, SciPy %s; search threads %d' %
        (np.__version__, cv2.__version__, scipy.__version__, SEARCH_THREADS))
    intrinsic = _load_intrinsics()
    data = Path(DATA_DIR)
    color_dir, depth_dir = _resolve_rgbd_directories(data, log)
    files = list(color_dir.glob("rgb_image_*.jpg"))
    if len(files) < 2:
        raise ValueError("Need at least 2 paired RGB-D frames")
    if any(not all(part.isdigit() for part in p.stem[len("rgb_image_"):].split('_')) for p in files):
        raise ValueError("Frame filenames need numeric IDs or underscore-separated timestamps")
    files.sort(key=lambda p: int(p.stem[len("rgb_image_"):].replace('_', '')))
    ids = [p.stem[len("rgb_image_"):] for p in files]
    missing = [str(depth_dir / ("depth_image_" + ident + ".png")) for ident in ids
               if not (depth_dir / ("depth_image_" + ident + ".png")).is_file()]
    if missing:
        raise ValueError("Missing paired depth files: " + ', '.join(missing))
    log("Input: %d paired RGB-D frames; color=%s; depth=%s" % (len(ids), color_dir, depth_dir))
    detector = cv2.SIFT_create(nfeatures=SIFT_MAX_FEATURES)
    features, registration, paths = [], [], []
    for ident, color_file in zip(ids, files):
        depth_file = depth_dir / ("depth_image_" + ident + ".png")
        color, depth = _read_image(color_file, cv2.IMREAD_COLOR), read_depth(depth_file)
        if color.shape[:2] != depth.shape:
            raise ValueError("Color/depth dimensions differ: " + ident)
        features.append(_features(color, depth, intrinsic, detector))
        p, _ = _frame_points(color, depth, intrinsic, 2)
        p, _ = voxel_reduce(p, voxel_m=REGISTRATION_VOXEL_MM / 1000)
        if len(p) < 500:
            raise ValueError("Not enough depth: " + ident)
        registration.append(p)
        paths.append((color_file, depth_file))
        log("Frame %s: %d RGB-D features; %d registration points" % (ident, len(features[-1][0]), len(p)))
    edges, rejected = _build_registration_graph(ids, features, registration, log)
    log('Optimizing full rotation/translation graph: %d cameras, %d edges' % (len(ids), len(edges)))
    camera_poses, optimizer = rigid.solve_poses(len(ids), edges, GLOBAL_ANCHORS_PER_PAIR, GLOBAL_MAX_RMSE_MM / 1000)
    for e in edges:
        relative = rigid.inverse(camera_poses[e['i']]) @ camera_poses[e['j']]
        e.update(rigid.overlap_metrics(registration[e['j']], registration[e['i']], relative,
                                      {_QUERY_THREAD_KEY: SEARCH_THREADS}))
        e['global_j_to_i'] = relative.tolist()
        if min(e['source_overlap'], e['target_overlap']) < MIN_OVERLAP:
            raise ValueError('Global rigid alignment loses depth overlap: %d<-%d' % (e['i'], e['j']))
        del e['_source'], e['_target']
    log('Global RGB-D anchor RMSE: %.3f mm' % (optimizer['final_anchor_rmse_m'] * 1000))
    log('Camera centers in first camera mm: %s' % np.round(camera_poses[:, :3, 3] * 1000, 3))
    del registration, features, color, depth
    point_parts, color_parts, depth_cleanup = [], [], []
    for k, (color_file, depth_file) in enumerate(paths):
        color, depth = _read_image(color_file, cv2.IMREAD_COLOR), read_depth(depth_file)
        mask, frame_cleanup = _depth_fusion_mask(depth)
        frame_cleanup['frame'] = ids[k]
        depth_cleanup.append(frame_cleanup)
        log('Depth cleanup %s: %d -> %d pixels; jumps %d; unsupported %d' %
            (ids[k], frame_cleanup['valid_pixels'], frame_cleanup['kept_pixels'],
             frame_cleanup['edge_pixels'], frame_cleanup['unsupported_pixels']))
        p, c = _frame_points(color, depth, intrinsic, mask=mask)
        p = rigid.transform(p, camera_poses[k])
        p, c = voxel_reduce(p, c, VOXEL_MM / 1000)
        point_parts.append(p)
        color_parts.append(c)
        log("Fuse frame %s: %d points" % (ids[k], len(p)))
    points, colors = np.concatenate(point_parts), np.concatenate(color_parts)
    del point_parts, color_parts, color, depth, p, c
    points, colors = voxel_reduce(points, colors, VOXEL_MM / 1000)
    log("Fused %d points before cleanup" % len(points))
    points, colors, cleanup = _clean_fused_points(points, colors, log)
    cleanup.update(depth_frames=depth_cleanup, depth_edge_jump_mm=DEPTH_EDGE_JUMP_MM,
                   depth_support_mm=DEPTH_SUPPORT_MM, depth_min_other_support=DEPTH_MIN_SUPPORT,
                   scope='Depth cleanup affects fusion/texture only; registration uses original observations')
    points, cleanup['smoothing'] = smooth_surfaces(points, log)
    log("Cleaned %d points; estimating normals/curvature" % len(points))
    normals, curvature, valid = estimate_normals_curvature(points, camera_poses[:, :3, 3], NORMAL_RADIUS_MM / 1000, NORMAL_MAX_NN, log)
    removed = int((~valid).sum())
    points, colors, normals, curvature = points[valid], colors[valid], normals[valid], curvature[valid]
    if len(points) < 3:
        raise ValueError("No supported surface neighborhoods")
    cloud = np.ascontiguousarray(np.column_stack((points, normals)), dtype=np.float32)
    del points, normals
    if PREVIEW_RAW_TEXTURE:
        render_preview = make_high_quality_preview if PREVIEW_HIGH_QUALITY else make_raw_texture_preview
        image, alpha, grid = render_preview(cloud[:, :3].astype(np.float64), paths,
            camera_poses, intrinsic, PREVIEW_RESOLUTION_MM / 1000, log, colors)
    else:
        image, alpha, grid = make_preview(cloud[:, :3].astype(np.float64), colors, PREVIEW_RESOLUTION_MM / 1000)
    write_ply(out / "fused_cloud.ply", cloud, curvature)
    _write_png(out / "fused_preview.png", np.dstack((image, alpha)))
    poses = []
    with (out / 'estimated_poses.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['frame', 'tx_mm', 'ty_mm', 'tz_mm', 'qx', 'qy', 'qz', 'qw', 'step_translation_mm', 'step_rotation_deg'])
        for k, ident in enumerate(ids):
            matrix = camera_poses[k]
            poses.append(dict(id=ident, camera_to_first_camera=matrix.tolist()))
            step = rigid.inverse(camera_poses[k - 1]) @ matrix if k else np.eye(4)
            writer.writerow([ident] + (matrix[:3, 3] * 1000).tolist() + Rotation.from_matrix(matrix[:3, :3]).as_quat().tolist()
                + [float(np.linalg.norm(step[:3, 3]) * 1000), float(np.degrees(np.linalg.norm(Rotation.from_matrix(step[:3, :3]).as_rotvec())))])
    report = dict(coordinate_frame="camera_" + ids[0], units="meters", engine="Native Mech-Vision RGB-D rigid 6-DoF NumPy/OpenCV/SciPy",
        data_directory=str(Path(DATA_DIR).resolve()), intrinsics_file=INTRINSICS_FILE,
        registration_mode='rigid_6dof', transform_convention='p_first = R_camera_to_first @ p_camera + t_camera_to_first',
        global_optimization=optimizer, poses=poses,
        accepted_pairs=edges, rejected_pairs=rejected, point_count=len(cloud), preview=grid,
        cleanup=cleanup,
        ply=dict(format="binary_little_endian", scalar_type="float32", rgb_stored=False, fields=["x", "y", "z", "nx", "ny", "nz", "curvature"]),
        normals=dict(method="Fused-cloud PCA on SciPy exact KNN within radius", radius_m=NORMAL_RADIUS_MM / 1000,
                     max_nn=NORMAL_MAX_NN, search_threads=SEARCH_THREADS, normal_threads=NORMAL_THREADS,
                     removed_unsupported_points=removed, unit_length=True,
                     orientation="Toward nearest acquisition camera", coordinate_frame="camera_" + ids[0]),
        curvature=dict(method="PCA lambda_min / sum(lambda)", units="dimensionless", theoretical_range=[0., 1. / 3],
                       undefined_count=0, unsupported_point_policy="Removed from cloud and preview"),
        settings=dict(voxel_mm=VOXEL_MM, normal_radius_mm=NORMAL_RADIUS_MM, normal_max_nn=NORMAL_MAX_NN,
                      preview_high_quality=PREVIEW_HIGH_QUALITY,
                      preview_raw_texture=PREVIEW_RAW_TEXTURE, preview_resolution_mm=PREVIEW_RESOLUTION_MM,
                      min_depth=MIN_DEPTH_M, max_depth=MAX_DEPTH_M, pair_window=PAIR_WINDOW,
                      pair_search='local_window_then_cross_component',
                      rigid_ransac_mm=RANSAC_MM, rigid_icp_enabled=USE_RIGID_ICP,
                      global_max_rmse_mm=GLOBAL_MAX_RMSE_MM),
        note="RGB-D estimated full rigid poses, not encoder readings. Scene must be static; image/depth must be aligned. RMSE is consistency, not absolute accuracy. XY orthographic mapping is in first camera coordinates.")
    temporary = out / "registration_report.json.tmp"
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(out / "registration_report.json")
    log("Saved %d points; removed unsupported neighborhoods: %d" % (len(cloud), removed))
    mapping = [float(grid["pixel_0_0_min_xy_m"][0]), float(grid["pixel_0_0_min_xy_m"][1]),
               float(grid["resolution_m"]), float(grid["width"]), float(grid["height"])]
    node_cloud = _pack_node_cloud(cloud, curvature)
    log('Node output: Cloud(XYZ-Normal) %s float32 [x,y,z,nx,ny,nz,curvature]' % (node_cloud.shape,))
    return node_cloud, np.ascontiguousarray(image), mapping


def stitch_rail_rgbd_node():
    """Compute entire batch IN-PROCESS. No input ports or external programs."""
    out = Path(OUTPUT_DIR).resolve()
    out.mkdir(parents=True, exist_ok=True)
    lock = out / ".mech_stitch.lock"
    try:
        lock.mkdir()
    except FileExistsError:
        raise RuntimeError("Output locked: %s. Confirm no calculation is running before removing a stale empty lock directory." % lock)
    try:
        with (out / "mech_stitch.log").open("w", encoding="utf-8") as stream:
            def log(message):
                line = time.strftime("%H:%M:%S ") + str(message)
                stream.write(line + "\n")
                stream.flush()
                print(line, flush=True)
            try:
                started = time.perf_counter()
                result = _calculate(out, log)
                log('Total calculation time: %.2fs' % (time.perf_counter() - started))
                return result
            except Exception as error:
                log("FAILED: " + str(error))
                raise
    finally:
        lock.rmdir()





if __name__ == "__main__":
    cloud, image, mapping = stitch_rail_rgbd_node()
    print("Cloud", cloud.shape, cloud.dtype, "Image", image.shape, image.dtype, "Mapping", mapping)
